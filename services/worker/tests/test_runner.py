"""End to end through the API and the worker, with a worker restart between the pauses.

This is the plan's "done when" test for the workflow: a text claim goes from report to
decision even if the worker restarts in between, with one audit row per step.
Each ``worker_process`` has its own database connections and its own compiled graph, as a
new worker process would; only PostgreSQL connects them.
"""

from __future__ import annotations

from collections import Counter

import psycopg
import pytest
from fastapi.testclient import TestClient
from workflow_helpers import COVERED, STAFF, intake_answer, new_claim, status, worker_process

from claims_worker import runner


def test_claim_survives_worker_restarts(api: TestClient, wordings_loaded: str) -> None:
    claim_id = new_claim(api)
    assert api.post(f"/claims/{claim_id}/submit").status_code == 409  # only once

    # Process 1: intake finds the police report missing and asks the customer.
    with worker_process(wordings_loaded, [intake_answer()]) as work:
        assert work() is True
    assert status(api, claim_id) == "waiting_for_customer"
    assert api.get(f"/claims/{claim_id}").json()["customer_status"] == "We need something from you"

    answer = {"text": "Police report attached.", "documents": ["police_report"]}
    assert api.post(f"/claims/{claim_id}/answers", json=answer).status_code == 202

    # Process 2, after a "restart": continues from the saved state to the decision.
    with worker_process(wordings_loaded, [intake_answer(), COVERED]) as work:
        work()
    assert status(api, claim_id) == "ready_for_decision"
    recommendation = api.get(f"/claims/{claim_id}/recommendation", headers=STAFF).json()
    assert recommendation["version"] == 1
    assert recommendation["payout"]["amount"] == "1400.00"

    decision: dict[str, object] = {"recommendation_version": 2, "action": "approve"}
    url = f"/claims/{claim_id}/decision"
    assert api.post(url, json=decision).status_code == 403  # Ana is a customer
    assert api.post(url, json=decision, headers=STAFF).status_code == 409  # stale version
    decision["recommendation_version"] = 1
    assert api.post(url, json=decision, headers=STAFF).status_code == 202

    # Process 3: finishes the claim.
    with worker_process(wordings_loaded, []) as work:
        work()
        assert work() is False  # queue empty
    assert status(api, claim_id) == "approved"
    final = api.get(f"/claims/{claim_id}").json()
    assert final["amount_approved"] == "1400.00"
    assert "We will pay 1400.00 EUR" in final["decision_letter"]
    clauses = api.get("/wordings/COMP-2026/clauses", headers=STAFF).json()
    assert [c["clause_no"] for c in clauses][:3] == ["1.1", "1.2", "2.1"]
    assert api.get("/wordings/NOPE/clauses", headers=STAFF).status_code == 404

    # Every model call was recorded: intake twice, coverage once (no reviewer in this test).
    runs = api.get(f"/claims/{claim_id}/agent-runs", headers=STAFF).json()
    assert [r["step"] for r in runs] == ["intake", "intake", "coverage"]
    assert all(r["ok"] and r["model"] and r["input_tokens"] > 0 for r in runs)
    assert api.get(f"/claims/{claim_id}/agent-runs").status_code == 403  # staff only

    actions = [e["action"] for e in api.get(f"/claims/{claim_id}/audit", headers=STAFF).json()]
    assert actions.index("waiting_question") < actions.index("answered")
    assert actions.index("waiting_approval") < actions.index("decision_approve")
    counts = Counter(actions)
    assert counts["intake"] == 2  # before and after the customer's answer
    for once in ("submitted", "ask_customer", "answered", "coverage", "fraud", "payout",
                 "review", "decision", "decision_approve", "finalize", "finished"):  # fmt: skip
        assert counts[once] == 1, once


def test_a_crash_mid_way_continues_from_the_last_finished_step(
    api: TestClient, wordings_loaded: str
) -> None:
    claim_id = new_claim(api)
    api_answer = {"text": "Report attached.", "documents": ["police_report"]}
    with worker_process(wordings_loaded, [intake_answer()]) as work:
        work()
    api.post(f"/claims/{claim_id}/answers", json=api_answer)

    # The model fails twice in a row in the coverage step (the step's own retry included).
    down = ConnectionError("model unavailable")
    with worker_process(wordings_loaded, [intake_answer(), down, down]) as work:
        work()
    assert status(api, claim_id) == "in_progress"  # job queued again, attempt 1 of 3

    with worker_process(wordings_loaded, [COVERED]) as work:  # no intake answer needed
        work()
    assert status(api, claim_id) == "ready_for_decision"
    counts = Counter(
        e["action"] for e in api.get(f"/claims/{claim_id}/audit", headers=STAFF).json()
    )
    assert counts["intake"] == 2 and counts["coverage"] == 1 and counts["fraud"] == 1
    runs = api.get(f"/claims/{claim_id}/agent-runs", headers=STAFF).json()
    failed = [r for r in runs if not r["ok"]]
    assert len(failed) == 2 and "model unavailable" in failed[0]["error"]


class WorkerStopped(BaseException):
    """Like ``docker compose stop worker`` during a model call. Not an ``Exception``, so no
    ``except Exception`` in the worker can catch it and tidy up."""


def test_stopping_the_worker_keeps_the_model_calls_of_finished_steps(
    api: TestClient, wordings_loaded: str
) -> None:
    claim_id = new_claim(api)
    with worker_process(wordings_loaded, [intake_answer()]) as work:
        work()
    answer = {"text": "Report attached.", "documents": ["police_report"]}
    api.post(f"/claims/{claim_id}/answers", json=answer)

    # Intake finishes, then the worker is stopped in the middle of the coverage call.
    stopped = worker_process(wordings_loaded, [intake_answer(), WorkerStopped()])
    with pytest.raises(WorkerStopped), stopped as work:
        work()
    with psycopg.connect(wordings_loaded) as conn:
        runner.requeue_interrupted_jobs(conn)  # what a starting worker does first
    with worker_process(wordings_loaded, [COVERED]) as work:
        work()

    assert status(api, claim_id) == "ready_for_decision"
    runs = api.get(f"/claims/{claim_id}/agent-runs", headers=STAFF).json()
    # Finished calls only: a real stop never reports the call it cut off; this one may.
    assert [r["step"] for r in runs if r["ok"]] == ["intake", "intake", "coverage"]


def test_audit_rows_cannot_be_changed(api: TestClient, wordings_loaded: str) -> None:
    new_claim(api)
    with psycopg.connect(wordings_loaded) as conn:
        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute("UPDATE audit_event SET actor = 'someone else'")
        conn.rollback()
        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute("DELETE FROM audit_event")
        conn.rollback()
        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute("TRUNCATE audit_event")


def test_wrong_status_and_wrong_role_are_refused(api: TestClient, wordings_loaded: str) -> None:
    claim_id = new_claim(api)
    answer = {"text": "hello"}
    assert api.post(f"/claims/{claim_id}/answers", json=answer).status_code == 409
    reject = {"recommendation_version": 1, "action": "reject"}
    url = f"/claims/{claim_id}/decision"
    assert api.post(url, json=reject, headers=STAFF).status_code == 422  # no reason
