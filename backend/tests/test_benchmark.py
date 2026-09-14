from __future__ import annotations

import pytest
from types import SimpleNamespace

from ai.retrieval import Precedent
from offer_api.services import benchmark


def benchmark_payload() -> dict:
    return {
        "started_at": "2026-08-06T10:00:00+00:00",
        "finished_at": "2026-08-06T10:01:00+00:00",
        "duration_ms": 60_000,
        "document_count": 3,
        "completed_document_count": 3,
        "error_count": 0,
        "errors": [],
        "text_model": "text",
        "vision_model": "vision",
        "embedding_model": "embedding",
        "prompt_version": "test",
        "retrieval_precision_at_3": 1 / 3,
        "retrieval_recall_at_3": 1.0,
        "retrieval_f1_at_3": 0.5,
        "requirement_coverage_rate": 1.0,
        "schema_valid_output_rate": 1.0,
        "compliance_pass_rate": 1.0,
        "p95_end_to_end_latency_ms": 20_000,
        "successful_completion_rate": 1.0,
        "retry_rate": 0.0,
        "average_input_tokens_per_document": 1000,
        "average_output_tokens_per_document": 500,
        "output_tokens_per_second": 20,
        "average_best_retrieval_similarity": 0.8,
        "retrieval_coverage_rate": 1.0,
        "average_selected_retrieval_similarity": 0.6,
    }


def test_automated_benchmark_uses_paired_offer_for_retrieval_f1(monkeypatch) -> None:
    documents = [
        {
            "document_id": "1",
            "type": "demande",
            "paired_document_id": "4",
            "fichier_source": "Demande_1.pdf",
        },
        {"document_id": "4", "type": "offre", "paired_document_id": "1"},
        {"document_id": "5", "type": "offre"},
    ]

    from ai import cli, generate, ingestion, linking, retrieval

    monkeypatch.setattr(linking, "load_all_documents", lambda: documents)
    monkeypatch.setattr(cli, "charger_categories", lambda: [])
    monkeypatch.setattr(ingestion, "extraire_texte", lambda _path: "demande complète")
    monkeypatch.setattr(
        retrieval,
        "find_precedents",
        lambda _query, k, documents: [
            Precedent(offer={"document_id": "4"}, score=0.8, matched_via="direct_offer_match"),
            Precedent(offer={"document_id": "5"}, score=0.5, matched_via="direct_offer_match"),
        ],
    )
    monkeypatch.setattr(
        generate,
        "generate_offer_from_demande",
        lambda *_args, **_kwargs: {
            "status": "draft_generated",
            "quality": {"passed": True},
            "requirement_coverage": {"total": 2, "covered": 2},
        },
    )
    monkeypatch.setattr(
        benchmark,
        "generation_metadata",
        lambda: {
            "text_model": "text",
            "vision_model": "vision",
            "embedding_model": "embedding",
            "prompt_version": "test",
        },
    )

    result = benchmark.run_automated_benchmark()

    assert result["document_count"] == 1
    assert result["completed_document_count"] == 1
    assert result["retrieval_precision_at_3"] == pytest.approx(1 / 3)
    assert result["retrieval_recall_at_3"] == 1
    assert result["retrieval_f1_at_3"] == pytest.approx(0.5)
    assert result["requirement_coverage_rate"] == 1
    assert result["compliance_pass_rate"] == 1


def test_automated_benchmark_preserves_clarification_reason(monkeypatch) -> None:
    documents = [
        {
            "document_id": "1",
            "type": "demande",
            "paired_document_id": "4",
            "fichier_source": "Demande_1.pdf",
        },
        {"document_id": "4", "type": "offre"},
    ]
    from ai import cli, generate, ingestion, linking, retrieval

    monkeypatch.setattr(linking, "load_all_documents", lambda: documents)
    monkeypatch.setattr(cli, "charger_categories", lambda: [])
    monkeypatch.setattr(ingestion, "extraire_texte", lambda _path: "demande complète")
    monkeypatch.setattr(retrieval, "find_precedents", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(
        generate,
        "generate_offer_from_demande",
        lambda *_args, **_kwargs: {
            "status": "clarification_needed",
            "message": "Estimation incomplète",
        },
    )

    result = benchmark.run_automated_benchmark()

    assert result["errors"] == ["1: Estimation incomplète"]


def test_automated_benchmark_requires_paired_demands(monkeypatch) -> None:
    from ai import linking

    monkeypatch.setattr(linking, "load_all_documents", lambda: [])

    with pytest.raises(ValueError, match="Aucune demande appariée"):
        benchmark.run_automated_benchmark()


def test_admin_benchmark_routes_load_and_persist_results(monkeypatch) -> None:
    from offer_api.api.routes import admin

    payload = benchmark_payload()

    class FakeDatabase:
        def __init__(self) -> None:
            self.added = []
            self.committed = False

        def scalar(self, _query):
            return SimpleNamespace(details=payload)

        def add(self, value) -> None:
            self.added.append(value)

        def commit(self) -> None:
            self.committed = True

        def rollback(self) -> None:
            raise AssertionError("rollback should not be called")

    database = FakeDatabase()
    latest = admin.latest_benchmark(database, SimpleNamespace(id=1))
    assert latest is not None
    assert latest.retrieval_f1_at_3 == 0.5

    monkeypatch.setattr(admin, "run_automated_benchmark", lambda: payload)
    result = admin.run_benchmark(database, SimpleNamespace(id=7))

    assert result.document_count == 3
    assert database.committed is True
    assert database.added[0].event_type == "benchmark.completed"
    assert database.added[0].actor_id == 7
