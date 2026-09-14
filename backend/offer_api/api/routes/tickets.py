from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from offer_api.api.dependencies import CurrentUser, DatabaseSession, require_roles
from offer_api.db.models import AuditEvent, Ticket, TicketStatusHistory, User
from offer_api.domain.enums import AssignmentMode, TicketStatus, UserRole
from offer_api.domain.workflow import can_transition_ticket
from offer_api.schemas.tickets import (
    CandidateResponse,
    TicketAssignmentRequest,
    TicketOverrideRequest,
    TicketResponse,
    TicketStatusRequest,
)
from offer_api.services.ticketing import assign_ticket, assignment_candidates


router = APIRouter(prefix="/tickets")


def load_ticket(database: DatabaseSession, ticket_id: int, lock: bool = False) -> Ticket:
    query = (
        select(Ticket)
        .where(Ticket.id == ticket_id)
        .options(selectinload(Ticket.assignee), selectinload(Ticket.children))
    )
    if lock:
        query = query.with_for_update()
    ticket = database.scalar(query)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket introuvable")
    return ticket


def serialize_ticket(ticket: Ticket) -> TicketResponse:
    return TicketResponse(
        id=ticket.id,
        offer_id=ticket.offer_id,
        parent_id=ticket.parent_id,
        work_type=ticket.work_type,
        required_profile=ticket.required_profile,
        required_skills=ticket.required_skills or [],
        title=ticket.title,
        description=ticket.description,
        estimated_person_days=float(ticket.estimated_person_days),
        planned_start_at=ticket.planned_start_at,
        due_at=ticket.due_at,
        priority=ticket.priority,
        status=ticket.status,
        assignment_mode=ticket.assignment_mode,
        assignee_id=ticket.assignee_id,
        assignee_name=ticket.assignee.full_name if ticket.assignee else None,
        progress_percent=ticket.progress_percent,
        completed_at=ticket.completed_at,
        created_at=ticket.created_at,
        updated_at=ticket.updated_at,
    )


@router.get("", response_model=list[TicketResponse])
def list_tickets(
    database: DatabaseSession,
    user: CurrentUser,
    status: TicketStatus | None = None,
    profile: str | None = None,
    assignee_id: int | None = None,
    offer_id: int | None = None,
    overdue: bool | None = Query(default=None),
) -> list[TicketResponse]:
    query = select(Ticket).options(selectinload(Ticket.assignee)).order_by(Ticket.created_at.desc())
    if status is not None:
        query = query.where(Ticket.status == status)
    if profile:
        query = query.where(Ticket.required_profile == profile.strip().upper())
    if assignee_id is not None:
        query = query.where(Ticket.assignee_id == assignee_id)
    if offer_id is not None:
        query = query.where(Ticket.offer_id == offer_id)
    if overdue is True:
        query = query.where(Ticket.due_at < datetime.now(timezone.utc), Ticket.status.notin_((TicketStatus.COMPLETED, TicketStatus.CLOSED, TicketStatus.CANCELLED)))
    return [serialize_ticket(ticket) for ticket in database.scalars(query).all()]


@router.get("/{ticket_id}", response_model=TicketResponse)
def get_ticket(ticket_id: int, database: DatabaseSession, user: CurrentUser) -> TicketResponse:
    return serialize_ticket(load_ticket(database, ticket_id))


@router.get("/{ticket_id}/candidates", response_model=list[CandidateResponse])
def get_candidates(
    ticket_id: int,
    database: DatabaseSession,
    mode: AssignmentMode = AssignmentMode.SKILLS_AVAILABILITY,
    user: User = Depends(require_roles(UserRole.DIRECTOR, UserRole.ADMIN)),
) -> list[CandidateResponse]:
    ticket = load_ticket(database, ticket_id)
    return [
        CandidateResponse(
            user_id=item["user"].id,
            full_name=item["user"].full_name,
            workload=float(item["workload"]),
            capacity=float(item["capacity"]),
            remaining_capacity=float(item["remaining_capacity"]),
            skill_score=item["skill_score"],
        )
        for item in assignment_candidates(
            database,
            ticket,
            require_skills=mode == AssignmentMode.SKILLS_AVAILABILITY,
        )
    ]


