from datetime import date, datetime, time, timedelta, timezone
from math import ceil
import logging
from threading import Lock

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import func, or_, select
from sqlalchemy.orm import aliased, selectinload
from starlette.concurrency import run_in_threadpool

from offer_api.api.dependencies import DatabaseSession, require_roles
from offer_api.core.config import get_settings
from offer_api.db.models import (
    AuditEvent,
    Demand,
    GenerationRun,
    Incident,
    KnowledgeDocument,
    Offer,
    OfferRevision,
    Review,
    User,
)
from offer_api.domain.enums import GenerationStatus, IncidentStatus, OfferStatus, UserRole
from offer_api.schemas.admin import (
    AdminUserResponse,
    BenchmarkResponse,
    GenerationRunResponse,
    IncidentApiStatus,
    IncidentResponse,
    IncidentUpdate,
    KnowledgeReviewRequest,
    StatisticsResponse,
    TechnicalMetricsResponse,
)
from offer_api.services.benchmark import run_automated_benchmark
from offer_api.schemas.offers import KnowledgeDocumentResponse
from offer_api.services.pipeline import extract_historical_pdf
from offer_api.services.uploads import read_validated_pdf
from offer_api.api.routes.offers import offer_client

router = APIRouter(prefix="/admin")
logger = logging.getLogger(__name__)
_BENCHMARK_LOCK = Lock()


def calculate_statistics(offers: list[Offer]) -> StatisticsResponse:
    quality_values: list[float] = []
    modification_values: list[float] = []
    for offer in offers:
        try:
            quality_values.append(float((offer.current_quality or {})["compliance_rate"]))
        except (KeyError, TypeError, ValueError):
            pass
        if offer.revisions:
            latest = max(offer.revisions, key=lambda item: item.revision_number)
            if latest.modification_percent is not None:
                modification_values.append(float(latest.modification_percent))
    return StatisticsResponse(
        generated=len(offers),
        submitted=sum(offer.status == OfferStatus.SUBMITTED for offer in offers),
        approved=sum(offer.status == OfferStatus.APPROVED for offer in offers),
        rejected=sum(offer.status == OfferStatus.REJECTED for offer in offers),
        changes_requested=sum(offer.status == OfferStatus.CHANGES_REQUESTED for offer in offers),
        average_quality=sum(quality_values) / len(quality_values) if quality_values else None,
        average_modification_percent=(
            sum(modification_values) / len(modification_values) if modification_values else None
        ),
    )


def _ratio(numerator: float, denominator: float) -> float | None:
    return numerator / denominator if denominator else None


def calculate_technical_metrics(runs: list[GenerationRun]) -> TechnicalMetricsResponse:
    durations: list[float] = []
    completed_runs = [run for run in runs if run.status != GenerationStatus.RUNNING]
    compliance_results: list[bool] = []
    coverage_total = 0.0
    coverage_covered = 0.0
    model_metrics: list[dict] = []

    for run in runs:
        if run.duration_ms is not None and run.status != GenerationStatus.RUNNING:
            durations.append(float(run.duration_ms))
        if isinstance(run.extraction_quality, dict) and isinstance(
            run.extraction_quality.get("passed"), bool
        ):
            compliance_results.append(run.extraction_quality["passed"])
        quality = run.extraction_quality if isinstance(run.extraction_quality, dict) else {}
        coverage = quality.get("requirement_coverage")
        if isinstance(coverage, dict):
            total = coverage.get("total")
            covered = coverage.get("covered")
            if isinstance(total, (int, float)) and total >= 0:
                coverage_total += float(total)
            if isinstance(covered, (int, float)) and covered >= 0:
                coverage_covered += float(covered)

        summary = run.result_summary if isinstance(run.result_summary, dict) else {}
        runtime = summary.get("model_metrics")
        if isinstance(runtime, dict):
            model_metrics.append(runtime)

    calls = sum(float(item.get("call_count") or 0) for item in model_metrics)
    retries = sum(float(item.get("retry_count") or 0) for item in model_metrics)
    schema_attempts = sum(float(item.get("schema_attempts") or 0) for item in model_metrics)
    schema_valid = sum(float(item.get("schema_valid_outputs") or 0) for item in model_metrics)
    input_tokens = sum(float(item.get("input_tokens") or 0) for item in model_metrics)
    output_tokens = sum(float(item.get("output_tokens") or 0) for item in model_metrics)
    generation_ms = sum(float(item.get("generation_duration_ms") or 0) for item in model_metrics)
    retrieval_runs = [item for item in model_metrics if item.get("retrieval_query_count")]
    selected_retrieval_runs = [
        item for item in retrieval_runs if float(item.get("retrieval_selected_count") or 0) > 0
    ]
    best_scores = [
        float(item["retrieval_best_similarity"])
        for item in retrieval_runs
        if isinstance(item.get("retrieval_best_similarity"), (int, float))
    ]
    selected_count = sum(
        float(item.get("retrieval_selected_count") or 0) for item in retrieval_runs
    )
    selected_score_total = sum(
        float(item.get("retrieval_average_selected_similarity") or 0)
        * float(item.get("retrieval_selected_count") or 0)
        for item in retrieval_runs
    )
    p95_latency = None
    if durations:
        ordered = sorted(durations)
        p95_latency = ordered[max(0, ceil(0.95 * len(ordered)) - 1)]

    return TechnicalMetricsResponse(
        run_count=len(runs),
        instrumented_run_count=len(model_metrics),
        requirement_coverage_rate=_ratio(coverage_covered, coverage_total),
        schema_valid_output_rate=_ratio(schema_valid, schema_attempts),
        compliance_pass_rate=_ratio(sum(compliance_results), len(compliance_results)),
        p95_end_to_end_latency_ms=p95_latency,
        successful_completion_rate=_ratio(
            sum(run.status == GenerationStatus.SUCCEEDED for run in completed_runs),
            len(completed_runs),
        ),
        retry_rate=_ratio(retries, calls),
        average_input_tokens_per_document=_ratio(input_tokens, len(model_metrics)),
        average_output_tokens_per_document=_ratio(output_tokens, len(model_metrics)),
        output_tokens_per_second=_ratio(output_tokens, generation_ms / 1000),
        average_best_retrieval_similarity=(
            sum(best_scores) / len(best_scores) if best_scores else None
        ),
        retrieval_coverage_rate=_ratio(len(selected_retrieval_runs), len(retrieval_runs)),
        average_selected_retrieval_similarity=_ratio(selected_score_total, selected_count),
    )


