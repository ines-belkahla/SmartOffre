from ai.telemetry import (
    ModelTelemetry,
    collect_model_telemetry,
    record_retrieval,
    record_schema_validation,
    tracked_model_call,
)


def test_model_telemetry_collects_tokens_retries_and_retrieval():
    telemetry = ModelTelemetry()
    response = {
        "prompt_eval_count": 120,
        "eval_count": 30,
        "total_duration": 2_000_000_000,
        "eval_duration": 1_000_000_000,
    }

    with collect_model_telemetry(telemetry):
        assert tracked_model_call(lambda: response, retry=True) is response
        record_schema_validation(False)
        record_schema_validation(True)
        record_retrieval([0.8, 0.6])

    metrics = telemetry.as_dict()
    assert metrics["call_count"] == 1
    assert metrics["retry_count"] == 1
    assert metrics["input_tokens"] == 120
    assert metrics["output_tokens"] == 30
    assert metrics["schema_attempts"] == 2
    assert metrics["schema_valid_outputs"] == 1
    assert metrics["retrieval_best_similarity"] == 0.8
    assert metrics["retrieval_average_selected_similarity"] == 0.7


def test_model_telemetry_records_provider_failure():
    telemetry = ModelTelemetry()

    def fail():
        raise RuntimeError("provider unavailable")

    with collect_model_telemetry(telemetry):
        try:
            tracked_model_call(fail)
        except RuntimeError:
            pass

    assert telemetry.as_dict()["failed_call_count"] == 1
