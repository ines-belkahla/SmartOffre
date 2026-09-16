from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from difflib import SequenceMatcher
from time import monotonic
import logging
import re
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, selectinload
from starlette.concurrency import run_in_threadpool

from offer_api.api.dependencies import CurrentUser, DatabaseSession, require_roles
from offer_api.db.models import (
    AuditEvent,
    Demand,
    GenerationRun,
    Incident,
    KnowledgeDocument,
    Offer,
    OfferDocument,
    OfferRevision,
    Review,
    ReviewAnnotation,
    User,
    Ticket,
    TicketStatusHistory,
)
from offer_api.domain.enums import (
    ConversionStatus,
    DocumentSource,
    GenerationStatus,
    OfferStatus,
    ReviewDecision,
    RevisionOrigin,
    ScanStatus,
    UserRole,
    TicketStatus,
)
from offer_api.domain.workflow import can_transition
from offer_api.schemas.offers import (
    GenerateOfferRequest,
    GenerationResponse,
    OfferDetail,
    OfferSummary,
    ReviewRequest,
    ReviewResponse,
    ReviseOfferRequest,
    RevisionResponse,
)
from offer_api.schemas.admin import IncidentCreate, IncidentResponse
from offer_api.core.config import get_settings
from offer_api.services.pipeline import (
    clean_offer_content,
    clean_offer_title,
    extract_demand_pdf,
    generate_from_text,
    generation_metadata,
    prepare_knowledge_for_retrieval,
    render_offer_pdf,
    render_offer_word,
    RevisionNotAppliedError,
    revise_structure,
    validate_revision,
)
from offer_api.services.uploads import read_validated_pdf
from offer_api.services.ticketing import assign_ticket, generate_ticket_hierarchy, group_effort_rows
from offer_api.services.artifact_storage import ArtifactStorage
from offer_api.services.document_processing import (
    add_word_comments,
    client_document_policy_issues,
    extract_docx_policy_text,
)
from offer_api.services.document_workflow import process_document
from ai.telemetry import ModelTelemetry, collect_model_telemetry

router = APIRouter(prefix="/offers")
logger = logging.getLogger(__name__)


def load_offer(database: Session, offer_id: int, lock: bool = False) -> Offer:
    query = (
        select(Offer)
        .where(Offer.id == offer_id)
        .execution_options(populate_existing=True)
        .options(
            selectinload(Offer.demand),
            selectinload(Offer.engineer),
            selectinload(Offer.revisions),
            selectinload(Offer.documents)
            .selectinload(OfferDocument.annotations)
            .selectinload(ReviewAnnotation.director),
            selectinload(Offer.reviews).selectinload(Review.director),
        )
    )
    if lock:
        query = query.with_for_update()
    offer = database.scalar(query)
    if offer is None:
        raise HTTPException(status_code=404, detail="Offre introuvable")
    return offer


def ensure_visible(offer: Offer, user: User) -> None:
    if user.role == UserRole.ENGINEER and offer.engineer_id != user.id:
        raise HTTPException(status_code=403, detail="Cette offre ne vous appartient pas")
    if user.role == UserRole.DIRECTOR and offer.status != OfferStatus.SUBMITTED:
        raise HTTPException(status_code=403, detail="Cette offre n'est pas soumise à la direction")


def offer_client(offer: Offer) -> str | None:
    data = offer.demand.extracted_data or {}
    pending = [data]
    while pending:
        item = pending.pop()
        if not isinstance(item, dict):
            continue
        for key, value in item.items():
            if key.lower() in {"client", "nom_client", "customer", "organisation", "organization"}:
                if isinstance(value, str) and value.strip():
                    return value.strip()
            if isinstance(value, dict):
                pending.append(value)
    match = re.search(
        r"(?:client|customer)\s*[:\-]\s*([^\r\n]{2,120})",
        offer.demand.source_text,
        flags=re.IGNORECASE,
    )
    return match.group(1).strip() if match else clean_offer_title(offer.title)


