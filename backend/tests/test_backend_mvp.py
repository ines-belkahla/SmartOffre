import asyncio
from datetime import datetime, timezone
from io import BytesIO

import pytest
from fastapi import HTTPException, UploadFile
from pydantic import ValidationError
from starlette.datastructures import Headers

from offer_api.api.routes import offers as offers_route
from offer_api.core.config import Settings
from offer_api.db.models import Demand, Offer, OfferRevision, Ticket, User
from offer_api.domain.enums import (
    OfferStatus,
    ReviewDecision,
    RevisionOrigin,
    UserRole,
)
from offer_api.schemas.admin import IncidentCreate
from offer_api.schemas.offers import GenerateOfferRequest, ReviewRequest
from offer_api.schemas.offers import ReviseOfferRequest
from offer_api.services.uploads import read_validated_pdf
from offer_api.services.pipeline import RevisionNotAppliedError


def user(user_id: int, role: UserRole) -> User:
    return User(
        id=user_id,
        email=f"user-{user_id}@example.com",
        full_name=f"User {user_id}",
        password_hash="unused",
        role=role,
        is_active=True,
    )


def offer_with_status(status: OfferStatus) -> Offer:
    engineer = user(7, UserRole.ENGINEER)
    demand = Demand(id=11, engineer_id=engineer.id, source_text="Client: Acme\nNeed")
    return Offer(
        id=13,
        demand_id=demand.id,
        engineer_id=engineer.id,
        status=status,
        title="Acme offer",
        current_content="Content",
        current_structure={},
        current_quality={},
        demand=demand,
        engineer=engineer,
        revisions=[],
        reviews=[],
    )


class WorkflowDatabase:
    def __init__(self) -> None:
        self.added: list[object] = []
        self.committed = False
        self.rolled_back = False

    def add(self, instance: object) -> None:
        self.added.append(instance)

    def commit(self) -> None:
        self.committed = True

    def rollback(self) -> None:
        self.rolled_back = True


def test_incident_description_is_trimmed_and_nonblank() -> None:
    assert IncidentCreate(description="  generation issue  ").description == "generation issue"
    with pytest.raises(ValidationError):
        IncidentCreate(description="   ")


def test_archive_rejects_nonapproved_and_nonowner(monkeypatch) -> None:
    offer = offer_with_status(OfferStatus.DRAFT)
    monkeypatch.setattr(offers_route, "load_offer", lambda *_args: offer)

    with pytest.raises(HTTPException) as invalid_status:
        offers_route.archive_offer(offer.id, WorkflowDatabase(), offer.engineer)
    assert invalid_status.value.status_code == 409

    offer.status = OfferStatus.APPROVED
    with pytest.raises(HTTPException) as wrong_owner:
        offers_route.archive_offer(offer.id, WorkflowDatabase(), user(8, UserRole.ENGINEER))
    assert wrong_owner.value.status_code == 403


def test_approval_preserves_all_revisions(monkeypatch) -> None:
    offer = offer_with_status(OfferStatus.SUBMITTED)
    offer.current_structure = {
        "effort_rows": [{"nature": "Implementation", "profile_code": "DEV", "jours_homme": 1}]
    }
    now = datetime.now(timezone.utc)
    offer.revisions = [
        OfferRevision(
            id=revision_id,
            offer_id=offer.id,
            revision_number=revision_id,
            origin=RevisionOrigin.GENERATED,
            content=f"revision {revision_id}",
            structure={},
            quality={},
            created_at=now,
        )
        for revision_id in (1, 2)
    ]
    database = WorkflowDatabase()
    monkeypatch.setattr(offers_route, "load_offer", lambda *_args: offer)
    monkeypatch.setattr(offers_route, "serialize_detail", lambda item, *_args: item)
    monkeypatch.setattr(
        offers_route,
        "generate_ticket_hierarchy",
        lambda *_args: Ticket(id=30, offer_id=offer.id, status="ready"),
    )
    database.flush = lambda: None
    database.scalars = lambda _query: type("Rows", (), {"all": lambda self: []})()

    result = offers_route.review_offer(
        offer.id,
        ReviewRequest(decision=ReviewDecision.APPROVE),
        database,
        user(20, UserRole.DIRECTOR),
    )

    assert result.status == OfferStatus.APPROVED
    assert len(result.revisions) == 2
    assert database.committed


def test_approval_without_effort_rows_skips_ticket_generation(monkeypatch) -> None:
    offer = offer_with_status(OfferStatus.SUBMITTED)
    database = WorkflowDatabase()
    monkeypatch.setattr(offers_route, "load_offer", lambda *_args: offer)
    monkeypatch.setattr(offers_route, "serialize_detail", lambda item, *_args: item)
    monkeypatch.setattr(
        offers_route,
        "generate_ticket_hierarchy",
        lambda *_args: pytest.fail("ticket generation should be optional when effort rows are absent"),
    )

    result = offers_route.review_offer(
        offer.id,
        ReviewRequest(decision=ReviewDecision.APPROVE),
        database,
        user(20, UserRole.DIRECTOR),
    )

    assert result.status == OfferStatus.APPROVED
    assert database.committed


