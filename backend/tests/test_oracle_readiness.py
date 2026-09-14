from __future__ import annotations

import importlib.util
import json
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy.dialects import oracle

from offer_api.api.routes.admin import calculate_statistics, calculate_technical_metrics
from offer_api.db.base import Base
from offer_api.db.naming import LOGICAL_SCHEMA, default_name_map, load_name_map
from offer_api.db.models import GenerationRun, Offer, OfferRevision
from offer_api.db.types import PortableBoolean, PortableJSON
from offer_api.domain.enums import GenerationStatus, OfferStatus


def complete_mapping() -> dict:
    return {
        "tables": {
            table: {
                "name": f"T{index:02}",
                "columns": {column: f"C{column_index:02}" for column_index, column in enumerate(columns)},
            }
            for index, (table, columns) in enumerate(LOGICAL_SCHEMA.items())
        }
    }


def test_default_mapping_preserves_logical_names() -> None:
    mapping = default_name_map()
    assert mapping.table("offers") == "offers"
    assert mapping.column("knowledge_documents", "legacy_document_id") == "legacy_document_id"


def test_mapping_requires_complete_safe_unique_names(tmp_path: Path) -> None:
    payload = complete_mapping()
    path = tmp_path / "mapping.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    mapping = load_name_map(path, require_three_character_tables=True)
    assert len(mapping.tables) == 19

    del payload["tables"]["offers"]["columns"]["title"]
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="must be complete"):
        load_name_map(path)

    payload = complete_mapping()
    payload["tables"]["users"]["columns"]["email"] = "C00"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate physical column"):
        load_name_map(path)

    payload = complete_mapping()
    payload["tables"]["users"]["name"] = "unsafe-name"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="safe unquoted Oracle identifier"):
        load_name_map(path)

    payload = complete_mapping()
    payload["tables"]["reviews"]["columns"]["comment"] = "COMMENT"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="reserved word"):
        load_name_map(path)


def test_oracle_portable_types_compile_offline() -> None:
    dialect = oracle.dialect(max_identifier_length=30)
    assert str(PortableJSON().compile(dialect=dialect)) == "CLOB"
    assert str(PortableBoolean().compile(dialect=dialect)) == "VARCHAR2(1 CHAR)"
    assert "VARCHAR2" in str(Offer.__table__.c.status.type.compile(dialect=dialect))


def test_default_metadata_preserves_shipped_postgresql_object_names() -> None:
    assert "users_email_lower_uidx" in {index.name for index in Base.metadata.tables["users"].indexes}
    assert "knowledge_documents_legacy_document_id_key" in {
        constraint.name for constraint in Base.metadata.tables["knowledge_documents"].constraints
    }


def test_oracle_json_and_boolean_processors_round_trip() -> None:
    dialect = oracle.dialect()
    value = {"client": "Example", "items": [1, True]}
    encoded = PortableJSON().process_bind_param(value, dialect)
    assert isinstance(encoded, str)
    assert PortableJSON().process_result_value(encoded, dialect) == value
    assert PortableBoolean().process_bind_param(True, dialect) == "1"
    assert PortableBoolean().process_result_value("0", dialect) is False


def test_portable_statistics_use_latest_revision_and_valid_quality() -> None:
    offers = [
        Offer(
            status=OfferStatus.APPROVED,
            current_quality={"compliance_rate": "80"},
            revisions=[
                OfferRevision(revision_number=1, modification_percent=Decimal("10")),
                OfferRevision(revision_number=2, modification_percent=Decimal("20")),
            ],
        ),
        Offer(status=OfferStatus.SUBMITTED, current_quality={"compliance_rate": 100}, revisions=[]),
        Offer(status=OfferStatus.REJECTED, current_quality={"compliance_rate": "invalid"}, revisions=[]),
    ]
    result = calculate_statistics(offers)
    assert result.generated == 3
    assert result.approved == 1
    assert result.submitted == 1
    assert result.rejected == 1
    assert result.average_quality == 90
    assert result.average_modification_percent == 20


def test_technical_metrics_aggregate_quality_and_runtime_measurements() -> None:
    runs = [
        GenerationRun(
            status=GenerationStatus.SUCCEEDED,
            duration_ms=1000,
            extraction_quality={
                "passed": True,
                "requirement_coverage": {"total": 10, "covered": 8},
            },
            result_summary={
                "model_metrics": {
                    "call_count": 10,
                    "retry_count": 2,
                    "input_tokens": 100,
                    "output_tokens": 50,
                    "generation_duration_ms": 1000,
                    "schema_attempts": 10,
                    "schema_valid_outputs": 9,
                    "retrieval_query_count": 1,
                    "retrieval_selected_count": 2,
                    "retrieval_average_selected_similarity": 0.6,
                    "retrieval_best_similarity": 0.8,
                },
            },
        ),
        GenerationRun(
            status=GenerationStatus.FAILED,
            duration_ms=2000,
            extraction_quality={"passed": False},
            result_summary={
                "model_metrics": {
                    "call_count": 5,
                    "retry_count": 1,
                    "input_tokens": 50,
                    "output_tokens": 25,
                    "generation_duration_ms": 500,
                    "schema_attempts": 5,
                    "schema_valid_outputs": 4,
                    "retrieval_query_count": 1,
                    "retrieval_selected_count": 0,
                }
            },
        ),
    ]

    result = calculate_technical_metrics(runs)

    assert result.requirement_coverage_rate == pytest.approx(0.8)
    assert result.schema_valid_output_rate == pytest.approx(13 / 15)
    assert result.successful_completion_rate == pytest.approx(0.5)
    assert result.retry_rate == pytest.approx(0.2)
    assert result.p95_end_to_end_latency_ms == 2000
    assert result.average_input_tokens_per_document == 75
    assert result.output_tokens_per_second == 50
    assert result.retrieval_coverage_rate == pytest.approx(0.5)


def test_importer_upsert_counts_without_driver_specific_sql() -> None:
    script = Path(__file__).resolve().parents[2] / "scripts" / "import_legacy_corpus.py"
    spec = importlib.util.spec_from_file_location("legacy_importer", script)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    existing = type("Existing", (), {})()

    class FakeSession:
        def __init__(self) -> None:
            self.results = iter((None, existing))
            self.added = []
            self.committed = False

        def scalar(self, _statement):
            return next(self.results)

        def add(self, value):
            self.added.append(value)

        def commit(self):
            self.committed = True

    documents = [
        {"document_id": 1, "type": "demande", "fichier_source": "a.pdf", "categorie": "A"},
        {"document_id": 2, "type": "offre", "fichier_source": "b.pdf", "categorie": "B"},
    ]
    session = FakeSession()
    assert module.upsert_documents(session, documents) == (1, 1)
    assert session.committed
    assert existing.document_type == "offre"
    assert existing.payload == documents[1]
