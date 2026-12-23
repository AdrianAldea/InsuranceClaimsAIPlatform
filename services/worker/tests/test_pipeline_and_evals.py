"""The straight-line assessment and the eval runner, with the policy service faked."""

import asyncio
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg
import pytest

from claims_worker import pipeline, policy_client
from claims_worker.agents.fake import ScriptedChatModel
from claims_worker.evals import compare, load_claims
from claims_worker.llm import HashingEmbeddings
from claims_worker.retrieval.loader import load_wording
from claims_worker.retrieval.wordings import parse_wording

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
            {
                "answer": "covered",
                "removed_items": [{"line_id": "L4", "clause_id": "6.1", "reason": "Not damaged"}],
                "citations": [
                    {"clause_id": "4.2", "quote": "you must send us a police report"},
                    {"clause_id": "6.1", "quote": "cosmetic work, such as polishing, on panels"},
                ],
                "missing_information": [],
                "explanation": "Covered under 4.2; polishing excluded by 6.1.",
            }
        ]
    )
    result = asyncio.run(
        pipeline.assess_claim(
            conn, model, embedder, embedder.model_id, claim.policy_number, claim.facts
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
            conn, model, HashingEmbeddings(), "x", claim.policy_number, claim.facts
        )
    )
    assert result.policy_status == "cancelled" and result.coverage is None
