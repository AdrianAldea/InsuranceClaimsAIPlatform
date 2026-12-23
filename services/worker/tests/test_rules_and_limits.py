"""The exact edges of the business rules: "more than 30 days", "0.5 or more", "above 5,000".

A review of the tests changed these rules one by one (> to >=, a rule switched off) and no
test failed. Each test here stands on both sides of one edge.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from langgraph.types import Command
from workflow_helpers import COVERED, Run, claim, intake_answer, lines, new_claim

from claims_worker import runner
from claims_worker.agents.intake import IntakeFacts, missing_items
from claims_worker.rules.fraud import score_claim
from claims_worker.workflow import nodes

# --- fraud score ------------------------------------------------------------------------


def score(**changes: Any) -> float:
    """A harmless claim (score 0) with one thing changed."""
    facts: dict[str, Any] = {
        "incident_date": date(2026, 11, 1),
        "reported_on": date(2026, 11, 2),
        "amount_claimed": Decimal("1000"),
        "estimate_total": Decimal("1000"),
        "policy": {"termStart": "2026-03-01"},
        "history": {"claimsInLast24Months": 0},
    }
    return score_claim(**{**facts, **changes}).score


def test_each_fraud_rule_at_its_edge() -> None:
    assert score() == 0
    assert score(history={"claimsInLast24Months": 1}) == 0
    assert score(history={"claimsInLast24Months": 2}) == 0.3
    assert score(policy={"termStart": "2026-10-01"}) == 0  # 31 days
    assert score(policy={"termStart": "2026-10-02"}) == 0.25  # 30 days
    assert score(reported_on=date(2026, 12, 1)) == 0  # 30 days late
    assert score(reported_on=date(2026, 12, 2)) == 0.15  # 31 days late
    assert score(amount_claimed=Decimal("1200")) == 0  # exactly 20% above
    assert score(amount_claimed=Decimal("1200.01")) == 0.2


def test_the_specialist_sees_a_score_of_exactly_one_half() -> None:
    assert nodes.who_decides(claim(fraud={"score": 0.49})) == "decision"
    assert nodes.who_decides(claim(fraud={"score": 0.5})) == "specialist_review"


def test_a_failed_fraud_check_shows_no_score_and_does_not_stop_the_claim(
    wordings_loaded: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = Run([intake_answer(), COVERED], wordings_loaded)

    def broken(policy_number: str) -> dict[str, Any]:
        raise ConnectionError("policy service away")

    monkeypatch.setattr(run.ctx.policy, "get_claim_history", broken)
    assert run.go(claim()) == {"type": "approval", "role": "handler"}
    assert run.state["fraud"]["score"] is None
    # The handler reads what it means; the technical error stays in the worker's log.
    assert run.state["fraud"]["reasons"] == ["The fraud check did not run, so there is no score."]
    assert {"source": "fraud", "text": "No fraud score"} in run.state["review"]["problems"]


# --- amounts ----------------------------------------------------------------------------


def test_exactly_5000_is_still_the_handlers() -> None:
    def role(amount: str) -> str:
        return str(nodes.route_decision(claim(payout={"amount": amount}))["decided_by_role"])

    assert role("5000.00") == "handler"
    assert role("5000.01") == "team_lead"


def test_a_payout_above_the_amount_claimed_is_an_open_point(wordings_loaded: str) -> None:
    run = Run([intake_answer(), COVERED], wordings_loaded)
    run.go(claim(amount_claimed="1399.99"))  # the estimate gives a payout of 1400.00
    texts = [p["text"] for p in run.state["review"]["problems"]]
    assert texts == ["Payout is above the amount claimed"]


def test_the_person_is_told_about_a_late_report(wordings_loaded: str) -> None:
    def open_points(reported_on: str) -> list[str]:
        run = Run([intake_answer(), COVERED], wordings_loaded)
        run.go(claim(reported_on=reported_on))
        assert run.state["payout"]["amount"] == "1400.00"  # the proposal stays
        return [p["text"] for p in run.state["review"]["problems"]]

    assert open_points("2026-12-14") == []  # 30 days
    assert open_points("2026-12-15") == [
        "Reported 31 days after the incident. Clause 8.1 asks for 30 days and does not say what "
        "happens after that: decide if this claim can still be paid."
    ]


def test_a_late_report_is_also_told_when_documents_are_missing(wordings_loaded: str) -> None:
    run = Run([intake_answer()] * 3, wordings_loaded)
    run.go(claim(reported_on="2026-12-15", documents=["repair_estimate"]))
    for _ in range(nodes.MAX_QUESTIONS):
        run.go(Command(resume={"text": "I have no police report."}))
    missing, late = [p["text"] for p in run.state["review"]["problems"]]
    assert missing == "Still missing after 2 questions: police_report"
    assert late.startswith("Reported 31 days after the incident.")


# --- documents and answers --------------------------------------------------------------


@pytest.mark.parametrize("wording", ["COMP-2025", "COMP-2026"])
def test_theft_needs_a_police_report_in_both_wordings(wording: str) -> None:
    facts = IntakeFacts.model_validate(intake_answer("theft", None))
    assert missing_items(facts, wording, [], 1) == ["police_report"]
    assert missing_items(facts, wording, ["police_report"], 1) == []


def test_a_new_estimate_in_an_answer_replaces_the_old_one(wordings_loaded: str) -> None:
    run = Run([intake_answer(), intake_answer(), COVERED], wordings_loaded)
    assert run.go(claim(estimate=[])) == {"type": "question", "missing": ["repair_estimate"]}
    new = lines(
        [
            {"id": "L1", "description": "Rear bumper", "net": "900.00", "vat": "0"},
            {"id": "L4", "description": "Polish door", "net": "100.00", "vat": "0"},
        ]
    )
    run.go(Command(resume={"text": "Here it is.", "estimate": new}))
    assert run.state["payout"]["amount"] == "700.00"  # 900 - 200 excess, L4 not covered


# --- the job queue ----------------------------------------------------------------------


def test_a_job_is_taken_over_only_after_its_10_minutes(
    api: TestClient, wordings_loaded: str
) -> None:
    new_claim(api)
    with psycopg.connect(wordings_loaded) as conn:
        assert runner.take_job(conn) is not None
        assert runner.take_job(conn) is None  # running, and its worker may still be alive
        conn.execute("UPDATE claim_job SET locked_at = now() - interval '9 minutes'")
        assert runner.take_job(conn) is None
        conn.execute("UPDATE claim_job SET locked_at = now() - interval '11 minutes'")
        again = runner.take_job(conn)
        assert again is not None and again.attempts == 2


def test_two_jobs_of_one_claim_never_run_at_the_same_time(
    api: TestClient, wordings_loaded: str
) -> None:
    first, second = new_claim(api), new_claim(api)
    with psycopg.connect(wordings_loaded) as conn:
        conn.execute("UPDATE claim_job SET run_after = now() + interval '1 hour'")
        conn.execute("UPDATE claim_job SET run_after = now() WHERE claim_id = %s", (first,))
        conn.execute(
            "INSERT INTO claim_job (claim_id, kind, payload) VALUES (%s, 'continue', '{}')",
            (first,),
        )
        job = runner.take_job(conn)
        assert job is not None and job.kind == "start"
        assert runner.take_job(conn) is None  # the second job of this claim waits its turn
        runner.finish_job(conn, job, None)
        after = runner.take_job(conn)
        assert after is not None and (after.claim_id, after.kind) == (first, "continue")
        conn.execute("UPDATE claim_job SET run_after = now() WHERE claim_id = %s", (second,))
        other = runner.take_job(conn)  # another claim does not wait
        assert other is not None and other.claim_id == second
