"""Add immutable offer documents and review annotations.

Revision ID: 20260810_02
Revises: 20260803_01
Create Date: 2026-08-10
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "20260810_02"
down_revision: str | None = "20260803_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

document_source = postgresql.ENUM("generated", "engineer_upload", name="document_source", create_type=False)
scan_status = postgresql.ENUM("not_required", "pending", "clean", "infected", "failed", name="scan_status", create_type=False)
conversion_status = postgresql.ENUM("pending", "ready", "failed", name="conversion_status", create_type=False)


def upgrade() -> None:
    bind = op.get_bind()
    for enum_type in (document_source, scan_status, conversion_status):
        enum_type.create(bind, checkfirst=True)

    op.create_table(
        "offer_documents",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("offer_id", sa.BigInteger(), nullable=False),
        sa.Column("parent_id", sa.BigInteger()),
        sa.Column("created_by_id", sa.BigInteger(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("source", document_source, nullable=False),
        sa.Column("original_name", sa.String(length=500), nullable=False),
        sa.Column("docx_storage_key", sa.String(length=1000), nullable=False),
        sa.Column("docx_sha256", sa.String(length=64), nullable=False),
        sa.Column("docx_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("pdf_storage_key", sa.String(length=1000)),
        sa.Column("pdf_sha256", sa.String(length=64)),
        sa.Column("pdf_size_bytes", sa.BigInteger()),
        sa.Column("scan_status", scan_status, nullable=False),
        sa.Column("conversion_status", conversion_status, nullable=False),
        sa.Column("processing_error", sa.Text()),
        sa.Column("extracted_text", sa.Text(), nullable=False),
        sa.Column("candidate_structure", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("confirmed_structure", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True)),
        sa.Column("submitted_at", sa.DateTime(timezone=True)),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        sa.Column("reviewed_docx_storage_key", sa.String(length=1000)),
        sa.Column("reviewed_docx_sha256", sa.String(length=64)),
        sa.Column("reviewed_docx_size_bytes", sa.BigInteger()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("docx_size_bytes >= 0", name="offer_documents_docx_size_nonnegative"),
        sa.CheckConstraint("pdf_size_bytes IS NULL OR pdf_size_bytes >= 0", name="offer_documents_pdf_size_nonnegative"),
        sa.CheckConstraint("source IN ('generated', 'engineer_upload')", name="offer_documents_source_values"),
        sa.CheckConstraint("scan_status IN ('not_required', 'pending', 'clean', 'infected', 'failed')", name="offer_documents_scan_status_values"),
        sa.CheckConstraint("conversion_status IN ('pending', 'ready', 'failed')", name="offer_documents_conversion_status_values"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], name="fk_offer_documents_created_by_id_users"),
        sa.ForeignKeyConstraint(["offer_id"], ["offers.id"], name="fk_offer_documents_offer_id_offers", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["parent_id"], ["offer_documents.id"], name="fk_offer_documents_parent_id_offer_documents", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_offer_documents"),
        sa.UniqueConstraint("docx_storage_key", name="offer_documents_docx_storage_key_key"),
        sa.UniqueConstraint("pdf_storage_key", name="offer_documents_pdf_storage_key_key"),
        sa.UniqueConstraint("offer_id", "version_number", name="offer_documents_offer_id_version_number_key"),
    )
    op.create_index("offer_documents_offer_idx", "offer_documents", ["offer_id", "version_number"])

    op.add_column("reviews", sa.Column("document_id", sa.BigInteger()))
    op.create_foreign_key(
        "fk_reviews_document_id_offer_documents",
        "reviews",
        "offer_documents",
        ["document_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.create_table(
        "review_annotations",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("document_id", sa.BigInteger(), nullable=False),
        sa.Column("director_id", sa.BigInteger(), nullable=False),
        sa.Column("selected_text", sa.Text()),
        sa.Column("comment", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["director_id"], ["users.id"], name="fk_review_annotations_director_id_users"),
        sa.ForeignKeyConstraint(["document_id"], ["offer_documents.id"], name="fk_review_annotations_document_id_offer_documents", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_review_annotations"),
    )
    op.create_index("review_annotations_document_idx", "review_annotations", ["document_id", "created_at"])


def downgrade() -> None:
    op.drop_index("review_annotations_document_idx", table_name="review_annotations")
    op.drop_table("review_annotations")
    op.drop_constraint("fk_reviews_document_id_offer_documents", "reviews", type_="foreignkey")
    op.drop_column("reviews", "document_id")
    op.drop_index("offer_documents_offer_idx", table_name="offer_documents")
    op.drop_table("offer_documents")
    bind = op.get_bind()
    for enum_type in (conversion_status, scan_status, document_source):
        enum_type.drop(bind, checkfirst=True)
