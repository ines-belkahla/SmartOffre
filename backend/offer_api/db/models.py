from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, declared_attr, mapped_column, relationship

from offer_api.db.base import Base
from offer_api.db.naming import column_name as c
from offer_api.db.naming import database_object_name as n
from offer_api.db.naming import foreign_key as fk
from offer_api.db.naming import table_name as t
from offer_api.db.types import PortableBoolean, PortableEnum, PortableJSON
from offer_api.domain.enums import (
    ConversionStatus,
    DocumentSource,
    GenerationStatus,
    IncidentStatus,
    OfferStatus,
    ReviewDecision,
    RevisionOrigin,
    ScanStatus,
    AssignmentMode,
    TicketStatus,
    UserRole,
)


def database_enum(enum_class: type[StrEnum], name: str, native_enum: bool = True) -> PortableEnum:
    return PortableEnum(enum_class, name, native_enum=native_enum)


class TimestampMixin:
    @declared_attr
    def created_at(cls) -> Mapped[datetime]:
        logical_table = next(name for name in ("users", "demands", "offers", "offer_revisions", "offer_documents", "reviews", "review_annotations", "incidents", "attachments", "user_profiles", "skills", "user_skills", "user_availability", "tickets", "ticket_status_history") if t(name) == cls.__tablename__)
        return mapped_column(c(logical_table, "created_at"), DateTime(timezone=True), server_default=func.now(), nullable=False)


class UpdatedTimestampMixin(TimestampMixin):
    @declared_attr
    def updated_at(cls) -> Mapped[datetime]:
        logical_table = next(name for name in ("users", "demands", "offers", "incidents", "user_profiles", "tickets") if t(name) == cls.__tablename__)
        return mapped_column(
            c(logical_table, "updated_at"), DateTime(timezone=True), server_default=func.now(),
            onupdate=func.now(), nullable=False,
        )


class User(UpdatedTimestampMixin, Base):
    __tablename__ = t("users")
    __table_args__ = (Index(n("users_email_lower_uidx"), func.lower(text(c("users", "email"))), unique=True),)

    id: Mapped[int] = mapped_column(c("users", "id"), BigInteger, Identity(always=True), primary_key=True)
    email: Mapped[str] = mapped_column(c("users", "email"), String(320), nullable=False)
    full_name: Mapped[str] = mapped_column(c("users", "full_name"), String(200), nullable=False)
    password_hash: Mapped[str] = mapped_column(c("users", "password_hash"), String(512), nullable=False)
    role: Mapped[UserRole] = mapped_column(c("users", "role"), database_enum(UserRole, "user_role"))
    is_active: Mapped[bool] = mapped_column(c("users", "is_active"), PortableBoolean(), default=True, nullable=False)

    profiles: Mapped[list[UserProfile]] = relationship(back_populates="user")
    skills: Mapped[list[UserSkill]] = relationship(back_populates="user")
    availability: Mapped[list[UserAvailability]] = relationship(back_populates="user")


class Demand(UpdatedTimestampMixin, Base):
    __tablename__ = t("demands")
    __table_args__ = (CheckConstraint(f"length(trim({c('demands', 'source_text')})) > 0", name=n("source_text_not_blank")),)

    id: Mapped[int] = mapped_column(c("demands", "id"), BigInteger, Identity(always=True), primary_key=True)
    engineer_id: Mapped[int] = mapped_column(c("demands", "engineer_id"), ForeignKey(fk("users", "id")), nullable=False)
    source_text: Mapped[str] = mapped_column(c("demands", "source_text"), Text, nullable=False)
    source_file_name: Mapped[str | None] = mapped_column(c("demands", "source_file_name"), String(500))
    source_file_path: Mapped[str | None] = mapped_column(c("demands", "source_file_path"), String(1000))
    extracted_data: Mapped[dict[str, Any]] = mapped_column(c("demands", "extracted_data"), PortableJSON(), default=dict, nullable=False)

    engineer: Mapped[User] = relationship(foreign_keys=[engineer_id])
    offer: Mapped[Offer | None] = relationship(back_populates="demand")


