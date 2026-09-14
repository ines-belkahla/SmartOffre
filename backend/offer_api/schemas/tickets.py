from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from offer_api.domain.enums import AssignmentMode, TicketStatus


class TicketResponse(BaseModel):
    id: int
    offer_id: int
    parent_id: int | None
    work_type: str | None
    required_profile: str | None
    required_skills: list[str]
    title: str
    description: str
    estimated_person_days: float
    planned_start_at: datetime | None
    due_at: datetime | None
    priority: int
    status: TicketStatus
    assignment_mode: AssignmentMode
    assignee_id: int | None
    assignee_name: str | None
    progress_percent: int
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class CandidateResponse(BaseModel):
    user_id: int
    full_name: str
    workload: float
    capacity: float
    remaining_capacity: float
    skill_score: int


class TicketAssignmentRequest(BaseModel):
    mode: AssignmentMode
    assignee_id: int | None = None


class TicketOverrideRequest(TicketAssignmentRequest):
    reason: str = Field(min_length=1, max_length=2_000)

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Override reason must not be blank")
        return value


class TicketStatusRequest(BaseModel):
    status: TicketStatus
    reason: str | None = Field(default=None, max_length=2_000)
