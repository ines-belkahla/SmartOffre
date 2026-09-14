from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from docx import Document
import pytest
from fastapi import HTTPException

from offer_api.api.routes import documents as documents_route
from offer_api.api.routes import offers as offers_route
from offer_api.core.config import Settings
from offer_api.db.models import Demand, Offer, OfferDocument, Review, User
from offer_api.domain.enums import (
    ConversionStatus,
    DocumentSource,
    OfferStatus,
    ReviewDecision,
    ScanStatus,
    UserRole,
)
from offer_api.schemas.offers import ReviewRequest
from offer_api.services.artifact_storage import ArtifactStorage


class Database:
    def __init__(self) -> None:
        self.added: list[object] = []
        self.committed = False

    def add(self, item: object) -> None:
        self.added.append(item)

    def commit(self) -> None:
        self.committed = True


def make_user(user_id: int, role: UserRole) -> User:
    return User(
        id=user_id,
        email=f"user-{user_id}@example.com",
        full_name=f"User {user_id}",
        password_hash="unused",
        role=role,
        is_active=True,
    )


def make_offer_document(status: OfferStatus = OfferStatus.DRAFT) -> tuple[Offer, OfferDocument]:
    engineer = make_user(7, UserRole.ENGINEER)
    demand = Demand(id=2, engineer_id=engineer.id, source_text="Client: Acme")
    offer = Offer(
        id=3,
        demand_id=demand.id,
        engineer_id=engineer.id,
        status=status,
        title="Offer",
        current_content="Content",
        current_structure={},
        current_quality={},
        demand=demand,
        engineer=engineer,
        revisions=[],
        reviews=[],
        documents=[],
    )
    document = OfferDocument(
        id=9,
        offer_id=offer.id,
        created_by_id=engineer.id,
        version_number=1,
        source=DocumentSource.ENGINEER_UPLOAD,
        original_name="offer.docx",
        docx_storage_key="offer.docx",
        docx_sha256="a" * 64,
        docx_size_bytes=100,
        pdf_storage_key="offer.pdf",
        pdf_sha256="b" * 64,
        pdf_size_bytes=200,
        scan_status=ScanStatus.CLEAN,
        conversion_status=ConversionStatus.READY,
        extracted_text="Content",
        candidate_structure={"client": "Acme"},
        confirmed_structure={"client": "Acme"},
        confirmed_at=datetime.now(timezone.utc),
        annotations=[],
        reviews=[],
        created_at=datetime.now(timezone.utc),
    )
    document.offer = offer
    offer.documents = [document]
    return offer, document


def docx_bytes() -> bytes:
    document = Document()
    document.add_paragraph("Commercial terms")
    output = BytesIO()
    document.save(output)
    return output.getvalue()


def test_document_submission_requires_latest_confirmed_ready_version(monkeypatch) -> None:
    offer, document = make_offer_document()
    database = Database()
    monkeypatch.setattr(documents_route, "load_document", lambda *_args: document)
    monkeypatch.setattr(offers_route, "load_offer", lambda *_args: offer)
    monkeypatch.setattr(documents_route, "serialize_document", lambda item: item)
    stored_docx = docx_bytes()
    document.docx_sha256 = sha256(stored_docx).hexdigest()
    monkeypatch.setattr(ArtifactStorage, "read", lambda *_args: stored_docx)

    document.confirmed_at = None
    with pytest.raises(HTTPException) as unconfirmed:
        documents_route.submit_offer_document(offer.id, document.id, database, offer.engineer)
    assert unconfirmed.value.status_code == 409

    document.confirmed_at = datetime.now(timezone.utc)
    result = documents_route.submit_offer_document(offer.id, document.id, database, offer.engineer)
    assert result.submitted_at is not None
    assert offer.status == OfferStatus.SUBMITTED
    assert database.committed


def test_review_is_bound_to_document_and_creates_annotated_derivative(monkeypatch, tmp_path: Path) -> None:
    offer, document = make_offer_document(OfferStatus.SUBMITTED)
    document.submitted_at = datetime.now(timezone.utc)
    storage = ArtifactStorage(tmp_path)
    key, digest, size = storage.write(offer.id, 1, "original.docx", docx_bytes())
    document.docx_storage_key = key
    document.docx_sha256 = digest
    document.docx_size_bytes = size
    database = Database()
    settings = Settings(artifact_storage_root=tmp_path, _env_file=None)
    monkeypatch.setattr(offers_route, "load_offer", lambda *_args: offer)
    monkeypatch.setattr(offers_route, "serialize_detail", lambda item, *_args: item)
    monkeypatch.setattr(offers_route, "get_settings", lambda: settings)

    result = offers_route.review_offer(
        offer.id,
        ReviewRequest(decision=ReviewDecision.REQUEST_CHANGES, comment="Update the price"),
        database,
        make_user(20, UserRole.DIRECTOR),
    )

    assert result.status == OfferStatus.CHANGES_REQUESTED
    assert document.reviewed_docx_storage_key
    assert storage.read(document.reviewed_docx_storage_key)
    review = next(item for item in database.added if isinstance(item, Review))
    assert review.document_id == document.id


def test_director_cannot_preview_unsubmitted_document() -> None:
    _offer, document = make_offer_document(OfferStatus.DRAFT)
    with pytest.raises(HTTPException) as forbidden:
        documents_route.ensure_document_visible(document, make_user(20, UserRole.DIRECTOR))
    assert forbidden.value.status_code == 403
