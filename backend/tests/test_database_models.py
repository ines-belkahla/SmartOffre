from sqlalchemy import Enum
from sqlalchemy.dialects import oracle, postgresql

from offer_api.db.base import Base
from offer_api.db.models import Offer, User
from offer_api.db.types import PortableEnum


def test_workflow_tables_are_registered() -> None:
    assert set(Base.metadata.tables) == {
        "attachments",
        "audit_events",
        "demands",
        "generation_runs",
        "incidents",
        "knowledge_documents",
        "offer_revisions",
        "offer_documents",
        "offers",
        "review_annotations",
        "reviews",
        "users",
        "user_profiles",
        "skills",
        "user_skills",
        "user_availability",
        "tickets",
        "ticket_assignments",
        "ticket_status_history",
    }


def test_python_enums_persist_domain_values() -> None:
    user_role = User.__table__.c.role.type
    offer_status = Offer.__table__.c.status.type

    assert isinstance(user_role, PortableEnum)
    assert isinstance(offer_status, PortableEnum)
    postgres_role = user_role.load_dialect_impl(postgresql.dialect())
    postgres_status = offer_status.load_dialect_impl(postgresql.dialect())
    assert isinstance(postgres_role, Enum)
    assert postgres_role.enums == ["engineer", "director", "admin"]
    assert postgres_status.enums == [
        "draft",
        "submitted",
        "changes_requested",
        "rejected",
        "approved",
    ]
    assert "VARCHAR2" in str(user_role.load_dialect_impl(oracle.dialect()).compile(oracle.dialect()))


def test_offer_type_is_bound_to_offer_and_document_records() -> None:
    assert Offer.__table__.c.offer_type.nullable is False
    assert Base.metadata.tables["offer_documents"].c.offer_type.nullable is False