def serialize_summary(offer: Offer) -> OfferSummary:
    reviews = sorted(offer.reviews, key=lambda item: item.created_at) if offer.reviews else []
    return OfferSummary(
        id=offer.id,
        title=clean_offer_title(offer.title),
        status=offer.status,
        offer_type=offer.offer_type,
        confidence=offer.confidence,
        engineer_name=offer.engineer.full_name,
        engineer_id=offer.engineer_id,
        client=offer_client(offer),
        last_director_id=reviews[-1].director_id if reviews else None,
        archived_at=offer.archived_at,
        updated_at=offer.updated_at,
    )


def _client_structure(structure: dict) -> dict:
    effort_rows = structure.get("effort_rows") or []
    return {
        "resolved_offer_type": structure.get("resolved_offer_type", "commercial"),
        "sections": [
            {
                key: section.get(key)
                for key in ("title", "paragraphs", "bullet_points", "level")
                if key in section
            }
            for section in structure.get("sections") or []
            if isinstance(section, dict)
        ],
        "total_jh": sum(
            float(row.get("jours_homme") or 0)
            for row in effort_rows
            if isinstance(row, dict)
        ),
    }


def serialize_detail(offer: Offer, user: User | None = None) -> OfferDetail:
    from offer_api.api.routes.documents import serialize_document

    revisions = sorted(offer.revisions, key=lambda item: item.revision_number)
    reviews = sorted(offer.reviews, key=lambda item: item.created_at)
    documents = sorted(offer.documents, key=lambda item: item.version_number)
    hide_internal = user is not None and user.role == UserRole.DIRECTOR
    serialized_documents = [serialize_document(item) for item in documents]
    if hide_internal:
        serialized_documents = [
            item.model_copy(update={
                "candidate_structure": {},
                "confirmed_structure": {},
            })
            for item in serialized_documents
        ]
    return OfferDetail(
        **serialize_summary(offer).model_dump(),
        demand_text=offer.demand.source_text,
        source_file_name=offer.demand.source_file_name,
        current_content=clean_offer_content(offer.current_content),
        current_structure=(
            _client_structure(offer.current_structure)
            if hide_internal
            else offer.current_structure
        ),
        current_quality=offer.current_quality,
        revisions=[
            RevisionResponse(
                id=item.id,
                revision_number=item.revision_number,
                origin=item.origin,
                content=clean_offer_content(item.content),
                quality=item.quality,
                modification_percent=float(item.modification_percent)
                if item.modification_percent is not None
                else None,
                created_at=item.created_at,
            )
            for item in revisions
        ],
        reviews=[
            ReviewResponse(
                id=item.id,
                document_id=item.document_id,
                decision=item.decision,
                comment=item.comment,
                director_name=item.director.full_name,
                created_at=item.created_at,
            )
            for item in reviews
        ],
        documents=serialized_documents,
    )


def governed_document(offer: Offer) -> OfferDocument | None:
    """Return the immutable document that represents the current workflow state."""
    documents = sorted(offer.documents or [], key=lambda item: item.version_number)
    if not documents:
        return None
    if offer.status in {OfferStatus.SUBMITTED, OfferStatus.APPROVED, OfferStatus.REJECTED}:
        submitted = [item for item in documents if item.submitted_at is not None]
        return submitted[-1] if submitted else None
    return documents[-1]