@router.post("/{ticket_id}/assignment", response_model=TicketResponse)
def update_assignment(
    ticket_id: int,
    payload: TicketAssignmentRequest,
    database: DatabaseSession,
    actor: User = Depends(require_roles(UserRole.DIRECTOR, UserRole.ADMIN)),
) -> TicketResponse:
    ticket = load_ticket(database, ticket_id, True)
    try:
        assignee = assign_ticket(database, ticket, actor.id, payload.mode, payload.assignee_id)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    if assignee is None:
        raise HTTPException(status_code=409, detail="Aucun collaborateur eligible n'est disponible")
    database.commit()
    return serialize_ticket(load_ticket(database, ticket_id))


@router.post("/{ticket_id}/assignment/override", response_model=TicketResponse)
def override_assignment(
    ticket_id: int,
    payload: TicketOverrideRequest,
    database: DatabaseSession,
    admin: User = Depends(require_roles(UserRole.ADMIN)),
) -> TicketResponse:
    ticket = load_ticket(database, ticket_id, True)
    if payload.assignee_id is None:
        raise HTTPException(status_code=422, detail="Un responsable est obligatoire")
    try:
        assign_ticket(database, ticket, admin.id, payload.mode, payload.assignee_id, override=True, reason=payload.reason)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    database.commit()
    return serialize_ticket(load_ticket(database, ticket_id))


def _refresh_parent(database: DatabaseSession, ticket: Ticket, actor_id: int) -> None:
    if ticket.parent_id is None:
        return
    parent = database.scalar(select(Ticket).where(Ticket.id == ticket.parent_id).options(selectinload(Ticket.children)))
    if parent is None or not parent.children:
        return
    children = parent.children
    total = sum(float(child.estimated_person_days) for child in children)
    completed = sum(
        float(child.estimated_person_days)
        for child in children
        if child.status in {TicketStatus.COMPLETED, TicketStatus.CLOSED, TicketStatus.CANCELLED}
    )
    parent.progress_percent = round(100 * completed / total) if total else 0
    if all(child.status in {TicketStatus.COMPLETED, TicketStatus.CLOSED, TicketStatus.CANCELLED} for child in children):
        target = TicketStatus.COMPLETED
    elif any(child.status == TicketStatus.BLOCKED for child in children):
        target = TicketStatus.BLOCKED
    elif any(child.status in {TicketStatus.IN_PROGRESS, TicketStatus.IN_REVIEW, TicketStatus.COMPLETED, TicketStatus.CLOSED} for child in children):
        target = TicketStatus.IN_PROGRESS
    elif any(child.status == TicketStatus.ASSIGNED for child in children):
        target = TicketStatus.ASSIGNED
    else:
        target = TicketStatus.READY
    if target != parent.status:
        previous = parent.status
        parent.status = target
        parent.completed_at = datetime.now(timezone.utc) if target == TicketStatus.COMPLETED else None
        database.add(TicketStatusHistory(ticket_id=parent.id, from_status=previous, to_status=target, changed_by_id=actor_id, reason="Subticket status aggregation"))


@router.post("/{ticket_id}/status", response_model=TicketResponse)
def update_status(
    ticket_id: int,
    payload: TicketStatusRequest,
    database: DatabaseSession,
    user: CurrentUser,
) -> TicketResponse:
    ticket = load_ticket(database, ticket_id, True)
    if ticket.parent_id is None:
        raise HTTPException(status_code=409, detail="Le statut parent est calcule depuis ses sous-tickets")
    if user.role != UserRole.ADMIN and ticket.assignee_id != user.id:
        raise HTTPException(status_code=403, detail="Seul le responsable ou un administrateur peut modifier ce ticket")
    if not can_transition_ticket(ticket.status, payload.status):
        raise HTTPException(status_code=409, detail="Transition de statut invalide")
    previous = ticket.status
    ticket.status = payload.status
    ticket.completed_at = datetime.now(timezone.utc) if payload.status == TicketStatus.COMPLETED else None
    ticket.progress_percent = 100 if payload.status in {TicketStatus.COMPLETED, TicketStatus.CLOSED} else ticket.progress_percent
    database.add(TicketStatusHistory(ticket_id=ticket.id, from_status=previous, to_status=payload.status, changed_by_id=user.id, reason=payload.reason))
    database.add(AuditEvent(actor_id=user.id, offer_id=ticket.offer_id, event_type="ticket.status_changed", details={"ticket_id": ticket.id, "from": previous.value, "to": payload.status.value, "reason": payload.reason}))
    database.flush()
    _refresh_parent(database, ticket, user.id)
    database.commit()
    return serialize_ticket(load_ticket(database, ticket_id))
