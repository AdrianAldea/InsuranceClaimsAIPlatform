"""The review agent: a model reads the coverage assessment after the code checks.

The model reads the claim without seeing the answer, and ``find_problems`` compares the two.
A problem sends the claim back to the coverage agent once. What is still open then, and a
review that failed, is shown to the handler. It never blocks a claim.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from workflow_helpers import COVERED, claim, intake_answer, problems, review_answer, reviewed_run

from claims_worker.agents.coverage import ClaimFacts
from claims_worker.agents.fake import ScriptedChatModel
from claims_worker.agents.review import (
    MAX_LINES,
    ReviewResult,
    about_the_answer,
    find_problems,
    review_assessment,
)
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


def test_an_unclear_answer_is_not_reviewed(wordings_loaded: str) -> None:
    """A person decides it in any case, and nothing is paid or refused yet."""
    unclear = {**COVERED, "answer": "unclear", "cover_type": "none", "removed_items": []}
    unclear["missing_information"] = ["What hit the car"]
    run = reviewed_run([intake_answer(), unclear], [], wordings_loaded)
    assert run.go(claim()) == {"type": "approval", "role": "handler"}
    assert problems(run) == [{"source": "open_point", "text": "Coverage unclear: What hit the car"}]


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
    return find_problems(result, FACTS, {**COVERED, **(coverage or {})})


def invented(sentence: str, verdict: str, evidence: str) -> bool:
    check = {"number": 1, "evidence": evidence, "verdict": verdict}
    return bool(found({"explanation": sentence}, statements=[check]))


@pytest.mark.parametrize(
    ("sentence", "verdict", "evidence"),
    [
        ("The driver left.", "in_claim", "drove off"),
        ("The driver left.", "in_claim", "Someone hit my parked car and drove off"),  # a word less
        ("The police report was sent.", "in_claim", "Documents received: police_report"),
        ("It happened on 14 November.", "in_claim", "incident date: 2026-11-14"),
        ("The parked car was hit.", "in_claim", "The parked car was hit."),  # copied itself
        ("Clause 4.2 covers this.", "not_in_claim", "nothing"),  # about the policy
        ("Both lines are needed after the hit.", "not_in_claim", "nothing"),  # about the repair
    ],
)
def test_a_statement_that_the_claim_supports(sentence: str, verdict: str, evidence: str) -> None:
    assert not invented(sentence, verdict, evidence)


def test_a_statement_that_nobody_made_is_a_problem() -> None:
    assert invented("The car was in a race.", "not_in_claim", "nothing")
    assert invented("The car was in a race.", "in_claim", "I was in a race")  # made up as well


def test_a_number_that_does_not_exist_is_ignored() -> None:
    assert not found(statements=[{"number": 9, "evidence": "nothing", "verdict": "not_in_claim"}])


def test_an_explanation_that_says_the_opposite() -> None:
    assert found(explanation_says="not_covered") == [
        "The answer is “covered”, but the explanation reads as “not covered”."
    ]


@pytest.mark.parametrize(
    ("explanation", "left"),
    [
        # From test claims: the model read both as "not covered".
        (
            "Clause 4.2 covers the bumper. The door was not damaged, so polishing it is excluded "
            "by clause 6.1.",
            ["Clause 4.2 covers the bumper."],
        ),
        ("The door is excluded.", ["The door is excluded."]),  # never an empty explanation
        (
            "Damage by an unknown driver is never paid.",
            ["Damage by an unknown driver is never paid."],
        ),
    ],
)
def test_a_sentence_about_an_unpaid_line_says_nothing_about_the_claim(
    explanation: str, left: list[str]
) -> None:
    assert about_the_answer(FACTS, {**COVERED, "explanation": explanation}) == left


def test_a_clause_about_something_else() -> None:
    [text] = found(clause="none", clause_check="Hail fell on the car.")
    assert text == "Clause 4.2 may not fit the incident: Hail fell on the car."
    assert found(clause="6.1")  # that one is only about the line that is not paid
    assert not found(clause="Clause [4.2]")


def test_a_paid_line_that_an_exclusion_describes() -> None:
    [text] = found({"removed_items": []})
    assert text.startswith("Line L4 is paid, but may be excluded")
    assert not found(lines=[KEEPS_BUMPER])


def test_the_model_does_not_see_what_it_checks() -> None:
    """It used to repeat the mistakes of the assessment. It also gets at most 30 lines, and the
    ones that are not paid are always among them."""
    lines = [EstimateLine(f"L{n}", f"Part {n}", Decimal(1), Decimal(0)) for n in range(1, 101)]
    removed = [{"line_id": "L99", "clause_id": "6.1", "reason": "Because I say so"}]
    explanation = "The driver left. Clause 4.2 covers this. The car stood in a race."
    model = ScriptedChatModel(answers=[review_answer(lines=[])])
    review_assessment(
        model,
        replace(FACTS, lines=tuple(lines)),
        {**COVERED, "removed_items": removed, "explanation": explanation},
    )
    message = str(model.calls[0][1].content)
    assert "Because I say so" not in message and '"covered"' not in message
    assert "L99: Part 99" in message and message.count(": Part ") == MAX_LINES
    assert "1. The driver left.\n2. The car stood in a race." in message  # nothing about policy