@router.get("", response_model=list[OfferSummary])
def list_offers(
    database: DatabaseSession,
    user: CurrentUser,
    status_filter: Annotated[OfferStatus | None, Query(alias="status")] = None,
    engineer_id: int | None = None,
    director_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    client: str | None = None,
) -> list[OfferSummary]:
    query = (
        select(Offer)
        .join(Offer.demand)
        .options(
            selectinload(Offer.engineer),
            selectinload(Offer.demand),
            selectinload(Offer.reviews),
        )
        .order_by(Offer.updated_at.desc())
    )
    if user.role == UserRole.ENGINEER:
        query = query.where(Offer.engineer_id == user.id)
    elif user.role == UserRole.DIRECTOR:
        query = query.where(Offer.status == OfferStatus.SUBMITTED)
    else:
        if status_filter is not None:
            query = query.where(Offer.status == status_filter)
        if engineer_id is not None:
            query = query.where(Offer.engineer_id == engineer_id)
        if director_id is not None:
            query = query.where(
                Offer.id.in_(select(Review.offer_id).where(Review.director_id == director_id))
            )
        if date_from is not None:
            query = query.where(Offer.created_at >= datetime.combine(date_from, time.min, timezone.utc))
        if date_to is not None:
            query = query.where(
                Offer.created_at < datetime.combine(date_to + timedelta(days=1), time.min, timezone.utc)
            )
    offers = list(database.scalars(query).all())
    if user.role == UserRole.ADMIN and client and client.strip():
        needle = client.strip().casefold()
        offers = [item for item in offers if needle in (offer_client(item) or "").casefold()]
    return [serialize_summary(offer) for offer in offers]


@router.get("/{offer_id}", response_model=OfferDetail)
def get_offer(offer_id: int, database: DatabaseSession, user: CurrentUser) -> OfferDetail:
    offer = load_offer(database, offer_id)
    ensure_visible(offer, user)
    return serialize_detail(offer, user)


def _generate_offer(
    payload: GenerateOfferRequest,
    database: Session,
    engineer: User,
    source_file_name: str | None = None,
    started: float | None = None,
    telemetry: ModelTelemetry | None = None,
) -> GenerationResponse:
    started = started if started is not None else monotonic()
    telemetry = telemetry or ModelTelemetry()
    demand = Demand(
        engineer_id=engineer.id,
        source_text=payload.demand_text,
        source_file_name=source_file_name,
    )
    database.add(demand)
    database.flush()
    run = GenerationRun(
        demand_id=demand.id,
        status=GenerationStatus.RUNNING,
        **generation_metadata(),
    )
    database.add(run)
    database.commit()
    demand_id = demand.id
    run_id = run.id

    created_artifact_keys: list[str] = []
    try:
        with collect_model_telemetry(telemetry):
            knowledge_documents = database.scalars(
                select(KnowledgeDocument).where(KnowledgeDocument.review_status == "confirmed")
            ).all()
            retrieval_documents = [
                prepared
                for document in knowledge_documents
                if (prepared := prepare_knowledge_for_retrieval(
                    document.payload,
                    getattr(document, "reviewed_payload", None),
                )) is not None
            ]
            result = generate_from_text(
                payload.demand_text,
                payload.format_offer,
                retrieval_documents,
                payload.offer_type,
            )
        run = database.get(GenerationRun, run.id)
        demand = database.get(Demand, demand.id)
        assert run is not None and demand is not None
        run.duration_ms = int((monotonic() - started) * 1000)
        run.finished_at = datetime.now(timezone.utc)
        if result["status"] == "clarification_needed":
            run.status = GenerationStatus.SUCCEEDED
            demand.extracted_data = result.get("demande_structuree") or {}
            run.result_summary = {
                "status": result["status"],
                "message": result["message"],
                "diagnostics": result.get("diagnostics"),
                "model_metrics": telemetry.as_dict(),
            }
            database.commit()
            return GenerationResponse(status="clarification_needed", message=result["message"])

        demand.extracted_data = result["demande_structuree"]
        content = clean_offer_content(result["draft_text"])
        title = clean_offer_title(
            result["offer_structure"].get("objet") or "Nouvelle offre"
        )
        offer = Offer(
            demand_id=demand.id,
            engineer_id=engineer.id,
            title=title,
            offer_type=result["resolved_offer_type"],
            current_content=content,
            current_structure=result["offer_structure"],
            current_quality=result["quality"],
            confidence=result["confidence"],
        )
        database.add(offer)
        database.flush()
        database.add(
            OfferRevision(
                offer_id=offer.id,
                revision_number=1,
                author_id=engineer.id,
                origin=RevisionOrigin.GENERATED,
                content=offer.current_content,
                structure=offer.current_structure,
                quality=offer.current_quality,
                modification_percent=Decimal("0"),
            )
        )
        try:
            docx = render_offer_word(
                offer.title,
                offer.current_content,
                is_draft=True,
                offer_type=result["resolved_offer_type"],
            )
            processed = process_document(
                offer.id,
                1,
                f"offre-{offer.id}-v1.docx",
                docx,
                get_settings(),
                scan_required=False,
            )
            created_artifact_keys = [
                key
                for key in (processed["docx_storage_key"], processed["pdf_storage_key"])
                if key
            ]
            processed["candidate_structure"] = offer.current_structure
            database.add(
                OfferDocument(
                    offer_id=offer.id,
                    created_by_id=engineer.id,
                    version_number=1,
                    source=DocumentSource.GENERATED,
                    offer_type=offer.offer_type,
                    confirmed_structure=offer.current_structure,
                    confirmed_at=datetime.now(timezone.utc),
                    **processed,
                )
            )
        except Exception:
            logger.exception("Initial DOCX artifact creation failed for offer %s", offer.id)
            raise
        database.add(AuditEvent(actor_id=engineer.id, offer_id=offer.id, event_type="offer.generated"))
        run.offer_id = offer.id
        run.status = GenerationStatus.SUCCEEDED
        run.extraction_quality = result["quality"]
        run.result_summary = {
            "confidence": result["confidence"],
            "requested_offer_type": result["requested_offer_type"],
            "resolved_offer_type": result["resolved_offer_type"],
            "offer_type_rationale": result["offer_type_rationale"],
            "model_metrics": telemetry.as_dict(),
        }
        database.commit()
        return GenerationResponse(
            status="draft_generated",
            offer=serialize_detail(load_offer(database, offer.id), engineer),
        )
    except Exception as error:
        logger.exception("Offer generation failed for demand_id=%s", demand_id)
        if created_artifact_keys:
            storage = ArtifactStorage(get_settings().artifact_storage_root)
            for key in created_artifact_keys:
                storage.delete(key)
        database.rollback()
        run = database.get(GenerationRun, run_id)
        if run is not None:
            run.status = GenerationStatus.FAILED
            run.duration_ms = int((monotonic() - started) * 1000)
            run.finished_at = datetime.now(timezone.utc)
            run.error_message = str(error)[:4000]
            run.result_summary = {"model_metrics": telemetry.as_dict()}
            database.add(
                Incident(
                    offer_id=run.offer_id,
                    generation_run_id=run.id,
                    reported_by_id=engineer.id,
                    description="La génération automatique de l'offre a échoué.",
                )
            )
            database.add(
                AuditEvent(
                    actor_id=engineer.id,
                    offer_id=run.offer_id,
                    event_type="incident.automatic_created",
                    details={"generation_run_id": run.id},
                )
            )
            database.commit()
        raise HTTPException(status_code=502, detail="La génération a échoué") from error


