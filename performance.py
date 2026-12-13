"""Lightweight, privacy-safe instrumentation for RAG request timings."""

import contextvars
import json
import logging
import math
import time
from contextlib import contextmanager


logger = logging.getLogger("adaptive_rag.performance")
_current_trace = contextvars.ContextVar("adaptive_rag_performance_trace", default=None)


def configure_performance_logger():
    """Send telemetry to the console once, independently of root log levels."""
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setLevel(logging.INFO)
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        logger.addHandler(handler)
    # The dedicated handler is the sole output path, avoiding propagated duplicates.
    logger.propagate = False


configure_performance_logger()


class PerformanceTrace:
    def __init__(self):
        self.started_at = time.perf_counter()
        self.stage_durations_ms = {}
        self.gemini_calls = []
        self.generation_attempts = 0
        self.evaluation_attempts = 0
        self.retry_count = 0
        self.retry_sleep_ms = {"generation": 0.0, "evaluation": 0.0}
        self.retry_counts = {"generation": 0, "evaluation": 0, "adaptive_regeneration": 0}
        self.call_cycles = {"generation": 0, "evaluation": 0}
        self.question_category = "UNKNOWN"
        self.chunks_retrieved = 0
        self.chunks_passed_to_gemini = 0
        self.approx_context_characters = 0
        self.approx_context_tokens = 0
        self.outcome = "failure"

    def add_duration(self, stage, duration_ms):
        try:
            self.stage_durations_ms.setdefault(stage, []).append(round(max(0.0, duration_ms), 3))
        except Exception:
            pass

    def payload(self, total_endpoint_ms=None):
        return {
            "stage_durations_ms": self.stage_durations_ms,
            "total_endpoint_ms": round(total_endpoint_ms, 3) if total_endpoint_ms is not None else None,
            "question_category": self.question_category,
            "chunks_retrieved": self.chunks_retrieved,
            "chunks_passed_to_gemini": self.chunks_passed_to_gemini,
            "approx_context_characters": self.approx_context_characters,
            "approx_context_tokens": self.approx_context_tokens,
            "gemini_calls": len(self.gemini_calls),
            "gemini_call_durations_ms": self.gemini_calls,
            "generation_attempts": self.generation_attempts,
            "evaluation_attempts": self.evaluation_attempts,
            "retry_count": self.retry_count,
            "retry_counts": self.retry_counts,
            "retry_sleep_ms": {key: round(value, 3) for key, value in self.retry_sleep_ms.items()},
            "outcome": self.outcome,
        }


@contextmanager
def measure_stage(stage):
    """Record elapsed wall-clock time without affecting the wrapped operation."""
    started_at = time.perf_counter()
    try:
        yield
    finally:
        trace = _current_trace.get()
        if trace is not None:
            try:
                trace.add_duration(stage, (time.perf_counter() - started_at) * 1000)
            except Exception:
                pass


@contextmanager
def measure_gemini_call(kind, attempt):
    """Record an individual provider call, excluding prompt contents."""
    trace = _current_trace.get()
    started_at = time.perf_counter()
    if trace is not None:
        try:
            if kind == "generation":
                trace.generation_attempts += 1
            elif kind == "evaluation":
                trace.evaluation_attempts += 1
        except Exception:
            pass
    try:
        yield
    finally:
        if trace is not None:
            try:
                duration_ms = round((time.perf_counter() - started_at) * 1000, 3)
                trace.gemini_calls.append({
                    "stage": kind,
                    "cycle": trace.call_cycles.get(kind),
                    "attempt": attempt,
                    "duration_ms": duration_ms,
                })
                trace.add_duration(f"gemini_{kind}", duration_ms)
            except Exception:
                pass


def record_retry(kind, sleep_seconds):
    trace = _current_trace.get()
    if trace is not None:
        try:
            record_retry_event(kind)
        except Exception:
            pass
    started_at = time.perf_counter()
    try:
        time.sleep(sleep_seconds)
    finally:
        if trace is not None:
            try:
                trace.retry_sleep_ms[kind] += (time.perf_counter() - started_at) * 1000
            except Exception:
                pass


def record_retry_event(kind):
    trace = _current_trace.get()
    if trace is not None:
        try:
            trace.retry_count += 1
            trace.retry_counts[kind] += 1
        except Exception:
            pass


def record_elapsed(stage, started_at):
    trace = _current_trace.get()
    if trace is not None:
        try:
            trace.add_duration(stage, (time.perf_counter() - started_at) * 1000)
        except Exception:
            pass


def set_call_cycle(kind, cycle):
    trace = _current_trace.get()
    if trace is not None:
        try:
            trace.call_cycles[kind] = cycle
        except Exception:
            pass


def set_trace_value(name, value):
    trace = _current_trace.get()
    if trace is not None:
        try:
            setattr(trace, name, value)
        except Exception:
            pass


def set_context_metrics(chunks, context):
    trace = _current_trace.get()
    if trace is None:
        return
    try:
        character_count = len(context)
        trace.chunks_retrieved = chunks
        trace.chunks_passed_to_gemini = chunks
        trace.approx_context_characters = character_count
        # A coarse diagnostic estimate only; it is not a provider token count.
        trace.approx_context_tokens = math.ceil(character_count / 4)
    except Exception:
        pass


def start_request_trace():
    trace = PerformanceTrace()
    try:
        return trace, _current_trace.set(trace)
    except Exception:
        return trace, None


def finish_request_trace(trace, token):
    """Emit one structured event, then clear request-local trace state."""
    try:
        total_ms = (time.perf_counter() - trace.started_at) * 1000
        logger.info("rag_performance %s", json.dumps(trace.payload(total_ms), separators=(",", ":")))
    except Exception:
        pass
    finally:
        try:
            if token is not None:
                _current_trace.reset(token)
        except Exception:
            pass
