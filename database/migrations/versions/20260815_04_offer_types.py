"""Bind offer type to offers and immutable documents.

Revision ID: 20260815_04
Revises: 20260812_03
Create Date: 2026-08-15
"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "20260815_04"
down_revision: str | None = "20260812_03"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("offers", sa.Column("offer_type", sa.String(length=20)))
    op.execute(
        "UPDATE offers SET offer_type = CASE "
        "WHEN current_structure ->> 'resolved_offer_type' = 'technical' "
        "THEN 'technical' ELSE 'commercial' END"
    )
    op.alter_column("offers", "offer_type", nullable=False)
    op.create_check_constraint(
        "offers_offer_type_values",
        "offers",
        "offer_type IN ('commercial', 'technical')",
    )

    op.add_column("offer_documents", sa.Column("offer_type", sa.String(length=20)))
    op.execute(
        "UPDATE offer_documents AS document SET offer_type = offer.offer_type "
        "FROM offers AS offer WHERE offer.id = document.offer_id"
    )
    op.alter_column("offer_documents", "offer_type", nullable=False)
    op.create_check_constraint(
        "offer_documents_offer_type_values",
        "offer_documents",
        "offer_type IN ('commercial', 'technical')",
    )


def downgrade() -> None:
    op.drop_constraint(
        "offer_documents_offer_type_values", "offer_documents", type_="check"
    )
    op.drop_column("offer_documents", "offer_type")
    op.drop_constraint("offers_offer_type_values", "offers", type_="check")
    op.drop_column("offers", "offer_type")
