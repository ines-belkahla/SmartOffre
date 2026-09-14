from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.dialects import oracle


LOGICAL_SCHEMA: dict[str, tuple[str, ...]] = {
    "users": ("id", "email", "full_name", "password_hash", "role", "is_active", "created_at", "updated_at"),
    "demands": ("id", "engineer_id", "source_text", "source_file_name", "source_file_path", "extracted_data", "created_at", "updated_at"),
    "offers": ("id", "demand_id", "engineer_id", "status", "offer_type", "title", "current_content", "current_structure", "current_quality", "confidence", "submitted_at", "decided_at", "archived_at", "created_at", "updated_at"),
    "offer_revisions": ("id", "offer_id", "revision_number", "author_id", "origin", "content", "structure", "quality", "modification_percent", "created_at"),
    "offer_documents": (
        "id", "offer_id", "parent_id", "created_by_id", "version_number", "source", "offer_type",
        "original_name", "docx_storage_key", "docx_sha256", "docx_size_bytes",
        "pdf_storage_key", "pdf_sha256", "pdf_size_bytes", "scan_status",
        "conversion_status", "processing_error", "extracted_text", "candidate_structure",
        "confirmed_structure", "confirmed_at", "submitted_at", "approved_at",
        "reviewed_docx_storage_key", "reviewed_docx_sha256", "reviewed_docx_size_bytes",
        "created_at",
    ),
    "reviews": ("id", "offer_id", "document_id", "director_id", "decision", "comment", "created_at"),
    "review_annotations": ("id", "document_id", "director_id", "selected_text", "comment", "created_at"),
    "generation_runs": ("id", "demand_id", "offer_id", "status", "text_model", "vision_model", "embedding_model", "prompt_version", "duration_ms", "extraction_quality", "result_summary", "error_message", "started_at", "finished_at"),
    "incidents": ("id", "offer_id", "generation_run_id", "reported_by_id", "assigned_admin_id", "description", "status", "admin_notes", "resolved_at", "created_at", "updated_at"),
    "attachments": ("id", "demand_id", "offer_id", "original_name", "storage_path", "content_type", "size_bytes", "created_at"),
    "audit_events": ("id", "actor_id", "offer_id", "event_type", "details", "created_at"),
    "knowledge_documents": (
        "id", "legacy_document_id", "document_type", "source_file_name", "client", "category",
        "payload", "review_status", "reviewed_payload", "feedback_note", "reviewed_by_id",
        "reviewed_at", "source_sha256", "extraction_version", "imported_at",
    ),
    "user_profiles": ("id", "user_id", "profile_code", "weekly_capacity_days", "created_at", "updated_at"),
    "skills": ("id", "code", "name", "created_at"),
    "user_skills": ("id", "user_id", "skill_id", "proficiency", "created_at"),
    "user_availability": ("id", "user_id", "starts_at", "ends_at", "capacity_days", "created_at"),
    "tickets": (
        "id", "offer_id", "parent_id", "generation_key", "work_type", "required_profile",
        "required_skills", "title", "description", "estimated_person_days", "planned_start_at",
        "due_at", "priority", "status", "assignment_mode", "assignee_id", "progress_percent",
        "completed_at", "created_at", "updated_at",
    ),
    "ticket_assignments": (
        "id", "ticket_id", "assignee_id", "assigned_by_id", "mode", "is_override",
        "reason", "assigned_at", "ended_at",
    ),
    "ticket_status_history": ("id", "ticket_id", "from_status", "to_status", "changed_by_id", "reason", "created_at"),
}

_SAFE_ORACLE_IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9_$#]{0,29}$")
_ORACLE_RESERVED_WORDS = oracle.dialect().identifier_preparer.reserved_words


@dataclass(frozen=True)
class DatabaseNameMap:
    tables: dict[str, str]
    columns: dict[str, dict[str, str]]
    source: Path | None = None

    def table(self, logical_name: str) -> str:
        return self.tables[logical_name]

    def column(self, table: str, logical_name: str) -> str:
        return self.columns[table][logical_name]

    def foreign_key(self, table: str, column: str) -> str:
        return f"{self.table(table)}.{self.column(table, column)}"


def default_name_map() -> DatabaseNameMap:
    return DatabaseNameMap(
        tables={table: table for table in LOGICAL_SCHEMA},
        columns={table: {column: column for column in columns} for table, columns in LOGICAL_SCHEMA.items()},
    )


