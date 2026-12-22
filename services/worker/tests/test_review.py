"""The review agent (week 4): a model reads the coverage assessment after the code checks.

Its "coverage" problems send the claim back to the coverage agent once; its other
problems, and a review that failed, are shown to the handler. It never blocks a claim.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from test_workflow import Run
from workflow_helpers import COVERED, claim, intake_answer

from claims_worker.agents.fake import ScriptedChatModel


def reviewed_run(answers: list[Any], reviews: list[Any], database_url: str) -> Run:
    run = Run(answers, database_url)
    run.ctx = replace(run.ctx, review_model=ScriptedChatModel(answers=reviews))
    return run


def problems(run: Run) -> list[dict[str, str]]:
    result: list[dict[str, str]] = run.state["review"]["problems"]
    return result


def test_a_clean_review_adds_nothing(wordings_loaded: str) -> None:
    run = reviewed_run([intake_answer(), COVERED], [{"problems": []}], wordings_loaded)
    assert run.go(claim()) == {"type": "approval", "role": "handler"}
    assert problems(run) == []
    assert "review" in run.state["prompt_versions"]


def test_a_coverage_problem_gets_one_recheck(wordings_loaded: str) -> None:
    doubt = {"source": "coverage", "text": "L4 removed, but 6.1 is about undamaged panels only."}
    run = reviewed_run(
        [intake_answer(), COVERED, COVERED],  # the recheck answers the same
        [{"problems": [doubt]}, {"problems": [doubt]}],
        wordings_loaded,
    )
    assert run.go(claim()) is not None
    assert run.steps.count("coverage_recheck") == 1  # at most once, even if still in doubt
    assert problems(run) == [doubt]  # the handler sees what is still open


def test_other_problems_go_to_the_handler_without_a_recheck(wordings_loaded: str) -> None:
    note = {"source": "other", "text": "The description mentions the front, the estimate the rear."}
    run = reviewed_run([intake_answer(), COVERED], [{"problems": [note]}], wordings_loaded)
    run.go(claim())
    assert "coverage_recheck" not in run.steps
    assert problems(run) == [note]


def test_a_failed_review_never_blocks_the_claim(wordings_loaded: str) -> None:
    down = ConnectionError("model unavailable")
    run = reviewed_run([intake_answer(), COVERED], [down, down], wordings_loaded)
    assert run.go(claim()) == {"type": "approval", "role": "handler"}
    assert problems(run)[0]["source"] == "open_point"
    assert problems(run)[0]["text"].startswith("Not reviewed by the model")
