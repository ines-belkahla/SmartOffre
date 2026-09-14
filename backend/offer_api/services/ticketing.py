from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from ai.scheduling import calculate_delivery_days
from ai.skill_reference import skill_codes_for_text
from offer_api.db.models import (
    AuditEvent,
    Offer,
    Ticket,
    TicketAssignment,
    TicketStatusHistory,
    User,
    UserAvailability,
    UserProfile,
    UserSkill,
)
from offer_api.domain.enums import AssignmentMode, TicketStatus


def _text(value: Any, fallback: str) -> str:
    cleaned = " ".join(str(value or "").split())
    return cleaned or fallback


def group_effort_rows(structure: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize each executable prestation without merging deliverables."""
    prestations: list[dict[str, Any]] = []
    for row_index, row in enumerate(structure.get("effort_rows") or [], start=1):
        if not isinstance(row, dict):
            continue
        work_type = _text(row.get("nature"), "Implementation")
        profile = _text(row.get("profile_code"), "DEV").upper()
        try:
            effort = Decimal(str(row.get("jours_homme")))
        except (InvalidOperation, TypeError, ValueError):
            continue
        if effort <= 0:
            continue
        designation = _text(row.get("designation"), work_type)
        task_ids: list[str] = []
        for task_id in row.get("task_ids") or []:
            task_id = _text(task_id, "")
            if task_id and task_id not in task_ids:
                task_ids.append(task_id)
        required_skills: list[str] = []
        for skill in row.get("required_skills") or []:
            skill = _text(skill, "").upper()
            if skill and skill not in required_skills:
                required_skills.append(skill)
        evidence_text = " ".join(
            str(row.get(key) or "")
            for key in (
                "nature",
                "designation",
                "profile_explanation",
                "estimation_explanation",
                "reference_designation",
            )
        )
        for skill_code in skill_codes_for_text(evidence_text):
            if skill_code not in required_skills:
                required_skills.append(skill_code)
        prestations.append(
            {
                "row_index": row_index,
                "work_type": work_type,
                "required_profile": profile,
                "estimated_person_days": effort,
                "designation": designation,
                "task_ids": task_ids,
                "required_skills": required_skills,
            }
        )
    return prestations


def generate_ticket_hierarchy(database: Session, offer: Offer, actor_id: int) -> Ticket:
    existing = database.scalar(
        select(Ticket).where(Ticket.offer_id == offer.id, Ticket.generation_key == "parent")
    )
    if existing is not None:
        return existing

    prestations = group_effort_rows(offer.current_structure or {})
    if not prestations:
        raise ValueError("The approved offer has no valid effort rows for ticket generation")

    now = datetime.now(timezone.utc)
    total_effort = sum((item["estimated_person_days"] for item in prestations), Decimal("0"))
    parent = Ticket(
        offer_id=offer.id,
        generation_key="parent",
        title=offer.title,
        description="Ticket parent genere depuis l'offre approuvee.",
        estimated_person_days=total_effort,
        planned_start_at=now,
        due_at=now + timedelta(days=calculate_delivery_days(float(total_effort))),
        status=TicketStatus.READY,
        assignment_mode=AssignmentMode.MANUAL,
    )
    database.add(parent)
    database.flush()
    database.add(
        TicketStatusHistory(
            ticket_id=parent.id,
            to_status=TicketStatus.READY,
            changed_by_id=actor_id,
            reason="Offer approved",
        )
    )

    for item in prestations:
        fingerprint = sha256(
            f"{item['row_index']}|{item['designation'].casefold()}|{item['required_profile']}".encode("utf-8")
        ).hexdigest()[:16]
        effort = item["estimated_person_days"]
        child = Ticket(
            offer_id=offer.id,
            parent_id=parent.id,
            generation_key=f"child:{fingerprint}",
            work_type=item["work_type"],
            required_profile=item["required_profile"],
            required_skills=item["required_skills"],
            title=item["designation"],
            description=f"Prestation {item['row_index']} - profil {item['required_profile']}",
            estimated_person_days=effort,
            planned_start_at=now,
            due_at=now + timedelta(days=calculate_delivery_days(float(effort))),
            status=TicketStatus.READY,
            assignment_mode=AssignmentMode.SKILLS_AVAILABILITY,
        )
        database.add(child)
        database.flush()
        database.add(
            TicketStatusHistory(
                ticket_id=child.id,
                to_status=TicketStatus.READY,
                changed_by_id=actor_id,
                reason="Offer approved",
            )
        )

    database.add(
        AuditEvent(
            actor_id=actor_id,
            offer_id=offer.id,
            event_type="tickets.generated",
            details={"parent_ticket_id": parent.id, "subticket_count": len(prestations)},
        )
    )
    return parent


_WORKLOAD_STATUSES = (
    TicketStatus.ASSIGNED,
    TicketStatus.IN_PROGRESS,
    TicketStatus.BLOCKED,
    TicketStatus.IN_REVIEW,
)


def assignment_candidates(
    database: Session,
    ticket: Ticket,
    *,
    require_skills: bool = True,
) -> list[dict[str, Any]]:
    if ticket.parent_id is None or not ticket.required_profile:
        return []
    start = ticket.planned_start_at or datetime.now(timezone.utc)
    end = ticket.due_at or start + timedelta(days=7)
    profiles = database.scalars(
        select(UserProfile)
        .join(User)
        .where(User.is_active == True, UserProfile.profile_code == ticket.required_profile)  # noqa: E712
        .options(selectinload(UserProfile.user).selectinload(User.skills).selectinload(UserSkill.skill))
    ).all()
    result: list[dict[str, Any]] = []
    required_skills = {code.upper() for code in ticket.required_skills or []}
    for profile in profiles:
        skill_levels = {item.skill.code.upper(): item.proficiency for item in profile.user.skills}
        if require_skills and not required_skills.issubset(skill_levels):
            continue
        explicit_capacity = database.scalar(
            select(func.sum(UserAvailability.capacity_days)).where(
                UserAvailability.user_id == profile.user_id,
                UserAvailability.starts_at < end,
                UserAvailability.ends_at > start,
            )
        )
        period_weeks = max(Decimal(str((end - start).total_seconds() / 604800)), Decimal("1"))
        capacity = Decimal(str(explicit_capacity)) if explicit_capacity is not None else profile.weekly_capacity_days * period_weeks
        workload = database.scalar(
            select(func.coalesce(func.sum(Ticket.estimated_person_days), 0)).where(
                Ticket.assignee_id == profile.user_id,
                Ticket.status.in_(_WORKLOAD_STATUSES),
                Ticket.id != ticket.id,
                or_(Ticket.planned_start_at.is_(None), Ticket.planned_start_at < end),
                or_(Ticket.due_at.is_(None), Ticket.due_at > start),
            )
        )
        workload = Decimal(str(workload or 0))
        remaining = capacity - workload
        if remaining < ticket.estimated_person_days:
            continue
        result.append(
            {
                "user": profile.user,
                "workload": workload,
                "capacity": capacity,
                "remaining_capacity": remaining,
                "skill_score": sum(skill_levels.get(code, 0) for code in required_skills),
            }
        )
    return sorted(
        result,
        key=lambda item: (item["workload"], -item["skill_score"], item["user"].id),
    )


def assign_ticket(
    database: Session,
    ticket: Ticket,
    actor_id: int,
    mode: AssignmentMode,
    assignee_id: int | None = None,
    *,
    override: bool = False,
    reason: str | None = None,
) -> User | None:
    if ticket.parent_id is None:
        raise ValueError("Parent tickets cannot be assigned")
    if override and not (reason and reason.strip()):
        raise ValueError("An override reason is required")

    candidates = assignment_candidates(
        database,
        ticket,
        require_skills=mode == AssignmentMode.SKILLS_AVAILABILITY,
    )
    if assignee_id is not None:
        assignee = database.get(User, assignee_id)
        if assignee is None or not assignee.is_active:
            raise ValueError("Assignee is not active")
        if not override and assignee_id not in {item["user"].id for item in candidates}:
            raise ValueError("Assignee does not match profile or available capacity")
    elif mode == AssignmentMode.MANUAL:
        return None
    elif not candidates:
        return None
    else:
        assignee = candidates[0]["user"]

    now = datetime.now(timezone.utc)
    database.query(TicketAssignment).filter(
        TicketAssignment.ticket_id == ticket.id,
        TicketAssignment.ended_at.is_(None),
    ).update({TicketAssignment.ended_at: now}, synchronize_session=False)
    previous_status = ticket.status
    ticket.assignee_id = assignee.id
    ticket.assignment_mode = mode
    if ticket.status == TicketStatus.READY:
        ticket.status = TicketStatus.ASSIGNED
        database.add(
            TicketStatusHistory(
                ticket_id=ticket.id,
                from_status=previous_status,
                to_status=TicketStatus.ASSIGNED,
                changed_by_id=actor_id,
                reason="Ticket assigned",
            )
        )
    database.add(
        TicketAssignment(
            ticket_id=ticket.id,
            assignee_id=assignee.id,
            assigned_by_id=actor_id,
            mode=mode,
            is_override=override,
            reason=reason.strip() if reason else None,
        )
    )
    database.add(
        AuditEvent(
            actor_id=actor_id,
            offer_id=ticket.offer_id,
            event_type="ticket.assignment_overridden" if override else "ticket.assigned",
            details={"ticket_id": ticket.id, "assignee_id": assignee.id, "mode": mode.value, "reason": reason},
        )
    )
    return assignee
