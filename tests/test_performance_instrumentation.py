import io
import json
import logging

import pytest

import performance


def _logged_payload(stream):
    message = stream.getvalue()
    record = next(line for line in message.splitlines() if "rag_performance " in line)
    return json.loads(record.split("rag_performance ", 1)[1])


@pytest.fixture
def telemetry_stream(monkeypatch):
    # Exercise the production setup path regardless of handlers installed by pytest.
    monkeypatch.setattr(performance.logger, "handlers", [])
    performance.configure_performance_logger()
    handlers = performance.logger.handlers
    assert len(handlers) == 1
    stream = io.StringIO()
    monkeypatch.setattr(handlers[0], "stream", stream)
    return stream


def test_performance_logger_emits_info_once_to_console(monkeypatch):
    monkeypatch.setattr(performance.logger, "handlers", [])
    performance.configure_performance_logger()
    before = tuple(performance.logger.handlers)
    performance.configure_performance_logger()
    assert performance.logger.level == logging.INFO
    assert performance.logger.propagate is False
    assert tuple(performance.logger.handlers) == before
    assert len(performance.logger.handlers) == 1
    assert performance.logger.handlers[0].level == logging.INFO


def test_trace_emits_stage_calls_counts_context_and_outcome_without_input_text(telemetry_stream):
    trace, token = performance.start_request_trace()
    try:
        performance.set_trace_value("question_category", "COLLEGE")
        with performance.measure_stage("question_classification"):
            pass
        performance.set_call_cycle("generation", 2)
        with performance.measure_gemini_call("generation", attempt=1):
            pass
        performance.set_context_metrics(2, "private question and document text")
        performance.set_trace_value("outcome", "success")
    finally:
        performance.finish_request_trace(trace, token)

    payload = _logged_payload(telemetry_stream)
    assert telemetry_stream.getvalue().count("rag_performance ") == 1
    assert payload["total_endpoint_ms"] >= 0
    assert payload["stage_durations_ms"]["question_classification"][0] >= 0
    assert payload["question_category"] == "COLLEGE"
    assert payload["chunks_retrieved"] == payload["chunks_passed_to_gemini"] == 2
    assert payload["approx_context_characters"] > 0
    assert payload["approx_context_tokens"] > 0
    assert payload["gemini_calls"] == 1
    assert payload["generation_attempts"] == 1
    assert payload["gemini_call_durations_ms"][0]["cycle"] == 2
    assert payload["outcome"] == "success"
    assert "private question" not in telemetry_stream.getvalue()
    assert "document text" not in telemetry_stream.getvalue()


def test_retry_metrics_count_attempts_and_measure_sleep_without_real_delay(monkeypatch, telemetry_stream):
    slept = []
    monkeypatch.setattr(performance.time, "sleep", lambda seconds: slept.append(seconds))
    trace, token = performance.start_request_trace()
    try:
        performance.record_retry("generation", 2)
        performance.record_retry("evaluation", 3)
        performance.record_retry_event("adaptive_regeneration")
    finally:
        performance.finish_request_trace(trace, token)

    payload = _logged_payload(telemetry_stream)
    assert slept == [2, 3]
    assert payload["retry_count"] == 3
    assert payload["retry_counts"] == {
        "generation": 1,
        "evaluation": 1,
        "adaptive_regeneration": 1,
    }
    assert payload["retry_sleep_ms"]["generation"] >= 0
    assert payload["retry_sleep_ms"]["evaluation"] >= 0


def test_trace_does_not_swallow_operation_exceptions(telemetry_stream):
    trace, token = performance.start_request_trace()
    try:
        with pytest.raises(RuntimeError, match="expected"):
            with performance.measure_stage("failing_stage"):
                raise RuntimeError("expected")
    finally:
        performance.finish_request_trace(trace, token)
