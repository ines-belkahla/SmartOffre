"""Add ticket hierarchy, staffing profiles and assignment history.

Revision ID: 20260901_05
Revises: 20260815_04
Create Date: 2026-09-01
"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

from offer_api.db.types import PortableBoolean, PortableJSON


revision: str = "20260901_05"
down_revision: str | None = "20260815_04"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "user_profiles",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("profile_code", sa.String(50), nullable=False),
        sa.Column("weekly_capacity_days", sa.Numeric(5, 2), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("user_id", "profile_code", name="usr_prof_user_code_uq"),
        sa.CheckConstraint("weekly_capacity_days > 0", name="usr_prof_capacity_ck"),
    )
    op.create_table(
        "skills",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("code", sa.String(80), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("code", name="skills_code_uq"),
    )
    op.create_table(
        "user_skills",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("skill_id", sa.BigInteger(), sa.ForeignKey("skills.id", ondelete="CASCADE"), nullable=False),
        sa.Column("proficiency", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("user_id", "skill_id", name="usr_skills_user_skill_uq"),
        sa.CheckConstraint("proficiency BETWEEN 1 AND 5", name="usr_skills_level_ck"),
    )
    op.create_table(
        "user_availability",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("capacity_days", sa.Numeric(7, 2), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("ends_at > starts_at", name="usr_avail_range_ck"),
        sa.CheckConstraint("capacity_days >= 0", name="usr_avail_capacity_ck"),
    )
    op.create_index("usr_avail_user_range_ix", "user_availability", ["user_id", "starts_at", "ends_at"])
    op.create_table(
        "tickets",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("offer_id", sa.BigInteger(), sa.ForeignKey("offers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("parent_id", sa.BigInteger(), sa.ForeignKey("tickets.id", ondelete="CASCADE")),
        sa.Column("generation_key", sa.String(200), nullable=False),
        sa.Column("work_type", sa.String(100)),
        sa.Column("required_profile", sa.String(50)),
        sa.Column("required_skills", PortableJSON(), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("estimated_person_days", sa.Numeric(8, 2), nullable=False),
        sa.Column("planned_start_at", sa.DateTime(timezone=True)),
        sa.Column("due_at", sa.DateTime(timezone=True)),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("assignment_mode", sa.String(24), nullable=False),
        sa.Column("assignee_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("progress_percent", sa.Integer(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("offer_id", "generation_key", name="tickets_offer_gen_key_uq"),
        sa.CheckConstraint("estimated_person_days >= 0", name="tickets_effort_ck"),
        sa.CheckConstraint("progress_percent BETWEEN 0 AND 100", name="tickets_progress_ck"),
        sa.CheckConstraint("priority BETWEEN 1 AND 5", name="tickets_priority_ck"),
    )
    op.create_index("tickets_status_due_idx", "tickets", ["status", "due_at"])
    op.create_index("tickets_assignee_idx", "tickets", ["assignee_id"])
    op.create_table(
        "ticket_assignments",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("ticket_id", sa.BigInteger(), sa.ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("assignee_id", sa.BigInteger(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("assigned_by_id", sa.BigInteger(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("mode", sa.String(24), nullable=False),
        sa.Column("is_override", PortableBoolean(), nullable=False),
        sa.Column("reason", sa.Text()),
        sa.Column("assigned_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ticket_assign_ticket_ix", "ticket_assignments", ["ticket_id", "assigned_at"])
    op.create_table(
        "ticket_status_history",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("ticket_id", sa.BigInteger(), sa.ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("from_status", sa.String(20)),
        sa.Column("to_status", sa.String(20), nullable=False),
        sa.Column("changed_by_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("reason", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ticket_status_hist_ix", "ticket_status_history", ["ticket_id", "created_at"])


def downgrade() -> None:
    op.drop_table("ticket_status_history")
    op.drop_table("ticket_assignments")
    op.drop_table("tickets")
    op.drop_table("user_availability")
    op.drop_table("user_skills")
    op.drop_table("skills")
    op.drop_table("user_profiles")
