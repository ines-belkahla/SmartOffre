from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from starlette.concurrency import run_in_threadpool

from offer_api.api.dependencies import CurrentUser, DatabaseSession, require_roles
from offer_api.core.config import get_settings
from offer_api.db.models import AuditEvent, OfferDocument, OfferRevision, ReviewAnnotation, User
from offer_api.domain.enums import (
    ConversionStatus,
    DocumentSource,
    OfferStatus,
    RevisionOrigin,
    ScanStatus,
    UserRole,
)
from offer_api.schemas.offers import (
    ConfirmDocumentRequest,
    OfferDocumentResponse,
    ReviewAnnotationRequest,
    ReviewAnnotationResponse,
)
from offer_api.services.antivirus import AntivirusUnavailableError, InfectedDocumentError
from offer_api.services.artifact_storage import ArtifactStorage
from offer_api.services.document_workflow import process_document
from offer_api.services.document_processing import (
    ConversionUnavailableError,
    client_document_policy_issues,
    convert_docx_to_pdf,
    extract_docx,
    extract_docx_policy_text,
)
from offer_api.services.uploads import read_validated_docx

router = APIRouter(prefix="/offers")


def load_document(database, offer_id: int, document_id: int) -> OfferDocument:
    document = database.scalar(
        select(OfferDocument)
        .where(OfferDocument.id == document_id, OfferDocument.offer_id == offer_id)
        .options(
            selectinload(OfferDocument.offer),
            selectinload(OfferDocument.annotations).selectinload(ReviewAnnotation.director),
        )
    )
    if document is None:
        raise HTTPException(status_code=404, detail="Version documentaire introuvable")
    return document


def ensure_document_visible(document: OfferDocument, user: User) -> None:
    if user.role == UserRole.ENGINEER and document.offer.engineer_id != user.id:
        raise HTTPException(status_code=403, detail="Cette offre ne vous appartient pas")
    if user.role == UserRole.DIRECTOR and (
        document.offer.status != OfferStatus.SUBMITTED or document.submitted_at is None
    ):
        raise HTTPException(status_code=403, detail="Cette version n'est pas soumise à la direction")


def serialize_annotation(annotation: ReviewAnnotation) -> ReviewAnnotationResponse:
    return ReviewAnnotationResponse(
        id=annotation.id,
        selected_text=annotation.selected_text,
        comment=annotation.comment,
        director_name=annotation.director.full_name,
        created_at=annotation.created_at,
    )


def serialize_document(document: OfferDocument) -> OfferDocumentResponse:
    annotations = sorted(document.annotations or [], key=lambda item: item.created_at)
    return OfferDocumentResponse(
        id=document.id,
        version_number=document.version_number,
        parent_id=document.parent_id,
        source=document.source,
        offer_type=document.offer_type or getattr(document.offer, "offer_type", "commercial"),
        original_name=document.original_name,
        docx_sha256=document.docx_sha256,
        docx_size_bytes=document.docx_size_bytes,
        pdf_sha256=document.pdf_sha256,
        pdf_size_bytes=document.pdf_size_bytes,
        scan_status=document.scan_status,
        conversion_status=document.conversion_status,
        processing_error=document.processing_error,
        candidate_structure=document.candidate_structure,
        confirmed_structure=document.confirmed_structure,
        confirmed_at=document.confirmed_at,
        submitted_at=document.submitted_at,
        approved_at=document.approved_at,
        reviewed_docx_available=bool(document.reviewed_docx_storage_key),
        annotations=[serialize_annotation(item) for item in annotations],
        created_at=document.created_at,
    )