class Offer(UpdatedTimestampMixin, Base):
    __tablename__ = t("offers")
    __table_args__ = (
        UniqueConstraint(c("offers", "demand_id"), name=n("offers_demand_id_key")),
        Index(n("offers_status_idx"), c("offers", "status")),
        Index(n("offers_engineer_idx"), c("offers", "engineer_id")),
        CheckConstraint(
            f"{c('offers', 'offer_type')} IN ('commercial', 'technical')",
            name=n("offers_offer_type_values"),
        ),
    )

    id: Mapped[int] = mapped_column(c("offers", "id"), BigInteger, Identity(always=True), primary_key=True)
    demand_id: Mapped[int] = mapped_column(c("offers", "demand_id"), ForeignKey(fk("demands", "id"), ondelete="CASCADE"), nullable=False)
    engineer_id: Mapped[int] = mapped_column(c("offers", "engineer_id"), ForeignKey(fk("users", "id")), nullable=False)
    status: Mapped[OfferStatus] = mapped_column(c("offers", "status"), database_enum(OfferStatus, "offer_status"), default=OfferStatus.DRAFT, nullable=False)
    offer_type: Mapped[str] = mapped_column(c("offers", "offer_type"), String(20), default="commercial", nullable=False)
    title: Mapped[str] = mapped_column(c("offers", "title"), String(500), nullable=False)
    current_content: Mapped[str] = mapped_column(c("offers", "current_content"), Text, nullable=False)
    current_structure: Mapped[dict[str, Any]] = mapped_column(c("offers", "current_structure"), PortableJSON(), default=dict, nullable=False)
    current_quality: Mapped[dict[str, Any]] = mapped_column(c("offers", "current_quality"), PortableJSON(), default=dict, nullable=False)
    confidence: Mapped[str | None] = mapped_column(c("offers", "confidence"), String(50))
    submitted_at: Mapped[datetime | None] = mapped_column(c("offers", "submitted_at"), DateTime(timezone=True))
    decided_at: Mapped[datetime | None] = mapped_column(c("offers", "decided_at"), DateTime(timezone=True))
    archived_at: Mapped[datetime | None] = mapped_column(c("offers", "archived_at"), DateTime(timezone=True))

    demand: Mapped[Demand] = relationship(back_populates="offer")
    engineer: Mapped[User] = relationship(foreign_keys=[engineer_id])
    revisions: Mapped[list[OfferRevision]] = relationship(back_populates="offer")
    documents: Mapped[list[OfferDocument]] = relationship(back_populates="offer")
    reviews: Mapped[list[Review]] = relationship(back_populates="offer")
    tickets: Mapped[list[Ticket]] = relationship(back_populates="offer")


