"""The review agent: a model reads the coverage assessment after the code checks.

The model answers questions, and ``find_problems`` compares the answers with the assessment.
"coverage" problems send the claim back to the coverage agent once; other problems, and a
review that failed, are shown to the handler. It never blocks a claim.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from workflow_helpers import COVERED, claim, intake_answer, problems, review_answer, reviewed_run

from claims_worker.agents.coverage import ClaimFacts
from claims_worker.agents.review import ReviewResult, find_problems
from claims_worker.rules.payout import EstimateLine

KEEPS_BUMPER = {"line_id": "L1", "why": "A new bumper is a repair", "excluded": False}


def test_a_clean_review_adds_nothing(wordings_loaded: str) -> None:
    run = reviewed_run([intake_answer(), COVERED], [review_answer()], wordings_loaded)
    assert run.go(claim()) == {"type": "approval", "role": "handler"}
    assert problems(run) == []
    assert "review" in run.state["prompt_versions"]


def test_a_coverage_problem_gets_one_recheck(wordings_loaded: str) -> None:
    doubt = review_answer(lines=[{"line_id": "L4", "why": "It was damaged", "excluded": False}])
    run = reviewed_run(
        [intake_answer(), COVERED, COVERED],  # the recheck answers the same
        [doubt, doubt],
        wordings_loaded,
    )
    assert run.go(claim()) is not None
    assert run.steps.count("coverage_recheck") == 1  # at most once, even if still in doubt
    # The handler sees what is still open.
    text = "Line L4 is not paid, but clause 6.1 may not fit: It was damaged"
    assert problems(run) == [{"source": "coverage", "text": text}]


def test_other_problems_go_to_the_handler_without_a_recheck(wordings_loaded: str) -> None:
    unrelated = review_answer(unrelated_lines=["L2"])
    run = reviewed_run([intake_answer(), COVERED], [unrelated], wordings_loaded)
    run.go(claim())
    assert "coverage_recheck" not in run.steps
    assert [p["source"] for p in problems(run)] == ["other"]


def test_a_failed_review_never_blocks_the_claim(wordings_loaded: str) -> None:
    down = ConnectionError("model unavailable")
    run = reviewed_run([intake_answer(), COVERED], [down, down], wordings_loaded)
    assert run.go(claim()) == {"type": "approval", "role": "handler"}
    assert problems(run)[0]["source"] == "open_point"
    assert problems(run)[0]["text"].startswith("Not reviewed by the model")


# --- from answers to problems, without a workflow ------------------------------------------

FACTS = ClaimFacts(
    description="Someone hit my parked car overnight and drove off.",
    incident_date=date(2026, 11, 14),
    wording_version="COMP-2026",
    lines=(
        EstimateLine("L1", "Replace rear bumper", Decimal("661.16"), Decimal("138.84")),
        EstimateLine("L4", "Polish front left door", Decimal("198.35"), Decimal("41.65")),
    ),
    documents=("police_report",),
    document_facts=("police report, incident date: 2026-11-14",),
)


def found(coverage: dict[str, Any] | None = None, **answers: Any) -> list[str]:
    result = ReviewResult.model_validate(review_answer(**answers))
    return [p.text for p in find_problems(result, FACTS, {**COVERED, **(coverage or {})})]


def invented(words: str, source: str) -> bool:
    fact = {"words": words, "source": source}
    return bool(found({"explanation": f"{words}. So it is covered."}, facts=[fact]))


@pytest.mark.parametrize(
    ("words", "source"),
    [
        ("The driver left", "drove off"),
        ("The driver left", "Someone hit my parked car and drove off"),  # a word is missing
        ("The police report was sent", "Documents received: police_report"),
        ("It happened on 14 November", "incident date: 2026-11-14"),
        ("Clause 4.2 covers this", ""),  # about a clause, not about what happened
    ],
)
def test_a_fact_with_a_source_in_the_claim_is_fine(words: str, source: str) -> None:
    assert not invented(words, source)


def test_a_fact_without_a_real_source_is_a_problem() -> None:
    assert invented("The car was in a race", "")
    assert invented("The car was in a race", "the car was in a race")  # the model made it up


def test_words_that_the_explanation_does_not_have_are_dropped() -> None:
    assert not found(facts=[{"words": "The car was stolen in Paris", "source": ""}])


def test_an_explanation_that_says_the_opposite() -> None:
    assert found(explanation_says="not_covered") == [
        "The answer is “covered”, but the explanation reads as “not covered”."
    ]


def test_a_clause_about_something_else() -> None:
    [text] = found(clause_fits=False, clause_check="It is about hail.")
    assert text == "Clause 4.2, 6.1 may not fit the incident: It is about hail."


def test_a_paid_line_that_an_exclusion_describes() -> None:
    [text] = found({"removed_items": []})
    assert text.startswith("Line L4 is paid, but an exclusion may apply")
    assert not found(lines=[KEEPS_BUMPER])


def test_an_unclear_answer_is_not_compared() -> None:
    """A person decides it anyway, and nothing is paid or removed yet."""
    assert not found(
        {"answer": "unclear", "removed_items": []}, clause_fits=False, unrelated_lines=["L1"]
    )
