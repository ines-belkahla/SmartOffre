from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from offer_api.domain.enums import GenerationStatus, UserRole

IncidentApiStatus = Literal["open", "in_progress", "resolved"]


class IncidentCreate(BaseModel):
    description: str = Field(max_length=4_000)
    generation_run_id: int | None = None

    @field_validator("description")
    @classmethod
    def description_must_not_be_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Description must not be blank")
        return value


class IncidentUpdate(BaseModel):
    assigned_admin_id: int | None = None
    admin_notes: str | None = Field(default=None, max_length=4_000)
    status: IncidentApiStatus | None = None


class IncidentResponse(BaseModel):
    id: int
    offer_id: int | None
    generation_run_id: int | None
    reported_by_id: int
    reporter_name: str
    assigned_admin_id: int | None
    assigned_admin_name: str | None
    description: str
    status: IncidentApiStatus
    admin_notes: str | None
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None


class GenerationRunResponse(BaseModel):
    id: int
    demand_id: int
    offer_id: int | None
    status: GenerationStatus
    text_model: str | None
    vision_model: str | None
    embedding_model: str | None
    prompt_version: str | None
    duration_ms: int | None
    extraction_quality: dict[str, Any]
    result_summary: dict[str, Any]
    error_message: str | None
    started_at: datetime
    finished_at: datetime | None

    model_config = ConfigDict(from_attributes=True)


class StatisticsResponse(BaseModel):
    generated: int
    submitted: int
    approved: int
    rejected: int
    changes_requested: int
    average_quality: float | None
    average_modification_percent: float | None


class AdminUserResponse(BaseModel):
    id: int
    email: str
    full_name: str
    role: UserRole
    is_active: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TechnicalMetricsResponse(BaseModel):
    run_count: int
    instrumented_run_count: int
    requirement_coverage_rate: float | None
    schema_valid_output_rate: float | None
    compliance_pass_rate: float | None
    p95_end_to_end_latency_ms: float | None
    successful_completion_rate: float | None
    retry_rate: float | None
    average_input_tokens_per_document: float | None
    average_output_tokens_per_document: float | None
    output_tokens_per_second: float | None
    average_best_retrieval_similarity: float | None
    retrieval_coverage_rate: float | None
    average_selected_retrieval_similarity: float | None


class BenchmarkResponse(BaseModel):
    started_at: datetime
    finished_at: datetime
    duration_ms: int
    document_count: int
    completed_document_count: int
    error_count: int
    errors: list[str]
    text_model: str
    vision_model: str
    embedding_model: str
    prompt_version: str
    retrieval_precision_at_3: float | None
    retrieval_recall_at_3: float | None
    retrieval_f1_at_3: float | None
    requirement_coverage_rate: float | None
    schema_valid_output_rate: float | None
    compliance_pass_rate: float | None
    p95_end_to_end_latency_ms: float | None
    successful_completion_rate: float | None
    retry_rate: float | None
    average_input_tokens_per_document: float | None
    average_output_tokens_per_document: float | None
    output_tokens_per_second: float | None
    average_best_retrieval_similarity: float | None
    retrieval_coverage_rate: float | None
    average_selected_retrieval_similarity: float | None


class KnowledgeReviewRequest(BaseModel):
    status: Literal["confirmed", "rejected"]
    reviewed_payload: dict[str, Any] | None = None
    feedback_note: str | None = Field(default=None, max_length=4_000)

    @field_validator("feedback_note")
    @classmethod
    def _clean_feedback_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None
