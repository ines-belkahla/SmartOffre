from enum import StrEnum


class UserRole(StrEnum):
    ENGINEER = "engineer"
    DIRECTOR = "director"
    ADMIN = "admin"


class OfferStatus(StrEnum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    CHANGES_REQUESTED = "changes_requested"
    REJECTED = "rejected"
    APPROVED = "approved"


class ReviewDecision(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"
    REQUEST_CHANGES = "request_changes"


class IncidentStatus(StrEnum):
    OPEN = "open"
    INVESTIGATING = "investigating"
    RESOLVED = "resolved"


class RevisionOrigin(StrEnum):
    GENERATED = "generated"
    ENGINEER_EDIT = "engineer_edit"
    REQUESTED_CHANGE = "requested_change"


class GenerationStatus(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class DocumentSource(StrEnum):
    GENERATED = "generated"
    ENGINEER_UPLOAD = "engineer_upload"


class ScanStatus(StrEnum):
    NOT_REQUIRED = "not_required"
    PENDING = "pending"
    CLEAN = "clean"
    INFECTED = "infected"
    FAILED = "failed"


class TicketStatus(StrEnum):
    DRAFT = "draft"
    READY = "ready"
    ASSIGNED = "assigned"
    IN_PROGRESS = "in_progress"
    BLOCKED = "blocked"
    IN_REVIEW = "in_review"
    COMPLETED = "completed"
    CLOSED = "closed"
    CANCELLED = "cancelled"


class AssignmentMode(StrEnum):
    MANUAL = "manual"
    LEAST_WORKLOAD = "least_workload"
    SKILLS_AVAILABILITY = "skills_availability"


class ConversionStatus(StrEnum):
    PENDING = "pending"
    READY = "ready"
    FAILED = "failed"
