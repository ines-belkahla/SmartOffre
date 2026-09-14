"""Isolated corpus replay benchmark for the admin technical dashboard."""

from __future__ import annotations

from datetime import datetime, timezone
from math import ceil
from time import monotonic
from typing import Any

from offer_api.services.pipeline import generation_metadata


def _ratio(numerator: float, denominator: float) -> float | None:
    return numerator / denominator if denominator else None


def _p95(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, ceil(0.95 * len(ordered)) - 1)]


def run_automated_benchmark() -> dict[str, Any]:
    from ai.cli import charger_categories
    from ai.generate import generate_offer_from_demande
    from ai.ingestion import extraire_texte
    from ai.linking import _EMBEDDING_CACHE, load_all_documents
    from ai.paths import DATA_DIR
    from ai.retrieval import find_precedents
    from ai.telemetry import ModelTelemetry, collect_model_telemetry

    documents = load_all_documents()
    by_id = {str(item.get("document_id")): item for item in documents}
    demands = [
        item
        for item in documents
        if item.get("type") == "demande"
        and str(item.get("paired_document_id")) in by_id
        and by_id[str(item.get("paired_document_id"))].get("type") == "offre"
    ]
    if not demands:
        raise ValueError("Aucune demande appariée n'est disponible pour le benchmark")

    started_at = datetime.now(timezone.utc)
    started = monotonic()
    categories = charger_categories()
    telemetry = ModelTelemetry()
    retrieval_tp = retrieval_fn = 0
    completion_count = 0
    compliance_count = 0
    coverage_total = 0.0
    coverage_covered = 0.0
    latencies: list[float] = []
    errors: list[str] = []
    raw_demands = DATA_DIR / "raw" / "demandes"
    _EMBEDDING_CACHE.clear()

    with collect_model_telemetry(telemetry):
        for demand in demands:
            demand_id = str(demand.get("document_id"))
            expected_offer_id = str(demand.get("paired_document_id"))
            fold_documents = [
                item for item in documents if str(item.get("document_id")) != demand_id
            ]

            case_started = monotonic()
            retrieval_recorded = False
            try:
                retrieved = find_precedents(demand, k=3, documents=fold_documents)
                retrieved_ids = [str(item.offer.get("document_id")) for item in retrieved]
                hit = expected_offer_id in retrieved_ids
                retrieval_tp += int(hit)
                retrieval_fn += int(not hit)
                retrieval_recorded = True

                source_path = raw_demands / str(demand.get("fichier_source"))
                source_text = extraire_texte(source_path)
                result = generate_offer_from_demande(
                    source_text,
                    categories,
                    retrieval_documents=fold_documents,
                    write_log=False,
                )
                if result.get("status") != "draft_generated":
                    message = str(result.get("message") or "clarification requise")
                    diagnostics = result.get("diagnostics") or {}
                    issues = diagnostics.get("issues") or []
                    if issues:
                        message += " | " + "; ".join(str(issue) for issue in issues)
                    errors.append(f"{demand_id}: {message}")
                    continue
                completion_count += 1
                quality = result.get("quality") or {}
                compliance_count += int(quality.get("passed") is True)
                coverage = result.get("requirement_coverage") or {}
                total = coverage.get("total")
                covered = coverage.get("covered")
                if isinstance(total, (int, float)) and total >= 0:
                    coverage_total += float(total)
                if isinstance(covered, (int, float)) and covered >= 0:
                    coverage_covered += float(covered)
            except Exception as error:
                if not retrieval_recorded:
                    retrieval_fn += 1
                errors.append(f"{demand_id}: {type(error).__name__}: {error}")
            finally:
                latencies.append((monotonic() - case_started) * 1000)

    metrics = telemetry.as_dict()
    precision = _ratio(retrieval_tp, len(demands) * 3)
    recall = _ratio(retrieval_tp, retrieval_tp + retrieval_fn)
    retrieval_f1 = (
        2 * precision * recall / (precision + recall)
        if precision is not None and recall is not None and precision + recall
        else None
    )
    calls = float(metrics.get("call_count") or 0)
    schema_attempts = float(metrics.get("schema_attempts") or 0)
    output_tokens = float(metrics.get("output_tokens") or 0)
    generation_seconds = float(metrics.get("generation_duration_ms") or 0) / 1000
    retrieval_queries = float(metrics.get("retrieval_query_count") or 0)

    return {
        "started_at": started_at.isoformat(),
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "duration_ms": round((monotonic() - started) * 1000),
        "document_count": len(demands),
        "completed_document_count": completion_count,
        "error_count": len(errors),
        "errors": errors,
        **generation_metadata(),
        "retrieval_precision_at_3": precision,
        "retrieval_recall_at_3": recall,
        "retrieval_f1_at_3": retrieval_f1,
        "requirement_coverage_rate": _ratio(coverage_covered, coverage_total),
        "schema_valid_output_rate": _ratio(
            float(metrics.get("schema_valid_outputs") or 0), schema_attempts
        ),
        "compliance_pass_rate": _ratio(compliance_count, completion_count),
        "p95_end_to_end_latency_ms": _p95(latencies),
        "successful_completion_rate": _ratio(completion_count, len(demands)),
        "retry_rate": _ratio(float(metrics.get("retry_count") or 0), calls),
        "average_input_tokens_per_document": _ratio(
            float(metrics.get("input_tokens") or 0), len(demands)
        ),
        "average_output_tokens_per_document": _ratio(output_tokens, len(demands)),
        "output_tokens_per_second": _ratio(output_tokens, generation_seconds),
        "average_best_retrieval_similarity": metrics.get("retrieval_best_similarity"),
        "retrieval_coverage_rate": _ratio(
            float(metrics.get("retrieval_queries_with_results") or 0), retrieval_queries
        ),
        "average_selected_retrieval_similarity": metrics.get(
            "retrieval_average_selected_similarity"
        ),
    }
