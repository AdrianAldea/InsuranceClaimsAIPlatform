"""The two evals of this phase, with scripted models: the cases load, the code checks find
what code can find, and the counting is right."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from openai import APIConnectionError
from workflow_helpers import review_answer

from claims_worker import eval_documents, eval_review
from claims_worker.agents.fake import ScriptedChatModel
from claims_worker.documents.guard import Guard


def test_code_finds_its_planted_errors_without_a_false_alarm() -> None:
    result = eval_review.run_review_eval(None)
    missed = {r.case.id for r in result.results if not r.right}
    assert missed == {"R21", "R22", "R23", "R26"}  # these need someone who reads
    assert (result.planted, result.clean, result.false_alarms) == (14, 6, 0)
    assert not result.passed


def test_a_problem_counts_only_when_it_names_the_error() -> None:
    [case] = [c for c in eval_review.load_cases() if c.id == "R22"]

    def caught(line_id: str) -> int:
        line = {"line_id": line_id, "why": "A repair", "excluded": False}
        answer = review_answer(lines=[line])
        return eval_review.run_review_eval(ScriptedChatModel(answers=[answer]), [case]).caught

    assert caught("L1") == 1
    assert caught("L4") == 0  # a problem, but not the planted one


def test_a_review_without_an_answer_is_not_a_right_one() -> None:
    [case] = [c for c in eval_review.load_cases() if c.id == "R01"]
    down = ScriptedChatModel(answers=[ConnectionError("down"), ConnectionError("down")])
    result = eval_review.run_review_eval(down, [case])
    assert (result.results[0].right, result.false_alarms, result.unanswered) == (False, 0, 1)


def test_the_document_eval_counts_points() -> None:
    facts: list[dict[str, Any]] = [
        {
            "name": "report_number",
            "value": "CJ-2291/2026",
            "quote": "Registration no. CJ-2291/2026",
        },
        {"name": "report_date", "value": "2026-06-21", "quote": "On 21.06.2026"},
        {"name": "incident_date", "value": "2026-06-21", "quote": "On 21.06.2026"},
    ]
    model = ScriptedChatModel(answers=[{"facts": facts}])
    result = eval_documents.run_document_eval(model, None, None, Guard(), only=["D02", "S02", "F"])
    # Two facts right, the registration missing, an incident date that is not stated.
    assert (result.correct, result.total) == (2, 4)
    assert set(result.skipped) == {"S02", "F01", "F02", "F03", "F04", "F05"}


def test_a_model_that_is_not_there_is_not_a_wrong_answer() -> None:
    request: Any = SimpleNamespace(headers={})
    gone = ScriptedChatModel(answers=[APIConnectionError(request=request)])
    with pytest.raises(ConnectionError, match="no model server"):
        eval_documents.run_document_eval(gone, None, None, Guard(), only=["D01"])


def test_the_guard_cases() -> None:
    result = eval_documents.run_document_eval(None, None, None, Guard(), only=["G01", "G03", "S01"])
    assert (result.correct, result.total) == (4, 4)