@router.post("/generate", response_model=GenerationResponse)
def generate_offer(
    payload: GenerateOfferRequest,
    database: DatabaseSession,
    engineer: User = Depends(require_roles(UserRole.ENGINEER)),
) -> GenerationResponse:
    return _generate_offer(payload, database, engineer)


@router.post("/generate-pdf", response_model=GenerationResponse)
async def generate_offer_from_pdf(
    database: DatabaseSession,
    file: UploadFile = File(...),
    format_offer: str | None = Form(default=None),
    offer_type: str = Form(default="auto"),
    engineer: User = Depends(require_roles(UserRole.ENGINEER)),
) -> GenerationResponse:
    started = monotonic()
    telemetry = ModelTelemetry()
    if format_offer not in {None, "simple", "cahier_des_charges"}:
        raise HTTPException(status_code=422, detail="Format d'offre invalide")
    if offer_type not in {"auto", "commercial", "technical"}:
        raise HTTPException(status_code=422, detail="Type d'offre invalide")
    with collect_model_telemetry(telemetry):
        content, name = await read_validated_pdf(file, get_settings().upload_max_bytes)
        try:
            demand_text = await run_in_threadpool(extract_demand_pdf, content, name)
        except Exception as error:
            logger.exception("Demand PDF extraction failed for %s", name)
            raise HTTPException(status_code=422, detail="Lecture du PDF impossible") from error
        return await run_in_threadpool(
            _generate_offer,
            GenerateOfferRequest(
                demand_text=demand_text,
                format_offer=format_offer,
                offer_type=offer_type,
            ),
            database,
            engineer,
            name,
            started,
            telemetry,
        )


