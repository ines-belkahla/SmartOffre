"""Request-scoped model telemetry for generation runs."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from threading import Lock
from time import perf_counter_ns
from typing import Any, Callable, Iterator, TypeVar


Response = TypeVar("Response")


def _metric(response: Any, name: str) -> int:
    value = response.get(name, 0) if isinstance(response, dict) else getattr(response, name, 0)
    return int(value or 0)


@dataclass
class ModelTelemetry:
    call_count: int = 0
    successful_call_count: int = 0
    failed_call_count: int = 0
    retry_count: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    call_duration_ns: int = 0
    provider_duration_ns: int = 0
    generation_duration_ns: int = 0
    schema_attempts: int = 0
    schema_valid_outputs: int = 0
    retrieval_query_count: int = 0
    retrieval_queries_with_results: int = 0
    retrieval_selected_count: int = 0
    retrieval_score_total: float = 0.0
    retrieval_best_scores: list[float] = field(default_factory=list)
    _lock: Lock = field(default_factory=Lock, repr=False)

    def record_call(
        self,
        response: Any | None,
        elapsed_ns: int,
        *,
        retry: bool,
        succeeded: bool,
    ) -> None:
        with self._lock:
            self.call_count += 1
            self.successful_call_count += int(succeeded)
            self.failed_call_count += int(not succeeded)
            self.retry_count += int(retry)
            self.call_duration_ns += elapsed_ns
            if response is not None:
                self.input_tokens += _metric(response, "prompt_eval_count")
                self.output_tokens += _metric(response, "eval_count")
                self.provider_duration_ns += _metric(response, "total_duration")
                self.generation_duration_ns += _metric(response, "eval_duration")

    def record_schema_validation(self, valid: bool) -> None:
        with self._lock:
            self.schema_attempts += 1
            self.schema_valid_outputs += int(valid)

    def record_retrieval(self, scores: list[float]) -> None:
        with self._lock:
            self.retrieval_query_count += 1
            self.retrieval_queries_with_results += int(bool(scores))
            self.retrieval_selected_count += len(scores)
            self.retrieval_score_total += sum(scores)
            self.retrieval_best_scores.append(max(scores, default=0.0))

    def as_dict(self) -> dict[str, int | float | None]:
        with self._lock:
            average_selected = (
                self.retrieval_score_total / self.retrieval_selected_count
                if self.retrieval_selected_count
                else None
            )
            average_best_similarity = (
                sum(self.retrieval_best_scores) / len(self.retrieval_best_scores)
                if self.retrieval_best_scores
                else None
            )
            return {
                "call_count": self.call_count,
                "successful_call_count": self.successful_call_count,
                "failed_call_count": self.failed_call_count,
                "retry_count": self.retry_count,
                "input_tokens": self.input_tokens,
                "output_tokens": self.output_tokens,
                "call_duration_ms": round(self.call_duration_ns / 1_000_000, 3),
                "provider_duration_ms": round(self.provider_duration_ns / 1_000_000, 3),
                "generation_duration_ms": round(self.generation_duration_ns / 1_000_000, 3),
                "schema_attempts": self.schema_attempts,
                "schema_valid_outputs": self.schema_valid_outputs,
                "retrieval_query_count": self.retrieval_query_count,
                "retrieval_queries_with_results": self.retrieval_queries_with_results,
                "retrieval_selected_count": self.retrieval_selected_count,
                "retrieval_average_selected_similarity": average_selected,
                "retrieval_best_similarity": average_best_similarity,
            }


_CURRENT_TELEMETRY: ContextVar[ModelTelemetry | None] = ContextVar(
    "model_telemetry", default=None
)


@contextmanager
def collect_model_telemetry(
    telemetry: ModelTelemetry | None = None,
) -> Iterator[ModelTelemetry]:
    collector = telemetry or ModelTelemetry()
    token = _CURRENT_TELEMETRY.set(collector)
    try:
        yield collector
    finally:
        _CURRENT_TELEMETRY.reset(token)


def tracked_model_call(call: Callable[[], Response], *, retry: bool = False) -> Response:
    telemetry = _CURRENT_TELEMETRY.get()
    started = perf_counter_ns()
    try:
        response = call()
    except Exception:
        if telemetry is not None:
            telemetry.record_call(None, perf_counter_ns() - started, retry=retry, succeeded=False)
        raise
    if telemetry is not None:
        telemetry.record_call(
            response,
            perf_counter_ns() - started,
            retry=retry,
            succeeded=True,
        )
    return response


def record_schema_validation(valid: bool) -> None:
    telemetry = _CURRENT_TELEMETRY.get()
    if telemetry is not None:
        telemetry.record_schema_validation(valid)


def record_retrieval(scores: list[float]) -> None:
    telemetry = _CURRENT_TELEMETRY.get()
    if telemetry is not None:
        telemetry.record_retrieval(scores)