def test_ticket_generation_failure_does_not_rollback_approval(monkeypatch) -> None:
    offer = offer_with_status(OfferStatus.SUBMITTED)
    offer.current_structure = {
        "effort_rows": [{"nature": "Implementation", "profile_code": "DEV", "jours_homme": 1}]
    }
    database = WorkflowDatabase()
    monkeypatch.setattr(offers_route, "load_offer", lambda *_args: offer)
    monkeypatch.setattr(offers_route, "serialize_detail", lambda item, *_args: item)
    monkeypatch.setattr(
        offers_route,
        "generate_ticket_hierarchy",
        lambda *_args: (_ for _ in ()).throw(RuntimeError("ticket table unavailable")),
    )

    result = offers_route.review_offer(
        offer.id,
        ReviewRequest(decision=ReviewDecision.APPROVE),
        database,
        user(20, UserRole.DIRECTOR),
    )

    assert result.status == OfferStatus.APPROVED
    assert database.committed
    assert database.rolled_back


def test_blocking_revision_is_not_persisted(monkeypatch) -> None:
    offer = offer_with_status(OfferStatus.DRAFT)
    original_content = offer.current_content
    original_structure = offer.current_structure
    database = WorkflowDatabase()
    monkeypatch.setattr(offers_route, "load_offer", lambda *_args: offer)
    monkeypatch.setattr(
        offers_route,
        "revise_structure",
        lambda *_args: ({"systemes_concernes": []}, "Damaged content", {}),
    )
    monkeypatch.setattr(
        offers_route,
        "validate_revision",
        lambda *_args: {
            "blocking_warnings": ["Systemes de la demande absents : LDAP."],
        },
    )

    with pytest.raises(HTTPException) as rejected:
        offers_route.revise_offer(
            offer.id,
            ReviseOfferRequest(instruction="Ajouter un tableau financier"),
            database,
            offer.engineer,
        )

    assert rejected.value.status_code == 422
    assert offer.current_content == original_content
    assert offer.current_structure == original_structure
    assert database.added == []
    assert database.committed is False


def test_ineffective_revision_is_not_persisted(monkeypatch) -> None:
    offer = offer_with_status(OfferStatus.DRAFT)
    database = WorkflowDatabase()
    monkeypatch.setattr(offers_route, "load_offer", lambda *_args: offer)
    monkeypatch.setattr(
        offers_route,
        "revise_structure",
        lambda *_args: (_ for _ in ()).throw(
            RevisionNotAppliedError("La modification n'a produit aucun changement effectif.")
        ),
    )

    with pytest.raises(HTTPException) as rejected:
        offers_route.revise_offer(
            offer.id,
            ReviseOfferRequest(instruction="Ajouter des tests"),
            database,
            offer.engineer,
        )

    assert rejected.value.status_code == 422
    assert "aucun changement effectif" in rejected.value.detail
    assert database.added == []
    assert database.committed is False


def test_revision_runtime_failure_returns_readable_error(monkeypatch) -> None:
    offer = offer_with_status(OfferStatus.DRAFT)
    database = WorkflowDatabase()
    monkeypatch.setattr(offers_route, "load_offer", lambda *_args: offer)
    monkeypatch.setattr(
        offers_route,
        "revise_structure",
        lambda *_args: (_ for _ in ()).throw(RuntimeError("model unavailable")),
    )

    with pytest.raises(HTTPException) as rejected:
        offers_route.revise_offer(
            offer.id,
            ReviseOfferRequest(instruction="Ajouter des tests"),
            database,
            offer.engineer,
        )

    assert rejected.value.status_code == 502
    assert "Veuillez reessayer" in rejected.value.detail
    assert database.added == []
    assert database.committed is False


def test_pdf_validation_checks_magic_limit_and_safe_name() -> None:
    valid = UploadFile(
        BytesIO(b"%PDF-1.7\ncontent"),
        filename="../unsafe.pdf",
        headers=Headers({"content-type": "application/pdf"}),
    )
    content, name = asyncio.run(read_validated_pdf(valid, 100))
    assert content.startswith(b"%PDF-")
    assert name == "unsafe.pdf"

    invalid = UploadFile(
        BytesIO(b"not a pdf"),
        filename="file.pdf",
        headers=Headers({"content-type": "application/pdf"}),
    )
    with pytest.raises(HTTPException) as bad_magic:
        asyncio.run(read_validated_pdf(invalid, 100))
    assert bad_magic.value.status_code == 422

    oversized = UploadFile(
        BytesIO(b"%PDF-" + b"x" * 20),
        filename="file.pdf",
        headers=Headers({"content-type": "application/pdf"}),
    )
    with pytest.raises(HTTPException) as too_large:
        asyncio.run(read_validated_pdf(oversized, 10))
    assert too_large.value.status_code == 413


def test_production_settings_require_secure_secret_and_cors() -> None:
    with pytest.raises(ValidationError):
        Settings(environment="production", _env_file=None)
    with pytest.raises(ValidationError):
        Settings(
            environment="production",
            jwt_secret_key="x" * 40,
            cors_origins=["*"],
            _env_file=None,
        )

    settings = Settings(
        environment="production",
        jwt_secret_key="x" * 40,
        cors_origins=["https://offers.example.com"],
        _env_file=None,
    )
    assert settings.upload_max_bytes == 25 * 1024 * 1024
