"""Regression tests for the problems found in the review of the first release (PR 2).

Each test names the problem it guards against. The API and the worker run together here,
like in test_runner.py, with a scripted model.
"""

from __future__ import annotations

from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from workflow_helpers import (
    COVERED,
    COVERED_NO_REMOVALS,
    STAFF,
    intake_answer,
    new_claim,
    status,
    worker_process,
)

from claims_worker import runner

ANSWER = {"text": "Police report attached.", "documents": ["police_report"]}
DOWN = ConnectionError("model unavailable")
NOT_COVERED = {**COVERED, "answer": "not_covered", "removed_items": []}
UNCLEAR = {**COVERED, "answer": "unclear", "removed_items": [], "missing_information": ["x"]}


def to_decision(api: TestClient, url: str, coverage: dict[str, Any]) -> str:
    claim_id = new_claim(api)
    with worker_process(url, [intake_answer()]) as work:
        work()
    api.post(f"/claims/{claim_id}/answers", json=ANSWER)
    with worker_process(url, [intake_answer(), coverage]) as work:
        work()
    assert status(api, claim_id) == "ready_for_decision"
    return claim_id


def test_a_failed_claim_waits_between_attempts_and_staff_can_run_it_again(
    api: TestClient, wordings_loaded: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    claim_id = new_claim(api)
    monkeypatch.setattr(runner, "RETRY_DELAY_SECONDS", 30)
    with worker_process(wordings_loaded, [DOWN, DOWN]) as work:
        work()  # intake fails twice (its own retry), job queued again...
        assert work() is False  # ...but not before 30 s
    with psycopg.connect(wordings_loaded) as conn:
        conn.execute("UPDATE claim_job SET run_after = now()")  # time passes
    monkeypatch.setattr(runner, "RETRY_DELAY_SECONDS", 0)
    with worker_process(wordings_loaded, [DOWN] * 4) as work:
        work()
        work()
    assert status(api, claim_id) == "needs_attention"

    url = f"/claims/{claim_id}/retry"
    assert api.post(url).status_code == 403  # customers cannot
    assert api.post(url, headers=STAFF).status_code == 202
    with worker_process(wordings_loaded, [intake_answer()]) as work:  # Ollama is back
        work()
    assert status(api, claim_id) == "waiting_for_customer"


def test_not_covered_can_be_corrected_but_not_approved(
    api: TestClient, wordings_loaded: str
) -> None:
    claim_id = to_decision(api, wordings_loaded, NOT_COVERED)
    url = f"/claims/{claim_id}/decision"
    approve = {"recommendation_version": 1, "action": "approve"}
    assert api.post(url, json=approve, headers=STAFF).status_code == 409
    # The policy was in force: a person may correct a wrong "not covered", with a reason.
    change = {**approve, "action": "change", "reason_code": "wrong_clause", "reason": "4.2."}
    assert api.post(url, json=change, headers=STAFF).status_code == 202


def test_a_cancelled_policy_can_only_be_rejected(api: TestClient, wordings_loaded: str) -> None:
    radu = {"Authorization": "Bearer dev-radu.ilie"}
    body = {
        "policy_number": "POL-2025-0009",
        "incident_date": "2026-07-15",
        "description": "Someone hit my car at a junction.",
        "amount_claimed": "900.00",
        "documents": ["repair_estimate"],
        "estimate": [{"line_id": "L1", "description": "Front bumper", "net": "900.00"}],
    }
    claim_id = api.post("/claims", json=body, headers=radu).json()["id"]
    api.post(f"/claims/{claim_id}/submit", headers=radu)
    with worker_process(wordings_loaded, [intake_answer("collision", True)]) as work:
        work()
    assert status(api, claim_id) == "ready_for_decision"
    url = f"/claims/{claim_id}/decision"
    for action in ("approve", "change"):
        body2 = {"recommendation_version": 1, "action": action, "reason_code": "other",
                 "reason": "Pay it."}  # fmt: skip
        assert api.post(url, json=body2, headers=STAFF).status_code == 409


def test_unclear_can_be_changed_but_not_approved(api: TestClient, wordings_loaded: str) -> None:
    claim_id = to_decision(api, wordings_loaded, UNCLEAR)
    url = f"/claims/{claim_id}/decision"
    approve = {"recommendation_version": 1, "action": "approve"}
    assert api.post(url, json=approve, headers=STAFF).status_code == 409
    change = {**approve, "action": "change", "reason_code": "other", "reason": "Checked it."}
    assert api.post(url, json=change, headers=STAFF).status_code == 202


def test_jobs_left_running_by_a_stopped_worker_run_again_at_start(
    api: TestClient, wordings_loaded: str
) -> None:
    claim_id = new_claim(api)
    with psycopg.connect(wordings_loaded) as conn:
        assert runner.take_job(conn) is not None  # and then the worker is stopped
        runner.requeue_interrupted_jobs(conn)
        row = conn.execute("SELECT status, attempts FROM claim_job").fetchone()
    assert row == ("queued", 1)
    with worker_process(wordings_loaded, [intake_answer()]) as work:
        assert work() is True
    assert status(api, claim_id) == "waiting_for_customer"


def test_a_claim_that_stops_the_worker_each_time_does_not_block_the_others(
    api: TestClient, wordings_loaded: str
) -> None:
    """For example a file that needs more memory than there is: Docker starts the worker again,
    and it would take the same job for ever."""
    bad, good = new_claim(api), new_claim(api)
    with psycopg.connect(wordings_loaded) as conn:
        for _ in range(runner.MAX_ATTEMPTS):
            job = runner.take_job(conn)
            assert job is not None and job.claim_id == bad
            runner.requeue_interrupted_jobs(conn)  # what a starting worker does first
        error = conn.execute(
            "SELECT last_error FROM claim_job WHERE claim_id = %s", (bad,)
        ).fetchone()
    assert error is not None and "stopped in 3 attempts" in error[0]
    assert status(api, bad) == "needs_attention"
    with worker_process(wordings_loaded, [intake_answer()]) as work:
        work()
    assert status(api, good) == "waiting_for_customer"
    # A handler can still try once more, for example after the worker got more memory.
    assert api.post(f"/claims/{bad}/retry", headers=STAFF).status_code == 202
    with worker_process(wordings_loaded, [intake_answer()]) as work:
        work()
    assert status(api, bad) == "waiting_for_customer"


def test_a_claim_is_reported_on_the_day_it_is_submitted(
    api: TestClient, wordings_loaded: str
) -> None:
    """Not on the day of the draft: a draft opened in time would hide a late report."""
    claim_id = new_claim(api)
    with psycopg.connect(wordings_loaded) as conn:
        conn.execute("UPDATE claim SET created_at = now() - interval '40 days'")
        [today] = conn.execute("SELECT current_date::text").fetchone() or ("",)
        assert runner.initial_state(conn, claim_id)["reported_on"] == today


def test_an_answer_is_only_given_to_its_own_pause(api: TestClient, wordings_loaded: str) -> None:
    claim_id = new_claim(api)
    with worker_process(wordings_loaded, [intake_answer()]) as work:
        work()  # waiting for the customer's answer
    with psycopg.connect(wordings_loaded) as conn:
        # A decision job left over from a failed attempt: it must not answer the question.
        conn.execute(
            "INSERT INTO claim_job (claim_id, kind, payload) VALUES (%s, 'resume', %s)",
            (claim_id, '{"interrupt_id": "an-earlier-pause", "action": "approve"}'),
        )
        conn.commit()
    with worker_process(wordings_loaded, []) as work:
        work()
    assert status(api, claim_id) == "waiting_for_customer"
    assert api.get(f"/claims/{claim_id}").json()["question"] == ["police_report"]


def test_a_retried_answer_does_not_answer_the_second_question(
    api: TestClient, wordings_loaded: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The same kind of pause twice (a second question): the pause's type is not enough to
    # tell them apart, its id is.
    claim_id = new_claim(api)
    with worker_process(wordings_loaded, [intake_answer()]) as work:
        work()  # first question
    api.post(f"/claims/{claim_id}/answers", json={"text": "I'll look for it."})

    real = runner.record_result
    calls = {"n": 0}

    def fail_once(*args: Any) -> str:
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("database went away")
        return real(*args)

    monkeypatch.setattr(runner, "record_result", fail_once)
    with worker_process(wordings_loaded, [intake_answer(), intake_answer()]) as work:
        work()  # second question asked, saving failed
        work()  # retry: records the second question, does not answer it
    assert status(api, claim_id) == "waiting_for_customer"
    actions = [e["action"] for e in api.get(f"/claims/{claim_id}/audit", headers=STAFF).json()]
    assert "incomplete" not in actions  # the customer still has their second chance
    assert actions.count("answered") == 1


def test_a_failure_while_saving_the_result_does_not_repeat_steps(
    api: TestClient, wordings_loaded: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    claim_id = new_claim(api)
    with worker_process(wordings_loaded, [intake_answer()]) as work:
        work()
    api.post(f"/claims/{claim_id}/answers", json=ANSWER)

    real = runner.save_recommendation
    calls = {"n": 0}

    def fail_once(*args: Any) -> int:
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("database went away")
        return real(*args)

    monkeypatch.setattr(runner, "save_recommendation", fail_once)
    with worker_process(wordings_loaded, [intake_answer(), COVERED]) as work:
        work()  # graph paused at the decision, but saving the result failed
        work()  # the retry records the result without running the graph again
    assert status(api, claim_id) == "ready_for_decision"
    actions = [e["action"] for e in api.get(f"/claims/{claim_id}/audit", headers=STAFF).json()]
    assert actions.count("waiting_approval") == 1 and actions.count("recommendation") == 1
    assert actions.count("coverage") == 1


def test_the_specialist_and_the_handler_see_the_fraud_review(
    api: TestClient, wordings_loaded: str
) -> None:
    elena = {"Authorization": "Bearer dev-elena"}
    radu = {"Authorization": "Bearer dev-radu"}
    body = {
        "policy_number": "POL-2026-0203",
        "incident_date": "2026-02-01",
        "description": "Someone reversed into my car in a car park.",
        "amount_claimed": "1600.00",
        "documents": ["repair_estimate", "police_report"],
        "estimate": [{"line_id": "L1", "description": "Rear bumper", "net": "1600.00"}],
    }
    claim_id = api.post("/claims", json=body, headers=elena).json()["id"]
    api.post(f"/claims/{claim_id}/submit", headers=elena)
    with worker_process(wordings_loaded, [intake_answer(known=True), COVERED_NO_REMOVALS]) as w:
        w()
    assert status(api, claim_id) == "with_specialist"
    seen = api.get(f"/claims/{claim_id}/recommendation", headers=radu).json()
    assert seen["fraud"]["score"] >= 0.5 and seen["fraud"]["reasons"]

    finding = {"finding": "clear", "notes": "Three claims, all with police reports."}
    api.post(f"/claims/{claim_id}/specialist", json=finding, headers=radu)
    with worker_process(wordings_loaded, []) as w:
        w()
    latest = api.get(f"/claims/{claim_id}/recommendation", headers=STAFF).json()
    assert latest["version"] == 2
    assert latest["fraud"]["specialist"]["notes"].startswith("Three claims")