@router.post("/{offer_id}/documents", response_model=OfferDocumentResponse, status_code=status.HTTP_201_CREATED)
async def upload_offer_document(
    offer_id: int,
    database: DatabaseSession,
    file: UploadFile = File(...),
    engineer: User = Depends(require_roles(UserRole.ENGINEER)),
) -> OfferDocumentResponse:
    from offer_api.api.routes.offers import load_offer

    offer = load_offer(database, offer_id, True)
    if offer.engineer_id != engineer.id:
        raise HTTPException(status_code=403, detail="Cette offre ne vous appartient pas")
    if offer.status not in {OfferStatus.DRAFT, OfferStatus.CHANGES_REQUESTED}:
        raise HTTPException(status_code=409, detail="Cette offre ne peut plus recevoir de document")
    settings = get_settings()
    content, name = await read_validated_docx(
        file,
        settings.upload_max_bytes,
        settings.docx_max_uncompressed_bytes,
        settings.docx_max_entries,
    )
    extracted_text = await run_in_threadpool(extract_docx_policy_text, content)
    policy_issues = client_document_policy_issues(
        extracted_text,
        offer.offer_type,
    )
    if policy_issues:
        raise HTTPException(status_code=422, detail=" ".join(policy_issues))
    documents = sorted(offer.documents or [], key=lambda item: item.version_number)
    version_number = documents[-1].version_number + 1 if documents else 1
    parent_id = documents[-1].id if documents else None
    try:
        processed = await run_in_threadpool(
            process_document,
            offer.id,
            version_number,
            name,
            content,
            settings,
            True,
        )
    except InfectedDocumentError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except AntivirusUnavailableError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    document = OfferDocument(
        offer_id=offer.id,
        parent_id=parent_id,
        created_by_id=engineer.id,
        version_number=version_number,
        source=DocumentSource.ENGINEER_UPLOAD,
        offer_type=offer.offer_type,
        confirmed_structure={},
        **processed,
    )
    database.add(document)
    next_revision = max(
        (item.revision_number for item in offer.revisions or []), default=0
    ) + 1
    offer.current_content = processed["extracted_text"]
    database.add(OfferRevision(
        offer_id=offer.id,
        revision_number=next_revision,
        author_id=engineer.id,
        origin=RevisionOrigin.ENGINEER_EDIT,
        content=offer.current_content,
        structure=offer.current_structure,
        quality=offer.current_quality,
        modification_percent=None,
    ))
    database.add(
        AuditEvent(
            actor_id=engineer.id,
            offer_id=offer.id,
            event_type="offer.document_uploaded",
            details={"version": version_number, "sha256": document.docx_sha256},
        )
    )
    try:
        database.commit()
    except Exception:
        database.rollback()
        storage = ArtifactStorage(settings.artifact_storage_root)
        storage.delete(document.docx_storage_key)
        if document.pdf_storage_key:
            storage.delete(document.pdf_storage_key)
        raise
    loaded = load_document(database, offer.id, document.id)
    return serialize_document(loaded)


@router.put("/{offer_id}/documents/{document_id}/confirmation", response_model=OfferDocumentResponse)
def confirm_offer_document(
    offer_id: int,
    document_id: int,
    payload: ConfirmDocumentRequest,
    database: DatabaseSession,
    engineer: User = Depends(require_roles(UserRole.ENGINEER)),
) -> OfferDocumentResponse:
    document = load_document(database, offer_id, document_id)
    if document.offer.engineer_id != engineer.id:
        raise HTTPException(status_code=403, detail="Cette offre ne vous appartient pas")
    if document.offer.status not in {OfferStatus.DRAFT, OfferStatus.CHANGES_REQUESTED}:
        raise HTTPException(status_code=409, detail="Cette version ne peut plus être confirmée")
    document.confirmed_structure = {
        key.strip(): value.strip()
        for key, value in payload.values.items()
        if key.strip() and value.strip()
    }
    document.confirmed_at = datetime.now(timezone.utc)
    database.add(
        AuditEvent(
            actor_id=engineer.id,
            offer_id=offer_id,
            event_type="offer.document_confirmed",
            details={"version": document.version_number},
        )
    )
    database.commit()
    return serialize_document(load_document(database, offer_id, document_id))


@router.post("/{offer_id}/documents/{document_id}/submit", response_model=OfferDocumentResponse)
def submit_offer_document(
    offer_id: int,
    document_id: int,
    database: DatabaseSession,
    engineer: User = Depends(require_roles(UserRole.ENGINEER)),
) -> OfferDocumentResponse:
    from offer_api.api.routes.offers import load_offer

    offer = load_offer(database, offer_id, True)
    document = next((item for item in offer.documents if item.id == document_id), None)
    if document is None:
        raise HTTPException(status_code=404, detail="Version documentaire introuvable")
    if offer.engineer_id != engineer.id:
        raise HTTPException(status_code=403, detail="Cette offre ne vous appartient pas")
    if offer.status not in {OfferStatus.DRAFT, OfferStatus.CHANGES_REQUESTED}:
        raise HTTPException(status_code=409, detail="Cette offre ne peut pas être soumise")
    latest = max(offer.documents, key=lambda item: item.version_number)
    if latest.id != document.id:
        raise HTTPException(status_code=409, detail="Seule la dernière version peut être soumise")
    if document.scan_status not in {ScanStatus.CLEAN, ScanStatus.NOT_REQUIRED}:
        raise HTTPException(status_code=409, detail="L'analyse antivirus n'est pas terminée")
    if document.conversion_status != ConversionStatus.READY:
        raise HTTPException(status_code=409, detail="L'aperçu PDF n'est pas disponible")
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
    now = datetime.now(timezone.utc)
    document.submitted_at = now
    offer.status = OfferStatus.SUBMITTED
    offer.submitted_at = now
    offer.decided_at = None
    database.add(
        AuditEvent(
            actor_id=engineer.id,
            offer_id=offer_id,
            event_type="offer.document_submitted",
            details={"version": document.version_number, "sha256": document.docx_sha256},
        )
    )
    database.commit()
    return serialize_document(load_document(database, offer_id, document_id))


