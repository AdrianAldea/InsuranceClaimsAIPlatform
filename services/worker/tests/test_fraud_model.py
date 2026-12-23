"""The trained fraud model in the worker: what it may use, its reasons, and who looks first."""

from dataclasses import fields, replace
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from workflow_helpers import COVERED, Run, claim, intake_answer

from claims_worker.policy_service import InMemoryPolicyService
from claims_worker.rules.fraud import FraudFacts, FraudModel, FraudScore
from claims_worker.workflow import nodes

MODEL = FraudModel.load()
ORDINARY = FraudFacts(
    incident_date=date(2026, 11, 14),
    reported_on=date(2026, 11, 16),
    amount_claimed=Decimal("1800.00"),
    estimate_total=Decimal("1800.00"),
    earlier_claims=0,
    policy_start=date(2025, 3, 1),
    incident_type="collision",
)


THREE_TIMES = Decimal(str(round(3 * MODEL.typical_cost["collision"], 2)))


def score(**changes: Any) -> FraudScore:
    """The ordinary claim with something changed."""
    return MODEL.score(replace(ORDINARY, **changes))


def test_an_ordinary_claim_has_a_low_score_and_no_reasons() -> None:
    result = score()
    assert result.score < result.threshold / 2
    assert result.reasons == ()


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"policy_start": date(2026, 11, 9)}, "incident 5 days after the policy started"),
        ({"earlier_claims": 3}, "3 claims in the last 24 months"),
        ({"reported_on": date(2026, 12, 29)}, "reported 45 days after the incident"),
        (
            {"amount_claimed": Decimal("2700.00")},
            "amount claimed is 50% above the repair estimate",
        ),
        (
            {"amount_claimed": THREE_TIMES, "estimate_total": THREE_TIMES},
            "repair estimate is 3.0 times the usual cost for this kind of damage",
        ),
        ({"photo_before_incident": True}, "a photo was taken before the incident date"),
        ({"photo_reused": True}, "a photo was already used in another claim"),
        (
            {"photo_mismatch": True},
            "the photos show no damage on a part that the estimate repairs",
        ),
    ],
)
def test_each_signal_raises_the_score_and_says_why(changes: dict[str, Any], reason: str) -> None:
    result = score(**changes)
    assert result.score > score().score
    assert result.reasons == (reason,)


def test_several_signals_send_the_claim_to_a_specialist_with_the_three_strongest_reasons() -> None:
    result = score(
        policy_start=date(2026, 11, 9),
        amount_claimed=Decimal("2700.00"),
        earlier_claims=3,
        reported_on=date(2026, 12, 29),
    )
    assert result.score >= result.threshold
    assert len(result.reasons) == 3
    assert result.reasons[0] == "amount claimed is 50% above the repair estimate"


def test_earlier_claims_alone_never_send_a_claim_to_the_specialist() -> None:
    # Someone unlucky, such as Elena with three claims in two years, is not a suspect.
    result = score(earlier_claims=5)
    assert result.score < result.threshold


def test_unknown_facts_add_nothing() -> None:
    unknown = replace(
        ORDINARY,
        policy_start=None,
        incident_type=None,
        estimate_total=Decimal(0),  # no estimate yet
    )
    parts = MODEL.contributions(unknown)
    for name in ("days_since_start", "cost_vs_typical", "claimed_above_estimate", "photo_reused"):
        assert parts[name] == 0


def test_the_model_knows_nothing_about_the_person() -> None:
    """The plan forbids name, age, gender, address, nationality, health and free text. A new
    fact must be added here on purpose."""
    assert {field.name for field in fields(FraudFacts)} == {
        "incident_date", "reported_on", "amount_claimed", "estimate_total", "earlier_claims",
        "policy_start", "incident_type", "photo_before_incident", "photo_reused",
        "photo_mismatch",
    }  # fmt: skip


def test_a_renewed_policy_is_not_a_new_policy() -> None:
    # Ana's second term started on 1 March 2026, but she has been insured since March 2025.
    policy = InMemoryPolicyService().get_policy("POL-2026-0042", date(2026, 3, 5))
    assert (policy["termStart"], policy["policyStart"]) == ("2026-03-01", "2025-03-01")


def run_with_model(url: str, **changes: Any) -> tuple[Run, dict[str, Any] | None]:
    run = Run([intake_answer(), COVERED], url)
    run.ctx = replace(run.ctx, fraud_model=MODEL)
    return run, run.go(claim(**changes))


def test_the_workflow_uses_the_model_and_records_its_version(wordings_loaded: str) -> None:
    run, pause = run_with_model(wordings_loaded)
    assert pause is not None and pause["type"] == "approval"
    fraud = run.state["fraud"]
    assert (fraud["threshold"], fraud["model_version"]) == (MODEL.threshold, MODEL.version)


def test_the_model_decides_from_its_own_threshold(wordings_loaded: str) -> None:
    run, pause = run_with_model(wordings_loaded, amount_claimed="2500.00", reported_on="2026-12-20")
    assert pause is not None and pause["type"] == "fraud_review"
    assert MODEL.threshold <= run.state["fraud"]["score"] < 0.5  # the rules' threshold


def test_photo_checks_reach_the_model(wordings_loaded: str) -> None:
    run, _ = run_with_model(wordings_loaded, document_checks={"signals": {"photo_reused": True}})
    assert "a photo was already used in another claim" in run.state["fraud"]["reasons"]


def test_who_decides_follows_the_threshold_saved_with_the_score() -> None:
    saved = {"score": 0.2, "threshold": 0.15}
    assert nodes.who_decides(claim(fraud=saved)) == "specialist_review"
    assert nodes.who_decides(claim(fraud={**saved, "threshold": 0.25})) == "decision"
