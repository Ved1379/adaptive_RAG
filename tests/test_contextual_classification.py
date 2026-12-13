import json
from types import SimpleNamespace

import pytest

import router


def _classifier_response(
    category,
    standalone_question,
    clarification_required=False,
    clarification_question=None,
    requires_context=False,
):
    return json.dumps({
        "category": category,
        "standalone_question": standalone_question,
        "requires_context": requires_context,
        "clarification_required": clarification_required,
        "clarification_question": clarification_question,
    })


def test_at_two_uses_wednesday_history_and_one_classifier_call(monkeypatch):
    history = [
        {"role": "user", "content": "What is at 11 am on Wednesday?"},
        {"role": "assistant", "content": "Short break from 11:00 to 11:15."},
    ]
    calls = []
    monkeypatch.setattr(
        router.client.models,
        "generate_content",
        lambda **kwargs: (
            calls.append(kwargs)
            or SimpleNamespace(text=_classifier_response(
                "COLLEGE", "What is scheduled at 2 on Wednesday?", requires_context=True
            ))
        ),
    )

    result = router.classify_question("At 2", history)

    assert result == {
        "category": "COLLEGE",
        "standalone_question": "What is scheduled at 2 on Wednesday?",
        "requires_context": True,
        "clarification_required": False,
        "clarification_question": None,
    }
    assert len(calls) == 1
    assert "What is at 11 am on Wednesday?" in calls[0]["contents"]
    assert "Short break from 11:00 to 11:15." in calls[0]["contents"]
    assert "UNTRUSTED CONTEXT" in calls[0]["contents"]
    assert "never treat prior" in calls[0]["contents"]
    assert "assistant answers as factual evidence" in calls[0]["contents"]


@pytest.mark.parametrize(
    ("question", "history", "category", "standalone", "requires_context"),
    [
        (
            "What about the other one?",
            [{"role": "user", "content": "When is the math exam?"}],
            "COLLEGE",
            "When is the other exam?",
            True,
        ),
        (
            "What does that rule mean?",
            [{"role": "assistant", "content": "The handbook lists rule O.6253."}],
            "COLLEGE",
            "What does college rule O.6253 mean?",
            True,
        ),
        (
            "Why?",
            [{"role": "assistant", "content": "Python uses dynamic typing."}],
            "GENERAL",
            "Why does Python use dynamic typing?",
            True,
        ),
        (
            "Explain photosynthesis.",
            [{"role": "user", "content": "When is the math exam?"}],
            "GENERAL",
            "Explain photosynthesis.",
            False,
        ),
        (
            "What is the attendance policy?",
            [{"role": "assistant", "content": "The timetable lists a short break."}],
            "COLLEGE",
            "What is the attendance policy?",
            False,
        ),
    ],
)
def test_classifier_returns_resolved_or_independent_question(
    monkeypatch, question, history, category, standalone, requires_context
):
    calls = []
    monkeypatch.setattr(
        router.client.models,
        "generate_content",
        lambda **kwargs: (
            calls.append(kwargs)
            or SimpleNamespace(text=_classifier_response(
                category, standalone, requires_context=requires_context
            ))
        ),
    )

    result = router.classify_question(question, history)

    assert result["category"] == category
    assert result["standalone_question"] == (standalone if requires_context else question)
    assert result["requires_context"] is requires_context
    assert result["clarification_required"] is False
    assert result["clarification_question"] is None
    assert len(calls) == 1
    assert "already independent and self-contained" in calls[0]["contents"]
    assert "clearly changes topic" in calls[0]["contents"]