@router.post("/{offer_id}/revise", response_model=OfferDetail)
def revise_offer(
    offer_id: int,
    payload: ReviseOfferRequest,
    database: DatabaseSession,
    engineer: User = Depends(require_roles(UserRole.ENGINEER)),
) -> OfferDetail:
    offer = load_offer(database, offer_id)
    ensure_visible(offer, engineer)
    if offer.status not in {OfferStatus.DRAFT, OfferStatus.CHANGES_REQUESTED}:
        raise HTTPException(status_code=409, detail="Cette offre ne peut plus être modifiée")
    revision_artifact_keys: list[str] = []
    try:
        structure, content, coverage = revise_structure(
            offer.current_structure,
            payload.instruction,
            offer.demand.extracted_data,
            offer.demand.source_text,
        )
    except RevisionNotAppliedError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except Exception as error:
        logger.exception("Offer revision failed for offer %s", offer.id)
        raise HTTPException(
            status_code=502,
            detail=(
                "Le service de modification n'a pas pu terminer la revision. "
                "Veuillez reessayer."
            ),
        ) from error
    quality = validate_revision(content, offer.demand.extracted_data, structure, coverage)
    blocking_warnings = quality.get("blocking_warnings") or []
    if blocking_warnings:
        raise HTTPException(
            status_code=422,
            detail=(
                "La modification a été annulée car elle dégraderait l'offre : "
                + " ".join(str(warning) for warning in blocking_warnings)
            ),
        )
    generated = min(offer.revisions, key=lambda item: item.revision_number).content
    modification = Decimal(str(round((1 - SequenceMatcher(None, generated, content).ratio()) * 100, 2)))
    next_number = max(item.revision_number for item in offer.revisions) + 1
    origin = (
        RevisionOrigin.REQUESTED_CHANGE
        if offer.status == OfferStatus.CHANGES_REQUESTED
        else RevisionOrigin.ENGINEER_EDIT
    )
    content = clean_offer_content(content)
    offer.current_content = content
    offer.current_structure = structure
    offer.current_quality = quality
    database.add(
        OfferRevision(
            offer_id=offer.id,
            revision_number=next_number,
            author_id=engineer.id,
            origin=origin,
            content=content,
            structure=structure,
            quality=quality,
            modification_percent=modification,
        )
    )
    try:
        document_number = max(
            (item.version_number for item in offer.documents or []),
            default=0,
        ) + 1
        docx = render_offer_word(
            offer.title,
            content,
            is_draft=True,
            offer_type=offer.offer_type,
        )
        processed = process_document(
            offer.id,
            document_number,
            f"offre-{offer.id}-v{document_number}.docx",
            docx,
            get_settings(),
            scan_required=False,
        )
        revision_artifact_keys = [
            key
            for key in (processed["docx_storage_key"], processed["pdf_storage_key"])
            if key
        ]
        processed["candidate_structure"] = structure
        database.add(
            OfferDocument(
                offer_id=offer.id,
                parent_id=max(offer.documents, key=lambda item: item.version_number).id
                if offer.documents
                else None,
                created_by_id=engineer.id,
                version_number=document_number,
                source=DocumentSource.GENERATED,
                offer_type=offer.offer_type,
                confirmed_structure=structure,
                confirmed_at=datetime.now(timezone.utc),
                **processed,
            )
        )
    except Exception as error:
        logger.exception("Revised DOCX artifact creation failed for offer %s", offer.id)
        raise HTTPException(status_code=500, detail="La version Word n'a pas pu être créée") from error
    database.add(
        AuditEvent(
            actor_id=engineer.id,
            offer_id=offer.id,
            event_type="offer.revised",
            details={"instruction": payload.instruction, "revision": next_number},
        )
    )
    try:
        database.commit()
    except Exception:
        database.rollback()
        if revision_artifact_keys:
            storage = ArtifactStorage(get_settings().artifact_storage_root)
            for key in revision_artifact_keys:
                storage.delete(key)
        raise
    return serialize_detail(load_offer(database, offer.id), engineer)


