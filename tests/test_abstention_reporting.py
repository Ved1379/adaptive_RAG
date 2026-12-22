import json

import pytest

import rag


PASS = {key: "PASS" for key in (
    "faithfulness", "relevance", "groundedness", "completeness", "factual_consistency"
)}
ABSTENTION = "I don't have enough information in the provided documents."


@pytest.mark.parametrize("case", ["no_chunks", "exhausted", "model_abstention", "verified"])
def test_abstention_reporting(monkeypatch, case):
    records = []

    class Session:
        def add(self, record):
            records.append(record)

        def commit(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(rag, "SessionLocal", Session)
    monkeypatch.setattr(rag, "classify_question", lambda *args: {
        "category": "COLLEGE", "standalone_question": "Question",
        "requires_context": False, "clarification_required": False,
        "clarification_question": None,
    })
    monkeypatch.setattr(rag, "retrieve_chunks", lambda q: (
        ([], []) if case == "no_chunks" else (["Approved text"], [{"document": "a.pdf"}])
    ))
    monkeypatch.setattr(rag, "generate_with_retry", lambda p: (
        ABSTENTION if case == "model_abstention" else "An answer"
    ))
    monkeypatch.setattr(rag, "evaluate_answer", lambda *args: (
        {**PASS, "faithfulness": "FAIL"} if case == "exhausted" else PASS.copy()
    ))
    result = rag.ask_question("Question")
    if case == "verified":
        assert result["outcome"] == "PASSED"
        assert result["evaluation"] == PASS
        assert json.loads(records[0].final_evaluation) == PASS
    else:
        assert result["outcome"] == "ABSTAINED"
        assert result["evaluation"] is None
        if records:
            assert records[0].final_evaluation is None
            if case == "model_abstention":
                assert records[0].initial_evaluation is None
