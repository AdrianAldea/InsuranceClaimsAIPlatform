"""The straight-line assessment and the eval runner, with the policy service faked."""

import asyncio
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg
import pytest
from workflow_helpers import intake_answer

from claims_worker import pipeline, policy_client
from claims_worker.agents.fake import ScriptedChatModel
from claims_worker.evals import compare, load_claims
from claims_worker.llm import HashingEmbeddings
from claims_worker.policy_service import InMemoryPolicyService
from claims_worker.retrieval.loader import load_wording
from claims_worker.retrieval.wordings import parse_wording
from claims_worker.rules.cover_types import payout_terms
from claims_worker.rules.fraud import FraudFacts, FraudModel
from claims_worker.rules.payout import calculate_payout

REPO = Path(__file__).resolve().parents[3]


def test_claims_have_expected_results_and_drafts_are_marked() -> None:
    claims, _todo = load_claims(REPO / "evals" / "claims")
    checked = [c.id for c in claims if not c.draft]
    assert checked[:5] == ["C01", "C02", "C03", "C04", "C05"]
    assert "C06" in {c.id for c in claims if c.draft}  # written by Claude, not checked yet
    c01 = claims[0]
    assert sum((line.payable for line in c01.facts.lines), Decimal(0)) == Decimal("1840.00")