@router.post("/{offer_id}/submit", response_model=OfferDetail)
def submit_offer(
    offer_id: int,
    database: DatabaseSession,
    engineer: User = Depends(require_roles(UserRole.ENGINEER)),
) -> OfferDetail:
    offer = load_offer(database, offer_id, True)
    ensure_visible(offer, engineer)
    if not can_transition(offer.status, OfferStatus.SUBMITTED):
        raise HTTPException(status_code=409, detail="Cette offre ne peut pas être soumise")
    documents = sorted(offer.documents or [], key=lambda item: item.version_number)
    if not documents:
        raise HTTPException(status_code=409, detail="Une version DOCX est obligatoire")
    document = documents[-1]
    if document.conversion_status != ConversionStatus.READY:
        raise HTTPException(status_code=409, detail="L'aperçu PDF n'est pas disponible")
    if document.scan_status not in {ScanStatus.CLEAN, ScanStatus.NOT_REQUIRED}:
        raise HTTPException(status_code=409, detail="L'analyse antivirus n'est pas terminée")
    if document.confirmed_at is None:
        raise HTTPException(status_code=409, detail="Les données extraites doivent être confirmées")
    storage = ArtifactStorage(get_settings().artifact_storage_root)
    policy_text = extract_docx_policy_text(
        storage.read_verified(document.docx_storage_key, document.docx_sha256)
    )
    policy_issues = client_document_policy_issues(
        policy_text,
        document.offer_type,
    )
    if policy_issues:
        raise HTTPException(status_code=422, detail=" ".join(policy_issues))
    document.submitted_at = datetime.now(timezone.utc)
    offer.current_content = clean_offer_content(offer.current_content)
    offer.title = clean_offer_title(offer.title)
    offer.status = OfferStatus.SUBMITTED
    offer.submitted_at = datetime.now(timezone.utc)
    database.add(AuditEvent(actor_id=engineer.id, offer_id=offer.id, event_type="offer.submitted"))
    database.commit()
    return serialize_detail(load_offer(database, offer.id), engineer)


@router.get("/{offer_id}/export/pdf")
def download_offer_pdf(
    offer_id: int,
    database: DatabaseSession,
    user: CurrentUser,
) -> Response:
    offer = load_offer(database, offer_id)
    ensure_visible(offer, user)
    document = governed_document(offer)
    if document is not None and document.pdf_storage_key:
        content = ArtifactStorage(get_settings().artifact_storage_root).read_verified(
            document.pdf_storage_key, document.pdf_sha256
        )
        return Response(
            content=content,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="offre-{offer.id}.pdf"'},
        )
    extracted = offer.demand.extracted_data or {}
    public_content = render_public_offer_structure(offer.current_structure)
    content = render_offer_pdf(
        offer.title,
        public_content,
        is_draft=offer.status != OfferStatus.APPROVED,
        reference=f"OFF-{offer.id:06d}",
        date_text=datetime.now(timezone.utc).strftime("%d/%m/%Y"),
        client=extracted.get("client"),
    )
    return Response(
        content=content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="offre-{offer.id}.pdf"'},
    )


@router.get("/{offer_id}/export/word")
def download_offer_word(
    offer_id: int,
    database: DatabaseSession,
    user: CurrentUser,
) -> Response:
    offer = load_offer(database, offer_id)
    ensure_visible(offer, user)
    document = governed_document(offer)
    if document is not None:
        content = ArtifactStorage(get_settings().artifact_storage_root).read_verified(
            document.docx_storage_key, document.docx_sha256
        )
        return Response(
            content=content,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="offre-{offer.id}.docx"'},
        )
    public_content = render_public_offer_structure(offer.current_structure)
    content = render_offer_word(
        offer.title,
        public_content,
        is_draft=offer.status != OfferStatus.APPROVED,
        offer_type=offer.offer_type,
    )
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="offre-{offer.id}.docx"'},
    )