@router.post("/{offer_id}/documents/{document_id}/conversion/retry", response_model=OfferDocumentResponse)
async def retry_document_conversion(
    offer_id: int,
    document_id: int,
    database: DatabaseSession,
    engineer: User = Depends(require_roles(UserRole.ENGINEER)),
) -> OfferDocumentResponse:
    document = load_document(database, offer_id, document_id)
    if document.offer.engineer_id != engineer.id:
        raise HTTPException(status_code=403, detail="Cette offre ne vous appartient pas")
    if document.offer.status not in {OfferStatus.DRAFT, OfferStatus.CHANGES_REQUESTED}:
        raise HTTPException(status_code=409, detail="Cette conversion ne peut plus être relancée")
    if document.conversion_status != ConversionStatus.FAILED:
        raise HTTPException(status_code=409, detail="Seule une conversion échouée peut être relancée")
    settings = get_settings()
    storage = ArtifactStorage(settings.artifact_storage_root)
    try:
        pdf = await run_in_threadpool(
            convert_docx_to_pdf,
            storage.path(document.docx_storage_key),
            settings.soffice_command,
            settings.conversion_timeout_seconds,
            settings.conversion_concurrency,
        )
    except ConversionUnavailableError as error:
        document.conversion_status = ConversionStatus.FAILED
        document.processing_error = str(error)
        database.commit()
        raise HTTPException(status_code=503, detail=str(error)) from error
    key, digest, size = storage.write(
        offer_id,
        document.version_number,
        "preview.pdf",
        pdf,
    )
    document.pdf_storage_key = key
    document.pdf_sha256 = digest
    document.pdf_size_bytes = size
    document.conversion_status = ConversionStatus.READY
    document.processing_error = None
    database.add(
        AuditEvent(
            actor_id=engineer.id,
            offer_id=offer_id,
            event_type="offer.document_conversion_retried",
            details={"version": document.version_number},
        )
    )
    try:
        database.commit()
    except Exception:
        database.rollback()
        storage.delete(key)
        raise
    return serialize_document(load_document(database, offer_id, document_id))


@router.post("/{offer_id}/documents/{document_id}/annotations", response_model=ReviewAnnotationResponse, status_code=status.HTTP_201_CREATED)
def create_review_annotation(
    offer_id: int,
    document_id: int,
    payload: ReviewAnnotationRequest,
    database: DatabaseSession,
    director: User = Depends(require_roles(UserRole.DIRECTOR)),
) -> ReviewAnnotationResponse:
    from offer_api.api.routes.offers import load_offer

    offer = load_offer(database, offer_id, True)
    document = next((item for item in offer.documents if item.id == document_id), None)
    if document is None:
        raise HTTPException(status_code=404, detail="Version documentaire introuvable")
    ensure_document_visible(document, director)
    comment = payload.comment.strip()
    if not comment:
        raise HTTPException(status_code=422, detail="Le commentaire ne peut pas être vide")
    annotation = ReviewAnnotation(
        document_id=document.id,
        director_id=director.id,
        selected_text=payload.selected_text.strip() if payload.selected_text else None,
        comment=comment,
    )
    annotation.director = director
    database.add(annotation)
    database.commit()
    return serialize_annotation(annotation)


@router.get("/{offer_id}/documents/{document_id}/docx")
def download_document_docx(
    offer_id: int,
    document_id: int,
    database: DatabaseSession,
    user: CurrentUser,
    reviewed: bool = False,
) -> Response:
    document = load_document(database, offer_id, document_id)
    ensure_document_visible(document, user)
    key = document.reviewed_docx_storage_key if reviewed else document.docx_storage_key
    if not key:
        raise HTTPException(status_code=404, detail="Document commenté indisponible")
    expected_digest = (
        document.reviewed_docx_sha256 if reviewed else document.docx_sha256
    )
    content = ArtifactStorage(get_settings().artifact_storage_root).read_verified(
        key, expected_digest
    )
    suffix = "-commentaires" if reviewed else ""
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="offre-{offer_id}-v{document.version_number}{suffix}.docx"'},
    )


@router.get("/{offer_id}/documents/{document_id}/pdf")
def preview_document_pdf(
    offer_id: int,
    document_id: int,
    database: DatabaseSession,
    user: CurrentUser,
) -> Response:
    document = load_document(database, offer_id, document_id)
    ensure_document_visible(document, user)
    if document.conversion_status != ConversionStatus.READY or not document.pdf_storage_key:
        raise HTTPException(status_code=409, detail="L'aperçu PDF n'est pas disponible")
    content = ArtifactStorage(get_settings().artifact_storage_root).read_verified(
        document.pdf_storage_key, document.pdf_sha256
    )
    return Response(
        content=content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="offre-{offer_id}-v{document.version_number}.pdf"'},
    )