def _validate_identifier(value: Any, location: str) -> str:
    if not isinstance(value, str) or not _SAFE_ORACLE_IDENTIFIER.fullmatch(value):
        raise ValueError(f"{location} must be a safe unquoted Oracle identifier (1-30 characters)")
    if value.lower() in _ORACLE_RESERVED_WORDS:
        raise ValueError(f"{location} uses Oracle reserved word {value!r}; choose an unquoted identifier")
    # SQLAlchemy treats lowercase Oracle names as case-insensitive and emits
    # normal unquoted identifiers; Oracle stores them uppercase internally.
    return value.lower()


def load_name_map(path: Path | str, require_three_character_tables: bool = False) -> DatabaseNameMap:
    source = Path(path)
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Cannot read database name map {source}: {error}") from error
    if not isinstance(payload, dict) or not isinstance(payload.get("tables"), dict):
        raise ValueError("Database name map must contain a 'tables' object")
    required_tables = set(LOGICAL_SCHEMA)
    supplied_tables = set(payload["tables"])
    if supplied_tables != required_tables:
        missing = sorted(required_tables - supplied_tables)
        extra = sorted(supplied_tables - required_tables)
        raise ValueError(f"Table mapping must be complete; missing={missing}, extra={extra}")

    table_names: dict[str, str] = {}
    column_names: dict[str, dict[str, str]] = {}
    seen_tables: set[str] = set()
    require_three = require_three_character_tables or payload.get("require_three_character_tables") is True
    for logical_table, logical_columns in LOGICAL_SCHEMA.items():
        entry = payload["tables"][logical_table]
        if not isinstance(entry, dict) or not isinstance(entry.get("columns"), dict):
            raise ValueError(f"tables.{logical_table} must contain name and columns")
        physical_table = _validate_identifier(entry.get("name"), f"tables.{logical_table}.name")
        if require_three and len(physical_table) != 3:
            raise ValueError(f"Table {logical_table!r} must map to exactly three characters")
        folded_table = physical_table.upper()
        if folded_table in seen_tables:
            raise ValueError(f"Duplicate physical table name: {physical_table}")
        seen_tables.add(folded_table)
        table_names[logical_table] = physical_table

        supplied_columns = set(entry["columns"])
        required_columns = set(logical_columns)
        if supplied_columns != required_columns:
            missing = sorted(required_columns - supplied_columns)
            extra = sorted(supplied_columns - required_columns)
            raise ValueError(
                f"Column mapping for {logical_table!r} must be complete; missing={missing}, extra={extra}"
            )
        seen_columns: set[str] = set()
        column_names[logical_table] = {}
        for logical_column in logical_columns:
            physical_column = _validate_identifier(
                entry["columns"][logical_column],
                f"tables.{logical_table}.columns.{logical_column}",
            )
            folded_column = physical_column.upper()
            if folded_column in seen_columns:
                raise ValueError(f"Duplicate physical column in {logical_table!r}: {physical_column}")
            seen_columns.add(folded_column)
            column_names[logical_table][logical_column] = physical_column
    return DatabaseNameMap(table_names, column_names, source.resolve())


_configured_map: DatabaseNameMap | None = None


def configure_name_map(path: Path | str | None, require_three_character_tables: bool = False) -> DatabaseNameMap:
    global _configured_map
    candidate = load_name_map(path, require_three_character_tables) if path else default_name_map()
    if _configured_map is not None and _configured_map != candidate:
        raise RuntimeError("Database name mapping is already loaded; restart the process to change it")
    _configured_map = candidate
    return candidate


def get_name_map() -> DatabaseNameMap:
    global _configured_map
    if _configured_map is None:
        path = os.getenv("OFFER_APP_DATABASE_NAME_MAP")
        require_three = os.getenv("OFFER_APP_REQUIRE_THREE_CHARACTER_TABLES", "").lower() in {
            "1", "true", "yes", "on"
        }
        _configured_map = load_name_map(path, require_three) if path else default_name_map()
    return _configured_map


def table_name(logical_name: str) -> str:
    return get_name_map().table(logical_name)


def column_name(table: str, logical_name: str) -> str:
    return get_name_map().column(table, logical_name)


def foreign_key(table: str, column: str) -> str:
    return get_name_map().foreign_key(table, column)


def database_object_name(postgresql_name: str) -> str | None:
    """Keep shipped PostgreSQL names; let Oracle mappings use short generated names."""
    return postgresql_name if get_name_map().source is None else None