@router.delete("/{offer_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_offer(
    offer_id: int,
    database: DatabaseSession,
    engineer: User = Depends(require_roles(UserRole.ENGINEER)),
) -> Response:
    offer = load_offer(database, offer_id)
    ensure_visible(offer, engineer)
    if offer.status != OfferStatus.DRAFT:
        raise HTTPException(status_code=409, detail="Seules les offres en brouillon peuvent être supprimées")
    demand = offer.demand
    artifact_keys = [
        key
        for document in offer.documents or []
        for key in (
            document.docx_storage_key,
            document.pdf_storage_key,
            document.reviewed_docx_storage_key,
        )
        if key
    ]
    database.add(
        AuditEvent(
            actor_id=engineer.id,
            event_type="offer.deleted",
            details={"offer_id": offer.id, "title": offer.title, "status": offer.status.value},
        )
    )
    database.execute(
        delete(Demand)
        .where(Demand.id == demand.id)
        .execution_options(synchronize_session=False)
    )
    database.commit()
    if artifact_keys:
        storage = ArtifactStorage(get_settings().artifact_storage_root)
        for key in artifact_keys:
            storage.delete(key)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{offer_id}/reviews", response_model=OfferDetail)
def review_offer(
    offer_id: int,
    payload: ReviewRequest,
    database: DatabaseSession,
    director: User = Depends(require_roles(UserRole.DIRECTOR)),
) -> OfferDetail:
    offer = load_offer(database, offer_id, True)
    targets = {
        ReviewDecision.APPROVE: OfferStatus.APPROVED,
        ReviewDecision.REJECT: OfferStatus.REJECTED,
        ReviewDecision.REQUEST_CHANGES: OfferStatus.CHANGES_REQUESTED,
    }
    target = targets[payload.decision]
    comment = payload.comment.strip() if payload.comment else None
    if payload.decision != ReviewDecision.APPROVE and not comment:
        raise HTTPException(status_code=422, detail="Un commentaire est obligatoire")
    if not can_transition(offer.status, target):
        raise HTTPException(status_code=409, detail="Cette décision n'est pas possible")
    submitted_documents = [item for item in offer.documents or [] if item.submitted_at]
    document = max(submitted_documents, key=lambda item: item.version_number) if submitted_documents else None
    if offer.documents and document is None:
        raise HTTPException(status_code=409, detail="Aucune version documentaire soumise")
    if document and document.conversion_status != ConversionStatus.READY:
        raise HTTPException(status_code=409, detail="L'aperçu PDF n'est pas disponible")
    reviewed_artifact_key: str | None = None
    if document and target == OfferStatus.CHANGES_REQUESTED:
        annotations = [
            (item.selected_text, item.comment, item.director.full_name)
            for item in document.annotations
        ]
        annotations.append((None, comment or "Modifications demandées par la direction", director.full_name))
        storage = ArtifactStorage(get_settings().artifact_storage_root)
        reviewed = add_word_comments(
            storage.read_verified(document.docx_storage_key, document.docx_sha256),
            annotations,
        )
        key, digest, size = storage.write(
            offer.id,
            document.version_number,
            "reviewed.docx",
            reviewed,
        )
        document.reviewed_docx_storage_key = key
        document.reviewed_docx_sha256 = digest
        document.reviewed_docx_size_bytes = size
        reviewed_artifact_key = key
    if document and target == OfferStatus.APPROVED:
        document.approved_at = datetime.now(timezone.utc)
    offer.status = target
    offer.decided_at = datetime.now(timezone.utc) if target != OfferStatus.CHANGES_REQUESTED else None
    database.add(
        Review(
            offer_id=offer.id,
            document_id=document.id if document else None,
            director_id=director.id,
            decision=payload.decision,
            comment=comment,
        )
    )
    database.add(
        AuditEvent(
            actor_id=director.id,
            offer_id=offer.id,
            event_type=f"offer.{target.value}",
            details={
                "comment": comment,
                "document_id": document.id if document else None,
                "document_version": document.version_number if document else None,
            },
        )
    )
    try:
        database.commit()
    except Exception:
        database.rollback()
        if reviewed_artifact_key:
            ArtifactStorage(get_settings().artifact_storage_root).delete(reviewed_artifact_key)
        raise
    if target == OfferStatus.APPROVED and group_effort_rows(offer.current_structure or {}):
        try:
            parent_ticket = generate_ticket_hierarchy(database, offer, director.id)
            database.flush()
            subtickets = database.scalars(
                select(Ticket).where(Ticket.parent_id == parent_ticket.id).with_for_update()
            ).all()
            for ticket in subtickets:
                assign_ticket(database, ticket, director.id, ticket.assignment_mode)
            if any(ticket.assignee_id is not None for ticket in subtickets):
                parent_ticket.status = TicketStatus.ASSIGNED
                database.add(
                    TicketStatusHistory(
                        ticket_id=parent_ticket.id,
                        from_status=TicketStatus.READY,
                        to_status=TicketStatus.ASSIGNED,
                        changed_by_id=director.id,
                        reason="Automatic subticket distribution",
                    )
                )
            database.commit()
        except Exception:
            database.rollback()
            logger.exception("Ticket generation failed for approved offer %s", offer.id)
    return serialize_detail(load_offer(database, offer.id), director)


