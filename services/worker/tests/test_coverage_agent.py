"""The coverage agent with a scripted model: no network, same result every run."""

from datetime import date
from decimal import Decimal

from claims_worker.agents.coverage import (
    ClaimFacts,
    CoverageResult,
    assess_coverage,
    build_claim_message,
    check_result,
)
from claims_worker.agents.fake import ScriptedChatModel
from claims_worker.agents.prompts import Prompt, load_prompt
from claims_worker.retrieval.search import SearchHit
from claims_worker.rules.payout import EstimateLine

CLAUSES = [
    SearchHit(
        "4.2",
        "Collision while parked",
        "cover",
        "We pay for damage to your car caused by another vehicle while your car is parked.",
        0.03,
        "meaning #1",
    ),
    SearchHit(
        "6.1",
        "Wear and earlier damage",
        "exclusion",
        "We do not pay for cosmetic work, such as polishing, on panels that the incident "
        "did not damage.",
        0.02,
        "linked from 4.2",
    ),
]
CLAIM = ClaimFacts(
    description="Someone hit my parked car.",
    incident_date=date(2026, 11, 14),
    wording_version="COMP-2026",
    lines=(
        EstimateLine("L1", "Replace rear bumper", Decimal("661.16"), Decimal("138.84")),
        EstimateLine("L4", "Polish front left door", Decimal("198.35"), Decimal("41.65")),
    ),
    documents=("police_report",),
)
GOOD = {
    "answer": "covered",
    "removed_items": [{"line_id": "L4", "clause_id": "6.1", "reason": "Door not damaged"}],
    "citations": [
        {"clause_id": "4.2", "quote": "damage to your car caused by another vehicle"},
        {"clause_id": "6.1", "quote": "cosmetic work, such as polishing, on panels"},
    ],
    "missing_information": [],
    "explanation": "Parked car damage is covered; polishing an undamaged door is not.",
}


def with_quote(quote: str) -> dict[str, object]:
    return {**GOOD, "citations": [{"clause_id": "4.2", "quote": quote}]}


def test_good_answer_passes_first_time() -> None:
    model = ScriptedChatModel(answers=[GOOD])
    assessment = assess_coverage(model, CLAIM, CLAUSES)
    assert assessment.passed_checks and assessment.attempts == 1
    assert assessment.result.answer == "covered"
    assert [i.line_id for i in assessment.result.removed_items] == ["L4"]
    assert len(model.calls) == 1


def test_invented_quote_gets_one_retry_with_the_problem() -> None:
    model = ScriptedChatModel(answers=[with_quote("we always pay for every kind of damage"), GOOD])
    assessment = assess_coverage(model, CLAIM, CLAUSES)
    assert assessment.passed_checks and assessment.attempts == 2
    retry = model.calls[1][-1].content
    assert "Quote from 4.2 is not copied exactly" in str(retry)


def test_two_failures_become_unclear_for_a_handler() -> None:
    bad = with_quote("we always pay for every kind of damage")
    assessment = assess_coverage(ScriptedChatModel(answers=[bad, bad]), CLAIM, CLAUSES)
    assert not assessment.passed_checks
    assert assessment.result.answer == "unclear"
    assert "Handler review: checks failed" in assessment.result.missing_information


def test_the_model_never_sees_amounts() -> None:
    message = build_claim_message(CLAIM, CLAUSES)
    assert "L4: Polish front left door" in message
    assert "198.35" not in message and "41.65" not in message
    assert "Documents received: police_report" in message


def test_prompt_version_is_a_short_stable_hash() -> None:
    assert Prompt("a").version == Prompt("a").version != Prompt("b").version
    assert len(load_prompt("coverage").version) == 12


def check(**changes: object) -> list[str]:
    return check_result(CoverageResult.model_validate({**GOOD, **changes}), CLAUSES, CLAIM.lines)


def test_quote_rules() -> None:
    assert check() == []
    # Case, spacing and a final full stop do not matter; the words do.
    assert check(citations=[{"clause_id": "4.2", "quote": "DAMAGE to your  car caused by."}]) == []
    assert "fewer than 6 words" in check(citations=[{"clause_id": "4.2", "quote": "your car"}])[0]
    assert "not one of the given" in check(citations=[{"clause_id": "9.9", "quote": "x " * 8}])[0]


def test_line_and_answer_rules() -> None:
    unknown_line = [{"line_id": "L9", "clause_id": "6.1", "reason": "?"}]
    assert "not on the estimate" in check(removed_items=unknown_line)[0]
    other_clause = [{"line_id": "L4", "clause_id": "6.3", "reason": "?"}]
    assert "which was not given" in check(removed_items=other_clause)[0]
    assert "at least one citation" in check(citations=[])[0]
    assert "pays nothing" in check(answer="not_covered")[0]
    assert "longer than 800" in check(explanation="x" * 801)[0]
    assert check(answer="unclear", citations=[], removed_items=[]) == []