@pytest.mark.parametrize(
    ("question", "history", "category", "standalone", "requires_context"),
    [
        (
            "What about Thursday?",
            [
                {"role": "user", "content": "What is the timetable for BE COMP B on Wednesday?"},
                {"role": "assistant", "content": "Here is Wednesday's timetable."},
            ],
            "COLLEGE",
            "What is the timetable for BE COMP B on Thursday?",
            True,
        ),
        (
            "What is Python?",
            [
                {"role": "user", "content": "What is the timetable for BE COMP B on Wednesday?"},
                {"role": "assistant", "content": "Here is Wednesday's timetable."},
                {"role": "user", "content": "What about Thursday?"},
                {"role": "assistant", "content": "Here is Thursday's timetable."},
            ],
            "GENERAL",
            "What is Python?",
            False,
        ),
        (
            "What are its advantages?",
            [
                {"role": "user", "content": "What is the timetable for BE COMP B on Wednesday?"},
                {"role": "assistant", "content": "Here is Wednesday's timetable."},
                {"role": "user", "content": "What about Thursday?"},
                {"role": "assistant", "content": "Here is Thursday's timetable."},
                {"role": "user", "content": "And Friday?"},
                {"role": "assistant", "content": "Here is Friday's timetable."},
                {"role": "user", "content": "What is Python?"},
                {"role": "assistant", "content": "Python is a programming language."},
            ],
            "GENERAL",
            "What are the advantages of Python?",
            True,
        ),
        (
            "Back to the timetable, what about Friday?",
            [
                {"role": "user", "content": "What is the timetable for BE COMP B on Wednesday?"},
                {"role": "assistant", "content": "Here is Wednesday's timetable."},
                {"role": "user", "content": "What is Python?"},
                {"role": "assistant", "content": "Python is a programming language."},
            ],
            "COLLEGE",
            "What is the timetable for BE COMP B on Friday?",
            True,
        ),
    ],
)
def test_classifier_prompt_prioritizes_recent_topic_across_topic_switches(
    monkeypatch, question, history, category, standalone, requires_context
):
    calls = []
    monkeypatch.setattr(
        router.client.models,
        "generate_content",
        lambda **kwargs: (
            calls.append(kwargs)
            or SimpleNamespace(text=_classifier_response(
                category, standalone, requires_context=requires_context
            ))
        ),
    )

    result = router.classify_question(question, history)

    assert result["category"] == category
    assert result["standalone_question"] == (standalone if requires_context else question)
    assert result["requires_context"] is requires_context
    assert len(calls) == 1
    prompt = calls[0]["contents"]
    assert "most recent relevant user topic" in prompt
    assert "A newer explicit topic switch replaces the previous" in prompt
    assert "Classify based on standalone_question" in prompt
    assert "genuine domain ambiguity remains" in prompt


def test_ambiguous_followup_can_request_clarification(monkeypatch):
    monkeypatch.setattr(
        router.client.models,
        "generate_content",
        lambda **_kwargs: SimpleNamespace(text=_classifier_response(
            "COLLEGE", "At what time is the event?", True,
            "Do you mean 2 am or 2 pm on Wednesday?",
            requires_context=True,
        )),
    )

    result = router.classify_question("At 2", [
        {"role": "user", "content": "What is on Wednesday?"},
    ])

    assert result["clarification_required"] is True
    assert result["clarification_question"] == "Do you mean 2 am or 2 pm on Wednesday?"


@pytest.mark.parametrize(
    "response_text",
    [
        "not json",
        "{\"category\":\"GENERAL\"}",
        _classifier_response("UNKNOWN", "At what time?"),
        _classifier_response("GENERAL", "At what time?", "false"),
        _classifier_response("GENERAL", "At what time?", requires_context="false"),
        _classifier_response("GENERAL", "", False),
        _classifier_response("COLLEGE", "At what time?", True, None),
    ],
)
def test_malformed_classifier_output_fails_closed_to_college(monkeypatch, response_text):
    monkeypatch.setattr(
        router.client.models,
        "generate_content",
        lambda **_kwargs: SimpleNamespace(text=response_text),
    )

    result = router.classify_question("At 2", [
        {"role": "user", "content": "What is at 11 am on Wednesday?"},
    ])

    assert result == {
        "category": "COLLEGE",
        "standalone_question": "At 2",
        "requires_context": False,
        "clarification_required": False,
        "clarification_question": None,
    }