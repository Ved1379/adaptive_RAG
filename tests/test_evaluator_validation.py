import json
from types import SimpleNamespace

import pytest

import evaluator


VALID = {metric: "PASS" for metric in evaluator.METRICS}
FAILURE = {metric: "FAIL" for metric in evaluator.METRICS}


@pytest.mark.parametrize("result", [
    {},
    {k: v for k, v in VALID.items() if k != "relevance"},
    {**VALID, "extra": "PASS"},
    {**VALID, "faithfulness": "pass"},
    {**VALID, "relevance": None},
    [],
    None,
])
def test_invalid_evaluation_uses_failure_handling(monkeypatch, result):
    calls = []
    monkeypatch.setattr(evaluator.client.models, "generate_content", lambda **kw:
                        calls.append(kw) or SimpleNamespace(text=json.dumps(result)))
    monkeypatch.setattr(evaluator, "record_retry", lambda *args: None)
    assert evaluator.evaluate_answer("context", "question", "answer") == FAILURE
    assert len(calls) == 3


def test_duplicate_metric_rejected(monkeypatch):
    response = json.dumps(VALID)[:-1] + ', "faithfulness": "PASS"}'
    monkeypatch.setattr(evaluator.client.models, "generate_content",
                        lambda **kw: SimpleNamespace(text=response))
    monkeypatch.setattr(evaluator, "record_retry", lambda *args: None)
    assert evaluator.evaluate_answer("", "", "") == FAILURE


def test_valid_mixed_metrics_preserved(monkeypatch):
    expected = {**VALID, "relevance": "FAIL"}
    calls = []
    monkeypatch.setattr(evaluator.client.models, "generate_content", lambda **kw:
                        calls.append(kw) or SimpleNamespace(text="\x60\x60\x60json\n" + json.dumps(expected) + "\n\x60\x60\x60"))
    assert evaluator.evaluate_answer("", "", "") == expected
    assert len(calls) == 1