def api_incident_status(value: IncidentStatus) -> IncidentApiStatus:
    return "in_progress" if value == IncidentStatus.INVESTIGATING else value.value


def incident_response(
    incident: Incident, reporter_name: str, assigned_admin_name: str | None
) -> IncidentResponse:
    return IncidentResponse(
        id=incident.id,
        offer_id=incident.offer_id,
        generation_run_id=incident.generation_run_id,
        reported_by_id=incident.reported_by_id,
        reporter_name=reporter_name,
        assigned_admin_id=incident.assigned_admin_id,
        assigned_admin_name=assigned_admin_name,
        description=incident.description,
        status=api_incident_status(incident.status),
        admin_notes=incident.admin_notes,
        created_at=incident.created_at,
        updated_at=incident.updated_at,
        resolved_at=incident.resolved_at,
    )


@router.get("/users", response_model=list[AdminUserResponse])
def list_users(
    database: DatabaseSession,
    _admin: User = Depends(require_roles(UserRole.ADMIN)),
) -> list[User]:
    return list(
        database.scalars(
            select(User).order_by(User.full_name.asc(), User.id.asc())
        ).all()
    )


@router.get("/incidents", response_model=list[IncidentResponse])
def list_incidents(
    database: DatabaseSession,
    status: IncidentApiStatus | None = None,
    assigned_admin_id: int | None = None,
    _admin: User = Depends(require_roles(UserRole.ADMIN)),
) -> list[IncidentResponse]:
    reporter = aliased(User)
    assignee = aliased(User)
    query = (
        select(Incident, reporter.full_name, assignee.full_name)
        .join(reporter, Incident.reported_by_id == reporter.id)
        .outerjoin(assignee, Incident.assigned_admin_id == assignee.id)
        .order_by(Incident.created_at.desc())
    )
    if status is not None:
        stored_status = (
            IncidentStatus.INVESTIGATING if status == "in_progress" else IncidentStatus(status)
        )
        query = query.where(Incident.status == stored_status)
    if assigned_admin_id is not None:
        query = query.where(Incident.assigned_admin_id == assigned_admin_id)
    return [incident_response(item, reporter_name, assignee_name) for item, reporter_name, assignee_name in database.execute(query).all()]