@router.post("/{offer_id}/incidents", response_model=IncidentResponse, status_code=201)
def create_incident(
    offer_id: int,
    payload: IncidentCreate,
    database: DatabaseSession,
    engineer: User = Depends(require_roles(UserRole.ENGINEER)),
) -> IncidentResponse:
    offer = load_offer(database, offer_id)
    ensure_visible(offer, engineer)
    if payload.generation_run_id is not None:
        run = database.get(GenerationRun, payload.generation_run_id)
        if run is None or not (
            run.offer_id == offer.id or run.demand_id == offer.demand_id
        ):
            raise HTTPException(status_code=422, detail="Ce cycle de génération n'appartient pas à l'offre")
    incident = Incident(
        offer_id=offer.id,
        generation_run_id=payload.generation_run_id,
        reported_by_id=engineer.id,
        description=payload.description,
    )
    database.add(incident)
    database.flush()
    database.add(
        AuditEvent(
            actor_id=engineer.id,
            offer_id=offer.id,
            event_type="incident.created",
            details={"incident_id": incident.id, "generation_run_id": payload.generation_run_id},
        )
    )
    database.commit()
    database.refresh(incident)
    return IncidentResponse(
        id=incident.id,
        offer_id=incident.offer_id,
        generation_run_id=incident.generation_run_id,
        reported_by_id=engineer.id,
        reporter_name=engineer.full_name,
        assigned_admin_id=None,
        assigned_admin_name=None,
        description=incident.description,
        status="open",
        admin_notes=None,
        created_at=incident.created_at,
        updated_at=incident.updated_at,
        resolved_at=None,
    )


@router.post("/{offer_id}/archive", response_model=OfferDetail)
def archive_offer(
    offer_id: int,
    database: DatabaseSession,
    engineer: User = Depends(require_roles(UserRole.ENGINEER)),
) -> OfferDetail:
    offer = load_offer(database, offer_id)
    ensure_visible(offer, engineer)
    if offer.archived_at is not None:
        raise HTTPException(status_code=409, detail="Cette offre est déjà archivée")
    if offer.status != OfferStatus.APPROVED:
        raise HTTPException(status_code=409, detail="Seule une offre approuvée peut être archivée")
    offer.archived_at = datetime.now(timezone.utc)
    database.add(
        AuditEvent(actor_id=engineer.id, offer_id=offer.id, event_type="offer.archived")
    )
    database.commit()
    return serialize_detail(load_offer(database, offer.id), engineer)