@pytest.fixture
def fake_policy_service(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    policy: dict[str, Any] = {"status": "active", "wordingVersion": "COMP-2026"}

    async def get_policy(*_: object) -> dict[str, Any]:
        return policy

    async def get_limits(*_: object) -> dict[str, str]:
        return {"coverLimit": "15000.00", "excess": "200.00"}

    monkeypatch.setattr(policy_client, "get_policy", get_policy)
    monkeypatch.setattr(policy_client, "get_limits", get_limits)
    return policy


def test_c01_end_to_end(conn: psycopg.Connection, fake_policy_service: dict[str, Any]) -> None:
    embedder = HashingEmbeddings()
    conn.execute("DELETE FROM policy_wording")
    load_wording(
        conn,
        parse_wording(REPO / "data/policies/comprehensive-2026.md"),
        embedder,
        embedder.model_id,
    )
    claim = load_claims(REPO / "evals" / "claims")[0][0]
    model = ScriptedChatModel(
        answers=[
            intake_answer(),
            {
                "answer": "covered",
                "cover_type": "parked",
                "removed_items": [{"line_id": "L4", "clause_id": "6.1", "reason": "Not damaged"}],
                "citations": [
                    {"clause_id": "4.2", "quote": "you must send us a police report"},
                    {"clause_id": "6.1", "quote": "cosmetic work, such as polishing, on panels"},
                ],
                "missing_information": [],
                "explanation": "Covered under 4.2; polishing excluded by 6.1.",
            },
        ]
    )
    result = asyncio.run(
        pipeline.assess_claim(
            conn, model, embedder, embedder.model_id, claim.policy_number, "CUS-001", claim.facts
        )
    )
    assert result.payout is not None and result.payout.amount == Decimal("1400.00")
    assert compare(claim.expected, result) == []


def test_inactive_policy_skips_the_model(
    conn: psycopg.Connection, fake_policy_service: dict[str, Any]
) -> None:
    fake_policy_service["status"] = "cancelled"
    claim = load_claims(REPO / "evals" / "claims")[0][0]
    model = ScriptedChatModel(answers=[])  # would fail if called
    result = asyncio.run(
        pipeline.assess_claim(
            conn, model, HashingEmbeddings(), "x", claim.policy_number, "CUS-001", claim.facts
        )
    )
    assert result.policy_status == "cancelled" and result.coverage is None


def test_the_customer_is_asked_before_the_coverage_model(
    conn: psycopg.Connection, fake_policy_service: dict[str, Any]
) -> None:
    """The eval follows the app: a missing document is found by the checklist, in code."""
    claim = next(c for c in load_claims(REPO / "evals" / "claims")[0] if c.id == "C02")
    model = ScriptedChatModel(answers=[intake_answer()])  # no coverage answer: not asked
    result = asyncio.run(
        pipeline.assess_claim(
            conn, model, HashingEmbeddings(), "x", claim.policy_number, "CUS-001", claim.facts
        )
    )
    assert result.missing == ("police_report",)
    assert compare(claim.expected, result) == []
    # Asking for something the claim does not need is a wrong result.
    assert compare({**claim.expected, "missing": []}, result) == ["asked for ['police_report']"]


@pytest.mark.parametrize("folder", ["claims", "hidden"])
def test_every_expected_result_follows_the_payout_rules(folder: str) -> None:
    """A mistake in an expected amount would send the prompt work in the wrong direction, so
    the amounts are calculated a second time from the policy data."""
    service = InMemoryPolicyService()
    for claim in load_claims(REPO / "evals" / folder)[0]:
        facts, expected = claim.facts, claim.expected
        policy = service.get_policy(claim.policy_number, facts.incident_date)
        assert policy["wordingVersion"] == expected["wording_version"], claim.id
        assert policy["status"] == expected.get("policy_status", "active"), claim.id
        assert (expected["answer"] == "covered") == ("cover_type" in expected), claim.id
        if expected["answer"] == "unclear":
            assert expected["payout"] is None, claim.id
            continue
        terms = payout_terms(
            expected.get("cover_type"),
            expected["wording_version"],
            service.get_limits(claim.policy_number, facts.incident_date),
        )
        payout = calculate_payout(
            facts.lines,
            expected["removed_lines"],
            limit=terms.limit,
            excess=terms.excess,
            covered=expected["answer"] == "covered",
        )
        assert str(payout.amount) == expected["payout"], claim.id


def test_the_test_set_has_the_groups_of_the_plan() -> None:
    main, todo = load_claims(REPO / "evals" / "claims")
    assert todo == []
    assert Counter(claim.group for claim in main) == {
        "simple": 20, "limits": 15, "missing": 10, "fraud": 10, "attack": 5,
    }  # fmt: skip
    hidden, _ = load_claims(REPO / "evals" / "hidden")
    assert len(hidden) == 15
    assert len({claim.id for claim in [*main, *hidden]}) == 75
    # The hidden claims must be new: nothing copied from the ones the prompts are tuned on.
    assert not {c.facts.description for c in main} & {c.facts.description for c in hidden}


def test_every_quoted_clause_number_exists_in_that_wording() -> None:
    for folder in ("claims", "hidden"):
        for claim in load_claims(REPO / "evals" / folder)[0]:
            year = claim.expected["wording_version"].removeprefix("COMP-")
            wording = parse_wording(REPO / f"data/policies/comprehensive-{year}.md")
            numbers = {clause.clause_no for clause in wording.clauses}
            assert set(claim.expected["must_cite"]) <= numbers, claim.id


@pytest.mark.parametrize("folder", ["claims", "hidden"])
def test_the_fraud_model_refers_the_claims_that_the_test_set_expects(folder: str) -> None:
    """No language model is needed: the kind of damage comes from the expected cover type."""
    service, model = InMemoryPolicyService(), FraudModel.load()
    kinds = {"parked": "parked_damage", "weather": "hail_storm_flood", "theft_of_parts": "theft"}
    for claim in load_claims(REPO / "evals" / folder)[0]:
        if "refer_to_specialist" not in claim.expected:
            continue
        facts = claim.facts
        policy = service.get_policy(claim.policy_number, facts.incident_date)
        total = sum((line.payable for line in facts.lines), Decimal(0))
        cover_type = claim.expected.get("cover_type", "collision")
        result = model.score(
            FraudFacts(
                incident_date=facts.incident_date,
                reported_on=facts.reported_on or facts.incident_date,
                amount_claimed=claim.amount_claimed or total,
                estimate_total=total,
                earlier_claims=service.get_claim_history(claim.policy_number)[
                    "claimsInLast24Months"
                ],
                policy_start=date.fromisoformat(policy["policyStart"]),
                incident_type=kinds.get(cover_type, cover_type),
            )
        )
        referred = result.score >= result.threshold
        assert referred == claim.expected["refer_to_specialist"], (claim.id, result)
        assert result.reasons or not referred, claim.id