@router.patch("/incidents/{incident_id}", response_model=IncidentResponse)
def update_incident(
    incident_id: int,
    payload: IncidentUpdate,
    database: DatabaseSession,
    admin: User = Depends(require_roles(UserRole.ADMIN)),
) -> IncidentResponse:
    incident = database.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident introuvable")
    changes = payload.model_dump(exclude_unset=True)
    if "assigned_admin_id" in changes and changes["assigned_admin_id"] is not None:
        assignee = database.get(User, changes["assigned_admin_id"])
        if assignee is None or assignee.role != UserRole.ADMIN or not assignee.is_active:
            raise HTTPException(status_code=422, detail="L'administrateur assigné est invalide ou inactif")
    else:
        assignee = None
    if "assigned_admin_id" in changes:
        incident.assigned_admin_id = changes["assigned_admin_id"]
    if "admin_notes" in changes:
        incident.admin_notes = changes["admin_notes"]
    if changes.get("status") is not None:
        incident.status = (
            IncidentStatus.INVESTIGATING
            if changes["status"] == "in_progress"
            else IncidentStatus(changes["status"])
        )
        incident.resolved_at = (
            datetime.now(timezone.utc)
            if incident.status == IncidentStatus.RESOLVED
            else None
        )
    database.add(
        AuditEvent(
            actor_id=admin.id,
            offer_id=incident.offer_id,
            event_type="incident.updated",
            details={"incident_id": incident.id, "fields": sorted(changes)},
        )
    )
    database.commit()
    database.refresh(incident)
    if incident.assigned_admin_id is not None and assignee is None:
        assignee = database.get(User, incident.assigned_admin_id)
    reporter = database.get(User, incident.reported_by_id)
    return incident_response(
        incident,
        reporter.full_name if reporter else "Utilisateur inconnu",
        assignee.full_name if assignee else None,
    )


