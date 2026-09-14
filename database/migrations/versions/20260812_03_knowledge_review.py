"""Add durable review feedback to historical knowledge.

Revision ID: 20260812_03
Revises: 20260810_02
Create Date: 2026-08-12
"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "20260812_03"
down_revision: str | None = "20260810_02"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("supported_type", "knowledge_documents", type_="check")
    op.create_check_constraint(
        "supported_type",
        "knowledge_documents",
        "document_type IN ('demande', 'offre', 'maintenance_evolutive', 'bon_livraison', "
        "'specification_interne', 'business_process_reference', 'ordre_implementation', "
        "'bon_commande', 'email', 'unknown')",
    )
    op.add_column(
        "knowledge_documents",
        sa.Column("review_status", sa.String(length=20), server_default="confirmed", nullable=False),
    )
    op.add_column("knowledge_documents", sa.Column("reviewed_payload", postgresql.JSONB()))
    op.add_column("knowledge_documents", sa.Column("feedback_note", sa.Text()))
    op.add_column("knowledge_documents", sa.Column("reviewed_by_id", sa.BigInteger()))
    op.add_column("knowledge_documents", sa.Column("reviewed_at", sa.DateTime(timezone=True)))
    op.add_column("knowledge_documents", sa.Column("source_sha256", sa.String(length=64)))
    op.add_column("knowledge_documents", sa.Column("extraction_version", sa.String(length=50)))
    op.create_check_constraint(
        "knowledge_review_status_values",
        "knowledge_documents",
        "review_status IN ('candidate', 'confirmed', 'rejected')",
    )
    op.create_foreign_key(
        "fk_knowledge_documents_reviewed_by_id_users",
        "knowledge_documents",
        "users",
        ["reviewed_by_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_knowledge_documents_reviewed_by_id_users",
        "knowledge_documents",
        type_="foreignkey",
    )
    op.drop_constraint("knowledge_review_status_values", "knowledge_documents", type_="check")
    for column in (
        "extraction_version", "source_sha256", "reviewed_at", "reviewed_by_id",
        "feedback_note", "reviewed_payload", "review_status",
    ):
        op.drop_column("knowledge_documents", column)
    op.drop_constraint("supported_type", "knowledge_documents", type_="check")
    op.create_check_constraint(
        "supported_type", "knowledge_documents", "document_type IN ('demande', 'offre')"
    )