class UserProfile(UpdatedTimestampMixin, Base):
    __tablename__ = t("user_profiles")
    __table_args__ = (
        UniqueConstraint(c("user_profiles", "user_id"), c("user_profiles", "profile_code"), name=n("user_profiles_user_profile_key")),
        CheckConstraint(f"{c('user_profiles', 'weekly_capacity_days')} > 0", name=n("user_profiles_capacity_positive")),
    )

    id: Mapped[int] = mapped_column(c("user_profiles", "id"), BigInteger, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(c("user_profiles", "user_id"), ForeignKey(fk("users", "id"), ondelete="CASCADE"), nullable=False)
    profile_code: Mapped[str] = mapped_column(c("user_profiles", "profile_code"), String(50), nullable=False)
    weekly_capacity_days: Mapped[Decimal] = mapped_column(c("user_profiles", "weekly_capacity_days"), Numeric(5, 2), default=Decimal("5"), nullable=False)

    user: Mapped[User] = relationship(back_populates="profiles")


class Skill(TimestampMixin, Base):
    __tablename__ = t("skills")
    __table_args__ = (UniqueConstraint(c("skills", "code"), name=n("skills_code_key")),)

    id: Mapped[int] = mapped_column(c("skills", "id"), BigInteger, Identity(always=True), primary_key=True)
    code: Mapped[str] = mapped_column(c("skills", "code"), String(80), nullable=False)
    name: Mapped[str] = mapped_column(c("skills", "name"), String(200), nullable=False)


class UserSkill(TimestampMixin, Base):
    __tablename__ = t("user_skills")
    __table_args__ = (
        UniqueConstraint(c("user_skills", "user_id"), c("user_skills", "skill_id"), name=n("user_skills_user_skill_key")),
        CheckConstraint(f"{c('user_skills', 'proficiency')} BETWEEN 1 AND 5", name=n("user_skills_proficiency_range")),
    )

    id: Mapped[int] = mapped_column(c("user_skills", "id"), BigInteger, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(c("user_skills", "user_id"), ForeignKey(fk("users", "id"), ondelete="CASCADE"), nullable=False)
    skill_id: Mapped[int] = mapped_column(c("user_skills", "skill_id"), ForeignKey(fk("skills", "id"), ondelete="CASCADE"), nullable=False)
    proficiency: Mapped[int] = mapped_column(c("user_skills", "proficiency"), Integer, default=1, nullable=False)

    user: Mapped[User] = relationship(back_populates="skills")
    skill: Mapped[Skill] = relationship()


class UserAvailability(TimestampMixin, Base):
    __tablename__ = t("user_availability")
    __table_args__ = (
        CheckConstraint(f"{c('user_availability', 'ends_at')} > {c('user_availability', 'starts_at')}", name=n("user_availability_valid_range")),
        CheckConstraint(f"{c('user_availability', 'capacity_days')} >= 0", name=n("user_availability_capacity_nonnegative")),
        Index(n("user_availability_user_range_idx"), c("user_availability", "user_id"), c("user_availability", "starts_at"), c("user_availability", "ends_at")),
    )

    id: Mapped[int] = mapped_column(c("user_availability", "id"), BigInteger, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(c("user_availability", "user_id"), ForeignKey(fk("users", "id"), ondelete="CASCADE"), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(c("user_availability", "starts_at"), DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(c("user_availability", "ends_at"), DateTime(timezone=True), nullable=False)
    capacity_days: Mapped[Decimal] = mapped_column(c("user_availability", "capacity_days"), Numeric(7, 2), nullable=False)

    user: Mapped[User] = relationship(back_populates="availability")


class Ticket(UpdatedTimestampMixin, Base):
    __tablename__ = t("tickets")
    __table_args__ = (
        UniqueConstraint(c("tickets", "offer_id"), c("tickets", "generation_key"), name=n("tickets_offer_generation_key")),
        CheckConstraint(f"{c('tickets', 'estimated_person_days')} >= 0", name=n("tickets_effort_nonnegative")),
        CheckConstraint(f"{c('tickets', 'progress_percent')} BETWEEN 0 AND 100", name=n("tickets_progress_range")),
        CheckConstraint(f"{c('tickets', 'priority')} BETWEEN 1 AND 5", name=n("tickets_priority_range")),
        Index(n("tickets_status_due_idx"), c("tickets", "status"), c("tickets", "due_at")),
        Index(n("tickets_assignee_idx"), c("tickets", "assignee_id")),
    )

    id: Mapped[int] = mapped_column(c("tickets", "id"), BigInteger, Identity(always=True), primary_key=True)
    offer_id: Mapped[int] = mapped_column(c("tickets", "offer_id"), ForeignKey(fk("offers", "id"), ondelete="CASCADE"), nullable=False)
    parent_id: Mapped[int | None] = mapped_column(c("tickets", "parent_id"), ForeignKey(fk("tickets", "id"), ondelete="CASCADE"))
    generation_key: Mapped[str] = mapped_column(c("tickets", "generation_key"), String(200), nullable=False)
    work_type: Mapped[str | None] = mapped_column(c("tickets", "work_type"), String(100))
    required_profile: Mapped[str | None] = mapped_column(c("tickets", "required_profile"), String(50))
    required_skills: Mapped[list[str]] = mapped_column(c("tickets", "required_skills"), PortableJSON(), default=list, nullable=False)
    title: Mapped[str] = mapped_column(c("tickets", "title"), String(500), nullable=False)
    description: Mapped[str] = mapped_column(c("tickets", "description"), Text, default="", nullable=False)
    estimated_person_days: Mapped[Decimal] = mapped_column(c("tickets", "estimated_person_days"), Numeric(8, 2), nullable=False)
    planned_start_at: Mapped[datetime | None] = mapped_column(c("tickets", "planned_start_at"), DateTime(timezone=True))
    due_at: Mapped[datetime | None] = mapped_column(c("tickets", "due_at"), DateTime(timezone=True))
    priority: Mapped[int] = mapped_column(c("tickets", "priority"), Integer, default=3, nullable=False)
    status: Mapped[TicketStatus] = mapped_column(c("tickets", "status"), database_enum(TicketStatus, "ticket_status", native_enum=False), default=TicketStatus.DRAFT, nullable=False)
    assignment_mode: Mapped[AssignmentMode] = mapped_column(c("tickets", "assignment_mode"), database_enum(AssignmentMode, "assignment_mode", native_enum=False), default=AssignmentMode.MANUAL, nullable=False)
    assignee_id: Mapped[int | None] = mapped_column(c("tickets", "assignee_id"), ForeignKey(fk("users", "id"), ondelete="SET NULL"))
    progress_percent: Mapped[int] = mapped_column(c("tickets", "progress_percent"), Integer, default=0, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(c("tickets", "completed_at"), DateTime(timezone=True))

    offer: Mapped[Offer] = relationship(back_populates="tickets")
    parent: Mapped[Ticket | None] = relationship(remote_side=[id], back_populates="children")
    children: Mapped[list[Ticket]] = relationship(back_populates="parent")
    assignee: Mapped[User | None] = relationship(foreign_keys=[assignee_id])
    assignments: Mapped[list[TicketAssignment]] = relationship(back_populates="ticket")
    status_history: Mapped[list[TicketStatusHistory]] = relationship(back_populates="ticket")


class TicketAssignment(Base):
    __tablename__ = t("ticket_assignments")
    __table_args__ = (Index(n("ticket_assignments_ticket_idx"), c("ticket_assignments", "ticket_id"), c("ticket_assignments", "assigned_at")),)

    id: Mapped[int] = mapped_column(c("ticket_assignments", "id"), BigInteger, Identity(always=True), primary_key=True)
    ticket_id: Mapped[int] = mapped_column(c("ticket_assignments", "ticket_id"), ForeignKey(fk("tickets", "id"), ondelete="CASCADE"), nullable=False)
    assignee_id: Mapped[int] = mapped_column(c("ticket_assignments", "assignee_id"), ForeignKey(fk("users", "id")), nullable=False)
    assigned_by_id: Mapped[int] = mapped_column(c("ticket_assignments", "assigned_by_id"), ForeignKey(fk("users", "id")), nullable=False)
    mode: Mapped[AssignmentMode] = mapped_column(c("ticket_assignments", "mode"), database_enum(AssignmentMode, "ticket_assignment_mode"), nullable=False)
    is_override: Mapped[bool] = mapped_column(c("ticket_assignments", "is_override"), PortableBoolean(), default=False, nullable=False)
    reason: Mapped[str | None] = mapped_column(c("ticket_assignments", "reason"), Text)
    assigned_at: Mapped[datetime] = mapped_column(c("ticket_assignments", "assigned_at"), DateTime(timezone=True), server_default=func.now(), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(c("ticket_assignments", "ended_at"), DateTime(timezone=True))

    ticket: Mapped[Ticket] = relationship(back_populates="assignments")


class TicketStatusHistory(TimestampMixin, Base):
    __tablename__ = t("ticket_status_history")
    __table_args__ = (Index(n("ticket_status_history_ticket_idx"), c("ticket_status_history", "ticket_id"), c("ticket_status_history", "created_at")),)

    id: Mapped[int] = mapped_column(c("ticket_status_history", "id"), BigInteger, Identity(always=True), primary_key=True)
    ticket_id: Mapped[int] = mapped_column(c("ticket_status_history", "ticket_id"), ForeignKey(fk("tickets", "id"), ondelete="CASCADE"), nullable=False)
    from_status: Mapped[TicketStatus | None] = mapped_column(c("ticket_status_history", "from_status"), database_enum(TicketStatus, "ticket_history_from_status", native_enum=False))
    to_status: Mapped[TicketStatus] = mapped_column(c("ticket_status_history", "to_status"), database_enum(TicketStatus, "ticket_history_to_status", native_enum=False), nullable=False)
    changed_by_id: Mapped[int | None] = mapped_column(c("ticket_status_history", "changed_by_id"), ForeignKey(fk("users", "id"), ondelete="SET NULL"))
    reason: Mapped[str | None] = mapped_column(c("ticket_status_history", "reason"), Text)

    ticket: Mapped[Ticket] = relationship(back_populates="status_history")


class OfferRevision(TimestampMixin, Base):
    __tablename__ = t("offer_revisions")
    __table_args__ = (
        UniqueConstraint(c("offer_revisions", "offer_id"), c("offer_revisions", "revision_number"), name=n("offer_revisions_offer_id_revision_number_key")),
        CheckConstraint(
            f"{c('offer_revisions', 'modification_percent')} IS NULL OR "
            f"{c('offer_revisions', 'modification_percent')} BETWEEN 0 AND 100",
            name=n("modification_percent_range"),
        ),
    )

    id: Mapped[int] = mapped_column(c("offer_revisions", "id"), BigInteger, Identity(always=True), primary_key=True)
    offer_id: Mapped[int] = mapped_column(c("offer_revisions", "offer_id"), ForeignKey(fk("offers", "id"), ondelete="CASCADE"), nullable=False)
    revision_number: Mapped[int] = mapped_column(c("offer_revisions", "revision_number"), Integer, nullable=False)
    author_id: Mapped[int | None] = mapped_column(c("offer_revisions", "author_id"), ForeignKey(fk("users", "id")))
    origin: Mapped[RevisionOrigin] = mapped_column(c("offer_revisions", "origin"), database_enum(RevisionOrigin, "revision_origin"), nullable=False)
    content: Mapped[str] = mapped_column(c("offer_revisions", "content"), Text, nullable=False)
    structure: Mapped[dict[str, Any]] = mapped_column(c("offer_revisions", "structure"), PortableJSON(), default=dict, nullable=False)
    quality: Mapped[dict[str, Any]] = mapped_column(c("offer_revisions", "quality"), PortableJSON(), default=dict, nullable=False)
    modification_percent: Mapped[Decimal | None] = mapped_column(c("offer_revisions", "modification_percent"), Numeric(5, 2))

    offer: Mapped[Offer] = relationship(back_populates="revisions")
    author: Mapped[User | None] = relationship(foreign_keys=[author_id])


class OfferDocument(TimestampMixin, Base):
    __tablename__ = t("offer_documents")
    __table_args__ = (
        UniqueConstraint(
            c("offer_documents", "offer_id"),
            c("offer_documents", "version_number"),
            name=n("offer_documents_offer_id_version_number_key"),
        ),
        UniqueConstraint(c("offer_documents", "docx_storage_key"), name=n("offer_documents_docx_storage_key_key")),
        UniqueConstraint(c("offer_documents", "pdf_storage_key"), name=n("offer_documents_pdf_storage_key_key")),
        CheckConstraint(f"{c('offer_documents', 'docx_size_bytes')} >= 0", name=n("offer_documents_docx_size_nonnegative")),
        CheckConstraint(
            f"{c('offer_documents', 'pdf_size_bytes')} IS NULL OR {c('offer_documents', 'pdf_size_bytes')} >= 0",
            name=n("offer_documents_pdf_size_nonnegative"),
        ),
        CheckConstraint(
            f"{c('offer_documents', 'source')} IN ('generated', 'engineer_upload')",
            name=n("offer_documents_source_values"),
        ),
        CheckConstraint(
            f"{c('offer_documents', 'scan_status')} IN ('not_required', 'pending', 'clean', 'infected', 'failed')",
            name=n("offer_documents_scan_status_values"),
        ),
        CheckConstraint(
            f"{c('offer_documents', 'conversion_status')} IN ('pending', 'ready', 'failed')",
            name=n("offer_documents_conversion_status_values"),
        ),
        CheckConstraint(
            f"{c('offer_documents', 'offer_type')} IN ('commercial', 'technical')",
            name=n("offer_documents_offer_type_values"),
        ),
        Index(n("offer_documents_offer_idx"), c("offer_documents", "offer_id"), c("offer_documents", "version_number")),
    )

    id: Mapped[int] = mapped_column(c("offer_documents", "id"), BigInteger, Identity(always=True), primary_key=True)
    offer_id: Mapped[int] = mapped_column(c("offer_documents", "offer_id"), ForeignKey(fk("offers", "id"), ondelete="CASCADE"), nullable=False)
    parent_id: Mapped[int | None] = mapped_column(c("offer_documents", "parent_id"), ForeignKey(fk("offer_documents", "id"), ondelete="SET NULL"))
    created_by_id: Mapped[int] = mapped_column(c("offer_documents", "created_by_id"), ForeignKey(fk("users", "id")), nullable=False)
    version_number: Mapped[int] = mapped_column(c("offer_documents", "version_number"), Integer, nullable=False)
    source: Mapped[DocumentSource] = mapped_column(c("offer_documents", "source"), database_enum(DocumentSource, "document_source"), nullable=False)
    offer_type: Mapped[str] = mapped_column(c("offer_documents", "offer_type"), String(20), default="commercial", nullable=False)
    original_name: Mapped[str] = mapped_column(c("offer_documents", "original_name"), String(500), nullable=False)
    docx_storage_key: Mapped[str] = mapped_column(c("offer_documents", "docx_storage_key"), String(1000), nullable=False)
    docx_sha256: Mapped[str] = mapped_column(c("offer_documents", "docx_sha256"), String(64), nullable=False)
    docx_size_bytes: Mapped[int] = mapped_column(c("offer_documents", "docx_size_bytes"), BigInteger, nullable=False)
    pdf_storage_key: Mapped[str | None] = mapped_column(c("offer_documents", "pdf_storage_key"), String(1000))
    pdf_sha256: Mapped[str | None] = mapped_column(c("offer_documents", "pdf_sha256"), String(64))
    pdf_size_bytes: Mapped[int | None] = mapped_column(c("offer_documents", "pdf_size_bytes"), BigInteger)
    scan_status: Mapped[ScanStatus] = mapped_column(c("offer_documents", "scan_status"), database_enum(ScanStatus, "scan_status"), nullable=False)
    conversion_status: Mapped[ConversionStatus] = mapped_column(c("offer_documents", "conversion_status"), database_enum(ConversionStatus, "conversion_status"), nullable=False)
    processing_error: Mapped[str | None] = mapped_column(c("offer_documents", "processing_error"), Text)
    extracted_text: Mapped[str] = mapped_column(c("offer_documents", "extracted_text"), Text, nullable=False)
    candidate_structure: Mapped[dict[str, Any]] = mapped_column(c("offer_documents", "candidate_structure"), PortableJSON(), default=dict, nullable=False)
    confirmed_structure: Mapped[dict[str, Any]] = mapped_column(c("offer_documents", "confirmed_structure"), PortableJSON(), default=dict, nullable=False)
    confirmed_at: Mapped[datetime | None] = mapped_column(c("offer_documents", "confirmed_at"), DateTime(timezone=True))
    submitted_at: Mapped[datetime | None] = mapped_column(c("offer_documents", "submitted_at"), DateTime(timezone=True))
    approved_at: Mapped[datetime | None] = mapped_column(c("offer_documents", "approved_at"), DateTime(timezone=True))
    reviewed_docx_storage_key: Mapped[str | None] = mapped_column(c("offer_documents", "reviewed_docx_storage_key"), String(1000))
    reviewed_docx_sha256: Mapped[str | None] = mapped_column(c("offer_documents", "reviewed_docx_sha256"), String(64))
    reviewed_docx_size_bytes: Mapped[int | None] = mapped_column(c("offer_documents", "reviewed_docx_size_bytes"), BigInteger)

    offer: Mapped[Offer] = relationship(back_populates="documents")
    parent: Mapped[OfferDocument | None] = relationship(remote_side=[id])
    created_by: Mapped[User] = relationship(foreign_keys=[created_by_id])
    reviews: Mapped[list[Review]] = relationship(back_populates="document")
    annotations: Mapped[list[ReviewAnnotation]] = relationship(back_populates="document")


class Review(TimestampMixin, Base):
    __tablename__ = t("reviews")
    __table_args__ = (
        CheckConstraint(
            f"{c('reviews', 'decision')} = 'approve' OR "
            f"({c('reviews', 'comment')} IS NOT NULL AND length(trim({c('reviews', 'comment')})) > 0)",
            name=n("comment_required_for_negative_decision"),
        ),
        Index(n("reviews_offer_idx"), c("reviews", "offer_id"), c("reviews", "created_at")),
    )

    id: Mapped[int] = mapped_column(c("reviews", "id"), BigInteger, Identity(always=True), primary_key=True)
    offer_id: Mapped[int] = mapped_column(c("reviews", "offer_id"), ForeignKey(fk("offers", "id"), ondelete="CASCADE"), nullable=False)
    document_id: Mapped[int | None] = mapped_column(c("reviews", "document_id"), ForeignKey(fk("offer_documents", "id"), ondelete="SET NULL"))
    director_id: Mapped[int] = mapped_column(c("reviews", "director_id"), ForeignKey(fk("users", "id")), nullable=False)
    decision: Mapped[ReviewDecision] = mapped_column(c("reviews", "decision"), database_enum(ReviewDecision, "review_decision"), nullable=False)
    comment: Mapped[str | None] = mapped_column(c("reviews", "comment"), Text)

    offer: Mapped[Offer] = relationship(back_populates="reviews")
    document: Mapped[OfferDocument | None] = relationship(back_populates="reviews")
    director: Mapped[User] = relationship(foreign_keys=[director_id])


class ReviewAnnotation(TimestampMixin, Base):
    __tablename__ = t("review_annotations")
    __table_args__ = (Index(n("review_annotations_document_idx"), c("review_annotations", "document_id"), c("review_annotations", "created_at")),)

    id: Mapped[int] = mapped_column(c("review_annotations", "id"), BigInteger, Identity(always=True), primary_key=True)
    document_id: Mapped[int] = mapped_column(c("review_annotations", "document_id"), ForeignKey(fk("offer_documents", "id"), ondelete="CASCADE"), nullable=False)
    director_id: Mapped[int] = mapped_column(c("review_annotations", "director_id"), ForeignKey(fk("users", "id")), nullable=False)
    selected_text: Mapped[str | None] = mapped_column(c("review_annotations", "selected_text"), Text)
    comment: Mapped[str] = mapped_column(c("review_annotations", "comment"), Text, nullable=False)

    document: Mapped[OfferDocument] = relationship(back_populates="annotations")
    director: Mapped[User] = relationship(foreign_keys=[director_id])


class GenerationRun(Base):
    __tablename__ = t("generation_runs")
    __table_args__ = (CheckConstraint(f"{c('generation_runs', 'duration_ms')} IS NULL OR {c('generation_runs', 'duration_ms')} >= 0", name=n("duration_nonnegative")),)

    id: Mapped[int] = mapped_column(c("generation_runs", "id"), BigInteger, Identity(always=True), primary_key=True)
    demand_id: Mapped[int] = mapped_column(c("generation_runs", "demand_id"), ForeignKey(fk("demands", "id"), ondelete="CASCADE"), nullable=False)
    offer_id: Mapped[int | None] = mapped_column(c("generation_runs", "offer_id"), ForeignKey(fk("offers", "id"), ondelete="SET NULL"))
    status: Mapped[GenerationStatus] = mapped_column(c("generation_runs", "status"), database_enum(GenerationStatus, "generation_status"), nullable=False)
    text_model: Mapped[str | None] = mapped_column(c("generation_runs", "text_model"), String(200))
    vision_model: Mapped[str | None] = mapped_column(c("generation_runs", "vision_model"), String(200))
    embedding_model: Mapped[str | None] = mapped_column(c("generation_runs", "embedding_model"), String(200))
    prompt_version: Mapped[str | None] = mapped_column(c("generation_runs", "prompt_version"), String(100))
    duration_ms: Mapped[int | None] = mapped_column(c("generation_runs", "duration_ms"), Integer)
    extraction_quality: Mapped[dict[str, Any]] = mapped_column(c("generation_runs", "extraction_quality"), PortableJSON(), default=dict, nullable=False)
    result_summary: Mapped[dict[str, Any]] = mapped_column(c("generation_runs", "result_summary"), PortableJSON(), default=dict, nullable=False)
    error_message: Mapped[str | None] = mapped_column(c("generation_runs", "error_message"), Text)
    started_at: Mapped[datetime] = mapped_column(c("generation_runs", "started_at"), DateTime(timezone=True), server_default=func.now(), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(c("generation_runs", "finished_at"), DateTime(timezone=True))


class Incident(UpdatedTimestampMixin, Base):
    __tablename__ = t("incidents")
    __table_args__ = (
        CheckConstraint(f"length(trim({c('incidents', 'description')})) > 0", name=n("description_not_blank")),
        Index(n("incidents_status_idx"), c("incidents", "status")),
    )

    id: Mapped[int] = mapped_column(c("incidents", "id"), BigInteger, Identity(always=True), primary_key=True)
    offer_id: Mapped[int | None] = mapped_column(c("incidents", "offer_id"), ForeignKey(fk("offers", "id"), ondelete="SET NULL"))
    generation_run_id: Mapped[int | None] = mapped_column(c("incidents", "generation_run_id"), ForeignKey(fk("generation_runs", "id"), ondelete="SET NULL"))
    reported_by_id: Mapped[int] = mapped_column(c("incidents", "reported_by_id"), ForeignKey(fk("users", "id")), nullable=False)
    assigned_admin_id: Mapped[int | None] = mapped_column(c("incidents", "assigned_admin_id"), ForeignKey(fk("users", "id")))
    description: Mapped[str] = mapped_column(c("incidents", "description"), Text, nullable=False)
    status: Mapped[IncidentStatus] = mapped_column(c("incidents", "status"), database_enum(IncidentStatus, "incident_status"), default=IncidentStatus.OPEN, nullable=False)
    admin_notes: Mapped[str | None] = mapped_column(c("incidents", "admin_notes"), Text)
    resolved_at: Mapped[datetime | None] = mapped_column(c("incidents", "resolved_at"), DateTime(timezone=True))


class Attachment(TimestampMixin, Base):
    __tablename__ = t("attachments")
    __table_args__ = (
        CheckConstraint(
            f"(({c('attachments', 'demand_id')} IS NOT NULL AND {c('attachments', 'offer_id')} IS NULL) OR "
            f"({c('attachments', 'demand_id')} IS NULL AND {c('attachments', 'offer_id')} IS NOT NULL))",
            name=n("one_parent"),
        ),
        CheckConstraint(f"{c('attachments', 'size_bytes')} >= 0", name=n("size_nonnegative")),
    )

    id: Mapped[int] = mapped_column(c("attachments", "id"), BigInteger, Identity(always=True), primary_key=True)
    demand_id: Mapped[int | None] = mapped_column(c("attachments", "demand_id"), ForeignKey(fk("demands", "id"), ondelete="CASCADE"))
    offer_id: Mapped[int | None] = mapped_column(c("attachments", "offer_id"), ForeignKey(fk("offers", "id"), ondelete="CASCADE"))
    original_name: Mapped[str] = mapped_column(c("attachments", "original_name"), String(500), nullable=False)
    storage_path: Mapped[str] = mapped_column(c("attachments", "storage_path"), String(1000), nullable=False)
    content_type: Mapped[str] = mapped_column(c("attachments", "content_type"), String(255), nullable=False)
    size_bytes: Mapped[int] = mapped_column(c("attachments", "size_bytes"), BigInteger, nullable=False)


class AuditEvent(Base):
    __tablename__ = t("audit_events")
    __table_args__ = (Index(n("audit_events_offer_idx"), c("audit_events", "offer_id"), c("audit_events", "created_at")),)

    id: Mapped[int] = mapped_column(c("audit_events", "id"), BigInteger, Identity(always=True), primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(c("audit_events", "actor_id"), ForeignKey(fk("users", "id")))
    offer_id: Mapped[int | None] = mapped_column(c("audit_events", "offer_id"), ForeignKey(fk("offers", "id"), ondelete="SET NULL"))
    event_type: Mapped[str] = mapped_column(c("audit_events", "event_type"), String(100), nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(c("audit_events", "details"), PortableJSON(), default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(c("audit_events", "created_at"), DateTime(timezone=True), server_default=func.now(), nullable=False)


class KnowledgeDocument(Base):
    __tablename__ = t("knowledge_documents")
    __table_args__ = (
        UniqueConstraint(c("knowledge_documents", "legacy_document_id"), name=n("knowledge_documents_legacy_document_id_key")),
        CheckConstraint(
            f"{c('knowledge_documents', 'document_type')} IN ("
            "'demande', 'offre', 'maintenance_evolutive', 'bon_livraison', "
            "'specification_interne', 'business_process_reference', "
            "'ordre_implementation', 'bon_commande', 'email', 'unknown')",
            name=n("supported_type"),
        ),
        CheckConstraint(
            f"{c('knowledge_documents', 'review_status')} IN ('candidate', 'confirmed', 'rejected')",
            name=n("knowledge_review_status_values"),
        ),
        Index(n("knowledge_documents_type_idx"), c("knowledge_documents", "document_type")),
    )

    id: Mapped[int] = mapped_column(c("knowledge_documents", "id"), BigInteger, Identity(always=True), primary_key=True)
    legacy_document_id: Mapped[str] = mapped_column(c("knowledge_documents", "legacy_document_id"), String(100), nullable=False)
    document_type: Mapped[str] = mapped_column(c("knowledge_documents", "document_type"), String(20), nullable=False)
    source_file_name: Mapped[str] = mapped_column(c("knowledge_documents", "source_file_name"), String(500), nullable=False)
    client: Mapped[str | None] = mapped_column(c("knowledge_documents", "client"), String(500))
    category: Mapped[str | None] = mapped_column(c("knowledge_documents", "category"), String(200))
    payload: Mapped[dict[str, Any]] = mapped_column(c("knowledge_documents", "payload"), PortableJSON(), nullable=False)
    review_status: Mapped[str] = mapped_column(
        c("knowledge_documents", "review_status"), String(20), default="confirmed", nullable=False
    )
    reviewed_payload: Mapped[dict[str, Any] | None] = mapped_column(
        c("knowledge_documents", "reviewed_payload"), PortableJSON()
    )
    feedback_note: Mapped[str | None] = mapped_column(c("knowledge_documents", "feedback_note"), Text)
    reviewed_by_id: Mapped[int | None] = mapped_column(
        c("knowledge_documents", "reviewed_by_id"),
        ForeignKey(fk("users", "id"), ondelete="SET NULL"),
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(
        c("knowledge_documents", "reviewed_at"), DateTime(timezone=True)
    )
    source_sha256: Mapped[str | None] = mapped_column(
        c("knowledge_documents", "source_sha256"), String(64)
    )
    extraction_version: Mapped[str | None] = mapped_column(
        c("knowledge_documents", "extraction_version"), String(50)
    )
    imported_at: Mapped[datetime] = mapped_column(c("knowledge_documents", "imported_at"), DateTime(timezone=True), server_default=func.now(), nullable=False)

    reviewer: Mapped[User | None] = relationship(foreign_keys=[reviewed_by_id])