@router.get("/generation-runs/{run_id}", response_model=GenerationRunResponse)
def get_generation_run(
    run_id: int,
    database: DatabaseSession,
    _admin: User = Depends(require_roles(UserRole.ADMIN)),
) -> GenerationRun:
    run = database.get(GenerationRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Cycle de génération introuvable")
    return run


@router.get("/statistics", response_model=StatisticsResponse)
def statistics(
    database: DatabaseSession,
    status: OfferStatus | None = None,
    engineer_id: int | None = None,
    director_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    client: str | None = None,
    _admin: User = Depends(require_roles(UserRole.ADMIN)),
) -> StatisticsResponse:
    filters = []
    if status is not None:
        filters.append(Offer.status == status)
    if engineer_id is not None:
        filters.append(Offer.engineer_id == engineer_id)
    if date_from is not None:
        filters.append(Offer.created_at >= datetime.combine(date_from, time.min, timezone.utc))
    if date_to is not None:
        filters.append(
            Offer.created_at < datetime.combine(date_to + timedelta(days=1), time.min, timezone.utc)
        )
    offers = list(
        database.scalars(
            select(Offer)
            .where(*filters)
            .options(
                selectinload(Offer.demand),
                selectinload(Offer.revisions),
                selectinload(Offer.reviews),
            )
        ).all()
    )
    if director_id is not None:
        offers = [offer for offer in offers if any(review.director_id == director_id for review in offer.reviews)]
    if client and client.strip():
        needle = client.strip().casefold()
        offers = [offer for offer in offers if needle in (offer_client(offer) or "").casefold()]
    return calculate_statistics(offers)


@router.get("/model-metrics", response_model=TechnicalMetricsResponse)
def model_metrics(
    database: DatabaseSession,
    status: OfferStatus | None = None,
    engineer_id: int | None = None,
    director_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    client: str | None = None,
    _admin: User = Depends(require_roles(UserRole.ADMIN)),
) -> TechnicalMetricsResponse:
    filters = []
    if status is not None:
        filters.append(Offer.status == status)
    if engineer_id is not None:
        filters.append(Demand.engineer_id == engineer_id)
    if director_id is not None:
        filters.append(
            GenerationRun.offer_id.in_(
                select(Review.offer_id).where(Review.director_id == director_id)
            )
        )
    if date_from is not None:
        filters.append(
            GenerationRun.started_at >= datetime.combine(date_from, time.min, timezone.utc)
        )
    if date_to is not None:
        filters.append(
            GenerationRun.started_at
            < datetime.combine(date_to + timedelta(days=1), time.min, timezone.utc)
        )
    if client and client.strip():
        pattern = f"%{client.strip().lower()}%"
        filters.append(
            or_(
                func.lower(Demand.source_text).like(pattern),
                func.lower(Offer.title).like(pattern),
            )
        )
    runs = list(
        database.scalars(
            select(GenerationRun)
            .join(Demand, GenerationRun.demand_id == Demand.id)
            .outerjoin(Offer, GenerationRun.offer_id == Offer.id)
            .where(*filters)
        ).all()
    )
    return calculate_technical_metrics(runs)


@router.get("/benchmark/latest", response_model=BenchmarkResponse | None)
def latest_benchmark(
    database: DatabaseSession,
    _admin: User = Depends(require_roles(UserRole.ADMIN)),
) -> BenchmarkResponse | None:
    event = database.scalar(
        select(AuditEvent)
        .where(AuditEvent.event_type == "benchmark.completed")
        .order_by(AuditEvent.created_at.desc())
    )
    if event is None:
        return None
    return BenchmarkResponse.model_validate(event.details)


@router.post("/benchmark/run", response_model=BenchmarkResponse)
def run_benchmark(
    database: DatabaseSession,
    admin: User = Depends(require_roles(UserRole.ADMIN)),
) -> BenchmarkResponse:
    if not _BENCHMARK_LOCK.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Un benchmark est déjà en cours")
    try:
        result = run_automated_benchmark()
        benchmark = BenchmarkResponse.model_validate(result)
        database.add(
            AuditEvent(
                actor_id=admin.id,
                event_type="benchmark.completed",
                details=benchmark.model_dump(mode="json"),
            )
        )
        database.commit()
        return benchmark
    except HTTPException:
        raise
    except Exception as error:
        database.rollback()
        logger.exception("Automated benchmark failed")
        raise HTTPException(status_code=502, detail="Le benchmark automatique a échoué") from error
    finally:
        _BENCHMARK_LOCK.release()


@router.get("/knowledge", response_model=list[KnowledgeDocumentResponse])
def list_knowledge(
    database: DatabaseSession,
    _admin: User = Depends(require_roles(UserRole.ADMIN)),
) -> list[KnowledgeDocument]:
    return list(
        database.scalars(
            select(KnowledgeDocument).order_by(KnowledgeDocument.imported_at.desc())
        ).all()
    )


@router.post("/knowledge", response_model=KnowledgeDocumentResponse)
async def upload_knowledge(
    database: DatabaseSession,
    document_type: str = Form(...),
    file: UploadFile = File(...),
    admin: User = Depends(require_roles(UserRole.ADMIN)),
) -> KnowledgeDocument:
    if document_type not in {"demande", "offre"}:
        raise HTTPException(status_code=422, detail="Type de document invalide")
    content, name = await read_validated_pdf(file, get_settings().upload_max_bytes)

    try:
        payload = await run_in_threadpool(
            extract_historical_pdf, content, name, document_type
        )
        existing = database.scalar(
            select(KnowledgeDocument).where(
                KnowledgeDocument.legacy_document_id == str(payload["document_id"])
            )
        )
        if existing is not None:
            raise HTTPException(status_code=409, detail="Ce document existe déjà")
        document = KnowledgeDocument(
            legacy_document_id=str(payload["document_id"]),
            document_type=document_type,
            source_file_name=name,
            client=payload.get("client"),
            category=payload.get("categorie"),
            payload=payload,
            review_status="confirmed",
            extraction_version="legacy-v1",
        )
        database.add(document)
        database.flush()
        database.add(
            AuditEvent(
                actor_id=admin.id,
                event_type="knowledge.imported",
                details={"document_id": document.legacy_document_id, "file": name},
            )
        )
        database.commit()
        database.refresh(document)
        return document
    except HTTPException:
        database.rollback()
        raise
    except Exception as error:
        logger.exception("Historical PDF extraction failed for %s", name)
        database.rollback()
        raise HTTPException(status_code=502, detail="L'extraction a échoué") from error


@router.patch("/knowledge/{document_id}/review", response_model=KnowledgeDocumentResponse)
def review_knowledge(
    document_id: int,
    payload: KnowledgeReviewRequest,
    database: DatabaseSession,
    admin: User = Depends(require_roles(UserRole.ADMIN)),
) -> KnowledgeDocument:
    document = database.get(KnowledgeDocument, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document historique introuvable")
    if payload.status == "rejected" and payload.reviewed_payload is not None:
        raise HTTPException(
            status_code=422,
            detail="Un document rejeté ne peut pas avoir de contenu validé",
        )
    if (
        payload.status == "confirmed"
        and isinstance(document.payload, dict)
        and document.payload.get("schema_version") == "1"
        and document.payload.get("extraction_issues")
        and payload.reviewed_payload is None
    ):
        raise HTTPException(
            status_code=409,
            detail="Corrigez les problèmes d'extraction avant confirmation",
        )
    document.review_status = payload.status
    document.reviewed_payload = payload.reviewed_payload if payload.status == "confirmed" else None
    document.feedback_note = payload.feedback_note
    document.reviewed_by_id = admin.id
    document.reviewed_at = datetime.now(timezone.utc)
    database.add(AuditEvent(
        actor_id=admin.id,
        event_type="knowledge.reviewed",
        details={"knowledge_document_id": document.id, "status": payload.status},
    ))
    database.commit()
    database.refresh(document)
    return document
