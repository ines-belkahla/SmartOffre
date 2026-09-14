from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from offer_api.domain.enums import (
    ConversionStatus,
    DocumentSource,
    OfferStatus,
    ReviewDecision,
    RevisionOrigin,
    ScanStatus,
)


class GenerateOfferRequest(BaseModel):
    demand_text: str = Field(min_length=20, max_length=100_000)
    format_offer: Literal["simple", "cahier_des_charges"] | None = None
    offer_type: Literal["auto", "commercial", "technical"] = "auto"


class ReviseOfferRequest(BaseModel):
    instruction: str = Field(min_length=3, max_length=2_000)


class ReviewRequest(BaseModel):
    decision: ReviewDecision
    comment: str | None = Field(default=None, max_length=4_000)


class RevisionResponse(BaseModel):
    id: int
    revision_number: int
    origin: RevisionOrigin
    content: str
    quality: dict[str, Any]
    modification_percent: float | None
    created_at: datetime


class ReviewResponse(BaseModel):
    id: int
    document_id: int | None
    decision: ReviewDecision
    comment: str | None
    director_name: str
    created_at: datetime


class ReviewAnnotationRequest(BaseModel):
    selected_text: str | None = Field(default=None, max_length=1_000)
    comment: str = Field(min_length=1, max_length=4_000)


class ReviewAnnotationResponse(BaseModel):
    id: int
    selected_text: str | None
    comment: str
    director_name: str
    created_at: datetime


class ConfirmDocumentRequest(BaseModel):
    values: dict[str, str] = Field(default_factory=dict)


class OfferDocumentResponse(BaseModel):
    id: int
    version_number: int
    parent_id: int | None
    source: DocumentSource
    offer_type: Literal["commercial", "technical"]
    original_name: str
    docx_sha256: str
    docx_size_bytes: int
    pdf_sha256: str | None
    pdf_size_bytes: int | None
    scan_status: ScanStatus
    conversion_status: ConversionStatus
    processing_error: str | None
    candidate_structure: dict[str, Any]
    confirmed_structure: dict[str, Any]
    confirmed_at: datetime | None
    submitted_at: datetime | None
    approved_at: datetime | None
    reviewed_docx_available: bool
    annotations: list[ReviewAnnotationResponse]
    created_at: datetime


class OfferSummary(BaseModel):
    id: int
    title: str
    status: OfferStatus
    offer_type: Literal["commercial", "technical"]
    confidence: str | None
    engineer_name: str
    engineer_id: int
    client: str | None
    last_director_id: int | None
    archived_at: datetime | None
    updated_at: datetime


class OfferDetail(OfferSummary):
    demand_text: str
    source_file_name: str | None
    current_content: str
    current_structure: dict[str, Any]
    current_quality: dict[str, Any]
    revisions: list[RevisionResponse]
    reviews: list[ReviewResponse]
    documents: list[OfferDocumentResponse]


class GenerationResponse(BaseModel):
    status: Literal["draft_generated", "clarification_needed"]
    message: str | None = None
    offer: OfferDetail | None = None


class KnowledgeDocumentResponse(BaseModel):
    id: int
    legacy_document_id: str
    document_type: str
    source_file_name: str
    client: str | None
    category: str | None
    review_status: str = "confirmed"
    reviewed_at: datetime | None = None
    imported_at: datetime

    model_config = ConfigDict(from_attributes=True)
