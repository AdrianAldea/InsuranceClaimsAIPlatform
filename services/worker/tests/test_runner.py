"""End to end through the API and the worker, with a worker restart between the pauses.

This is the plan's "done when" test for the workflow: a text claim goes from report to
decision even if the worker restarts in between, with one audit row per step.
Each "process" below has its own database connections and its own compiled graph, as a
new worker process would; only PostgreSQL connects them.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from workflow_helpers import ANA_LINES, COVERED, context, intake_answer

from claims_worker import runner
from claims_worker.runner import work_once
from claims_worker.workflow.graph import build_graph


@contextmanager
def worker_process(url: str, answers: list[Any]) -> Iterator[Any]:
    """A fresh worker: new connections, new checkpointer, new graph."""
    ctx, _ = context(answers, url)
    with (
        psycopg.connect(url, autocommit=True, prepare_threshold=0, row_factory=dict_row) as sc,
        psycopg.connect(url) as conn,
    ):
        saver = PostgresSaver(sc)
        saver.setup()
        graph = build_graph(saver)
        yield lambda: work_once(graph, ctx, conn)


@pytest.fixture(autouse=True)
def no_retry_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """Failed jobs wait 30 s before the next attempt; tests don't."""
    monkeypatch.setattr(runner, "RETRY_DELAY_SECONDS", 0)


@pytest.fixture
def api(wordings_loaded: str) -> Iterator[TestClient]:
    with psycopg.connect(wordings_loaded) as conn:
        conn.execute("TRUNCATE claim CASCADE")  # jobs, lines, decisions of earlier runs
    from claims_api.main import app  # DATABASE_URL was set by the migrated fixture

    # Signed in as Ana, the customer. Staff calls pass STAFF or LEAD headers.
    with TestClient(app, headers={"Authorization": "Bearer dev-ana"}) as client:
        yield client


STAFF = {"Authorization": "Bearer dev-adrian"}  # claims handler


def new_claim(api: TestClient) -> str:
    estimate = [
        {"line_id": line["id"], "description": line["description"], "net": line["net"],
         "vat": line["vat"]}
        for line in ANA_LINES
    ]  # fmt: skip
    response = api.post(
        "/claims",
        json={
            "policy_number": "POL-2026-0042",
            "incident_date": "2026-11-14",
            "description": "My parked car was hit overnight and the driver drove off.",
            "amount_claimed": "1840.00",
            "documents": ["repair_estimate"],
            "estimate": estimate,
        },
    )
    assert response.status_code == 201, response.text
    claim_id: str = response.json()["id"]
    assert api.post(f"/claims/{claim_id}/submit").status_code == 202
    return claim_id


def status(api: TestClient, claim_id: str) -> str:
    result: str = api.get(f"/claims/{claim_id}", headers=STAFF).json()["status"]
    return result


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
