"""Create the initial offer workflow schema.

Revision ID: 20260803_01
Revises:
Create Date: 2026-08-03
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "20260803_01"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

user_role = postgresql.ENUM(
    "engineer", "director", "admin", name="user_role", create_type=False
)
offer_status = postgresql.ENUM(
    "draft",
    "submitted",
    "changes_requested",
    "rejected",
    "approved",
    name="offer_status",
    create_type=False,
)
review_decision = postgresql.ENUM(
    "approve", "reject", "request_changes", name="review_decision", create_type=False
)
incident_status = postgresql.ENUM(
    "open", "investigating", "resolved", name="incident_status", create_type=False
)
revision_origin = postgresql.ENUM(
    "generated",
    "engineer_edit",
    "requested_change",
    name="revision_origin",
    create_type=False,
)
generation_status = postgresql.ENUM(
    "running", "succeeded", "failed", name="generation_status", create_type=False
)


def upgrade() -> None:
    bind = op.get_bind()
    for enum_type in (
        user_role,
        offer_status,
        review_decision,
        incident_status,
        revision_origin,
        generation_status,
    ):
        enum_type.create(bind, checkfirst=True)

    op.create_table(
        "users",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("full_name", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("role", user_role, nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
    )
    op.create_index("users_email_lower_uidx", "users", [sa.text("lower(email)")], unique=True)

    op.create_table(
        "demands",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("engineer_id", sa.BigInteger(), nullable=False),
        sa.Column("source_text", sa.Text(), nullable=False),
        sa.Column("source_file_name", sa.Text()),
        sa.Column("source_file_path", sa.Text()),
        sa.Column("extracted_data", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("length(btrim(source_text)) > 0", name="source_text_not_blank"),
        sa.ForeignKeyConstraint(["engineer_id"], ["users.id"], name="fk_demands_engineer_id_users"),
        sa.PrimaryKeyConstraint("id", name="pk_demands"),
    )

    op.create_table(
        "offers",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("demand_id", sa.BigInteger(), nullable=False),
        sa.Column("engineer_id", sa.BigInteger(), nullable=False),
        sa.Column("status", offer_status, server_default=sa.text("'draft'"), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("current_content", sa.Text(), nullable=False),
        sa.Column("current_structure", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("current_quality", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("confidence", sa.Text()),
        sa.Column("submitted_at", sa.DateTime(timezone=True)),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["demand_id"], ["demands.id"], name="fk_offers_demand_id_demands", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["engineer_id"], ["users.id"], name="fk_offers_engineer_id_users"),
        sa.PrimaryKeyConstraint("id", name="pk_offers"),
        sa.UniqueConstraint("demand_id", name="offers_demand_id_key"),
    )
    op.create_index("offers_status_idx", "offers", ["status"])
    op.create_index("offers_engineer_idx", "offers", ["engineer_id"])

    op.create_table(
        "offer_revisions",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("offer_id", sa.BigInteger(), nullable=False),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("author_id", sa.BigInteger()),
        sa.Column("origin", revision_origin, nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("structure", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("quality", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("modification_percent", sa.Numeric(5, 2)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "modification_percent IS NULL OR modification_percent BETWEEN 0 AND 100",
            name="modification_percent_range",
        ),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], name="fk_offer_revisions_author_id_users"),
        sa.ForeignKeyConstraint(["offer_id"], ["offers.id"], name="fk_offer_revisions_offer_id_offers", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_offer_revisions"),
        sa.UniqueConstraint(
            "offer_id",
            "revision_number",
            name="offer_revisions_offer_id_revision_number_key",
        ),
    )

    op.create_table(
        "reviews",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("offer_id", sa.BigInteger(), nullable=False),
        sa.Column("director_id", sa.BigInteger(), nullable=False),
        sa.Column("decision", review_decision, nullable=False),
        sa.Column("comment", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "decision = 'approve' OR (comment IS NOT NULL AND length(btrim(comment)) > 0)",
            name="comment_required_for_negative_decision",
        ),
        sa.ForeignKeyConstraint(["director_id"], ["users.id"], name="fk_reviews_director_id_users"),
        sa.ForeignKeyConstraint(["offer_id"], ["offers.id"], name="fk_reviews_offer_id_offers", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_reviews"),
    )
    op.create_index("reviews_offer_idx", "reviews", ["offer_id", "created_at"])

    op.create_table(
        "generation_runs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("demand_id", sa.BigInteger(), nullable=False),
        sa.Column("offer_id", sa.BigInteger()),
        sa.Column("status", generation_status, nullable=False),
        sa.Column("text_model", sa.Text()),
        sa.Column("vision_model", sa.Text()),
        sa.Column("embedding_model", sa.Text()),
        sa.Column("prompt_version", sa.Text()),
        sa.Column("duration_ms", sa.Integer()),
        sa.Column("extraction_quality", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("result_summary", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("error_message", sa.Text()),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("duration_ms IS NULL OR duration_ms >= 0", name="duration_nonnegative"),
        sa.ForeignKeyConstraint(["demand_id"], ["demands.id"], name="fk_generation_runs_demand_id_demands", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["offer_id"], ["offers.id"], name="fk_generation_runs_offer_id_offers", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_generation_runs"),
    )

    op.create_table(
        "incidents",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("offer_id", sa.BigInteger()),
        sa.Column("generation_run_id", sa.BigInteger()),
        sa.Column("reported_by_id", sa.BigInteger(), nullable=False),
        sa.Column("assigned_admin_id", sa.BigInteger()),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("status", incident_status, server_default=sa.text("'open'"), nullable=False),
        sa.Column("admin_notes", sa.Text()),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("length(btrim(description)) > 0", name="description_not_blank"),
        sa.ForeignKeyConstraint(["assigned_admin_id"], ["users.id"], name="fk_incidents_assigned_admin_id_users"),
        sa.ForeignKeyConstraint(["generation_run_id"], ["generation_runs.id"], name="fk_incidents_generation_run_id_generation_runs", ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["offer_id"], ["offers.id"], name="fk_incidents_offer_id_offers", ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["reported_by_id"], ["users.id"], name="fk_incidents_reported_by_id_users"),
        sa.PrimaryKeyConstraint("id", name="pk_incidents"),
    )
    op.create_index("incidents_status_idx", "incidents", ["status"])

    op.create_table(
        "attachments",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("demand_id", sa.BigInteger()),
        sa.Column("offer_id", sa.BigInteger()),
        sa.Column("original_name", sa.Text(), nullable=False),
        sa.Column("storage_path", sa.Text(), nullable=False),
        sa.Column("content_type", sa.Text(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("(demand_id IS NOT NULL) <> (offer_id IS NOT NULL)", name="one_parent"),
        sa.CheckConstraint("size_bytes >= 0", name="size_nonnegative"),
        sa.ForeignKeyConstraint(["demand_id"], ["demands.id"], name="fk_attachments_demand_id_demands", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["offer_id"], ["offers.id"], name="fk_attachments_offer_id_offers", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_attachments"),
    )

    op.create_table(
        "audit_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("actor_id", sa.BigInteger()),
        sa.Column("offer_id", sa.BigInteger()),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("details", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], name="fk_audit_events_actor_id_users"),
        sa.ForeignKeyConstraint(["offer_id"], ["offers.id"], name="fk_audit_events_offer_id_offers", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_audit_events"),
    )
    op.create_index("audit_events_offer_idx", "audit_events", ["offer_id", "created_at"])

    op.create_table(
        "knowledge_documents",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("legacy_document_id", sa.Text(), nullable=False),
        sa.Column("document_type", sa.Text(), nullable=False),
        sa.Column("source_file_name", sa.Text(), nullable=False),
        sa.Column("client", sa.Text()),
        sa.Column("category", sa.Text()),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("imported_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("document_type IN ('demande', 'offre')", name="supported_type"),
        sa.PrimaryKeyConstraint("id", name="pk_knowledge_documents"),
        sa.UniqueConstraint(
            "legacy_document_id", name="knowledge_documents_legacy_document_id_key"
        ),
    )
    op.create_index("knowledge_documents_type_idx", "knowledge_documents", ["document_type"])

    op.execute(
        """
        CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger AS $$
        BEGIN
            NEW.updated_at = now();
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    for table in ("users", "demands", "offers", "incidents"):
        op.execute(
            f"CREATE TRIGGER {table}_set_updated_at BEFORE UPDATE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION set_updated_at()"
        )


def downgrade() -> None:
    for table in ("incidents", "offers", "demands", "users"):
        op.execute(f"DROP TRIGGER IF EXISTS {table}_set_updated_at ON {table}")
    op.execute("DROP FUNCTION IF EXISTS set_updated_at()")

    for table in (
        "knowledge_documents",
        "audit_events",
        "attachments",
        "incidents",
        "generation_runs",
        "reviews",
        "offer_revisions",
        "offers",
        "demands",
        "users",
    ):
        op.drop_table(table)

    bind = op.get_bind()
    for enum_type in (
        generation_status,
        revision_origin,
        incident_status,
        review_decision,
        offer_status,
        user_role,
    ):
        enum_type.drop(bind, checkfirst=True)
