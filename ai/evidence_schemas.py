"""Strict schemas for incomplete, reviewable historical evidence."""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

DocumentRole = Literal[
    "demande",
    "offre",
    "maintenance_evolutive",
    "bon_livraison",
    "specification_interne",
    "business_process_reference",
    "ordre_implementation",
    "bon_commande",
    "email",
    "unknown",
]
ReviewStatus = Literal["candidate", "confirmed", "rejected"]
Confidence = Literal["low", "medium", "high"]


class SourceBlock(BaseModel):
    block_id: str
    kind: Literal[
        "native_page", "ocr_page", "paragraph", "table_row", "header", "footer"
    ]
    text: str
    page: int | None = None

    model_config = ConfigDict(extra="forbid")

    @field_validator("block_id", "text")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value


class SourceDocument(BaseModel):
    source_file_name: str
    source_path: str
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    media_type: str
    blocks: list[SourceBlock]

    model_config = ConfigDict(extra="forbid")


class RoleClassification(BaseModel):
    role: DocumentRole
    confidence: float = Field(ge=0, le=1)
    signals: list[str] = Field(default_factory=list, max_length=10)

    model_config = ConfigDict(extra="forbid")


class EvidenceBase(BaseModel):
    source_refs: list[str] = Field(default_factory=list)
    confidence: Confidence = "medium"

    model_config = ConfigDict(extra="forbid")


class TypedIdentifier(EvidenceBase):
    identifier_type: Literal[
        "ticket_client",
        "ticket_internal",
        "offre",
        "specification",
        "bon_commande",
        "bon_livraison",
        "contrat",
        "avenant",
        "autre",
    ]
    value: str


class RequirementEvidence(EvidenceBase):
    text: str
    system: str | None = None
    module: str | None = None
    technical_objects: list[str] = Field(default_factory=list)
    current_value: str | None = None
    requested_value: str | None = None


class ActionEvidence(EvidenceBase):
    designation: str
    expected_result: str | None = None


class ResourceEvidence(EvidenceBase):
    label: str
    quantity: float | None = Field(default=None, ge=0)
    planned_jh: float | None = Field(default=None, ge=0)
    effective_jh: float | None = Field(default=None, ge=0)


class EffortEvidence(EvidenceBase):
    effort_type: Literal[
        "technical_planned",
        "prestation",
        "commercial_proposed",
        "commercial_accepted",
        "effective_snapshot",
        "actual_final",
    ]
    jours_homme: float = Field(ge=0)
    breakdown_known: bool = False


class LifecycleEvidence(EvidenceBase):
    event_type: Literal[
        "requested",
        "proposed",
        "sent",
        "accepted",
        "implementation_authorized",
        "started",
        "partially_completed",
        "delivered",
        "abandoned",
        "cancelled",
    ]
    event_date: str | None = None


class BusinessRuleEvidence(EvidenceBase):
    rule: str
    rule_type: str | None = None
    unresolved: bool = False


class BusinessProcessEvidence(EvidenceBase):
    name: str
    actors: list[str] = Field(default_factory=list)
    steps: list[str] = Field(default_factory=list)
    exchanges: list[str] = Field(default_factory=list)


class EvidencePayloadBase(BaseModel):
    client: str | None = None
    date: str | None = None
    title: str | None = None
    identifiers: list[TypedIdentifier] = Field(default_factory=list)
    lifecycle_events: list[LifecycleEvidence] = Field(default_factory=list)

    model_config = ConfigDict(extra="forbid")


class DemandeEvidence(EvidencePayloadBase):
    document_role: Literal["demande"]
    requirements: list[RequirementEvidence] = Field(default_factory=list)
    actions: list[ActionEvidence] = Field(default_factory=list)
    resources: list[ResourceEvidence] = Field(default_factory=list)
    efforts: list[EffortEvidence] = Field(default_factory=list)
    systems: list[str] = Field(default_factory=list)
    request_nature: Literal[
        "new_system", "enhancement", "correction", "extension", "mixed", "unknown"
    ] = "unknown"


class OfferEvidence(EvidencePayloadBase):
    document_role: Literal["offre"]
    offer_type: Literal["commercial", "technical", "unknown"] = "unknown"
    proposed_scope: list[str] = Field(default_factory=list)
    actions: list[ActionEvidence] = Field(default_factory=list)
    efforts: list[EffortEvidence] = Field(default_factory=list)


class MaintenanceEvidence(EvidencePayloadBase):
    document_role: Literal["maintenance_evolutive"]
    requirements: list[RequirementEvidence] = Field(default_factory=list)
    actions: list[ActionEvidence] = Field(default_factory=list)
    resources: list[ResourceEvidence] = Field(default_factory=list)
    efforts: list[EffortEvidence] = Field(default_factory=list)


class DeliveryNoteEvidence(EvidencePayloadBase):
    document_role: Literal["bon_livraison"]
    delivered_items: list[ActionEvidence] = Field(default_factory=list)
    delivered_quantity: float | None = Field(default=None, ge=0)
    delivered_jh: float | None = Field(default=None, ge=0)


class SpecificationEvidence(EvidencePayloadBase):
    document_role: Literal["specification_interne"]
    requirements: list[RequirementEvidence] = Field(default_factory=list)
    actions: list[ActionEvidence] = Field(default_factory=list)
    resources: list[ResourceEvidence] = Field(default_factory=list)
    efforts: list[EffortEvidence] = Field(default_factory=list)


class BusinessReferenceEvidence(EvidencePayloadBase):
    document_role: Literal["business_process_reference"]
    domain: str | None = None
    product: str | None = None
    processes: list[BusinessProcessEvidence] = Field(default_factory=list)
    rules: list[BusinessRuleEvidence] = Field(default_factory=list)
    unresolved_items: list[BusinessRuleEvidence] = Field(default_factory=list)


class OrderEvidence(EvidencePayloadBase):
    document_role: Literal["ordre_implementation", "bon_commande"]
    authorized_items: list[ActionEvidence] = Field(default_factory=list)
    accepted_jh: float | None = Field(default=None, ge=0)


class EmailEvidence(EvidencePayloadBase):
    document_role: Literal["email"]
    requirements: list[RequirementEvidence] = Field(default_factory=list)
    actions: list[ActionEvidence] = Field(default_factory=list)
    efforts: list[EffortEvidence] = Field(default_factory=list)


class UnknownEvidence(EvidencePayloadBase):
    document_role: Literal["unknown"]
    summary: str | None = None


EvidencePayload = Annotated[
    DemandeEvidence
    | OfferEvidence
    | MaintenanceEvidence
    | DeliveryNoteEvidence
    | SpecificationEvidence
    | BusinessReferenceEvidence
    | OrderEvidence
    | EmailEvidence
    | UnknownEvidence,
    Field(discriminator="document_role"),
]


class EvidenceDocument(BaseModel):
    schema_version: Literal["1"] = "1"
    source: SourceDocument
    role_classification: RoleClassification
    payload: EvidencePayload
    review_status: ReviewStatus = "candidate"
    reviewed_payload: EvidencePayload | None = None
    feedback_note: str | None = None
    extraction_issues: list[str] = Field(default_factory=list)

    model_config = ConfigDict(extra="forbid")

    @property
    def effective_payload(self) -> EvidencePayload | None:
        if self.review_status != "confirmed":
            return None
        return self.reviewed_payload or self.payload


class EvidenceExtraction(BaseModel):
    """Model-owned output. Review state and source metadata are added by code."""

    payload: EvidencePayload
    extraction_issues: list[str] = Field(default_factory=list)

    model_config = ConfigDict(extra="forbid")
