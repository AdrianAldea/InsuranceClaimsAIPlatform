"""Workflow endpoints that need no worker. The full flow is in the worker's test_runner.py."""

from fastapi.testclient import TestClient

CLAIM = {
    "policy_number": "POL-2026-0042",
    "incident_date": "2026-11-14",
    "description": "My parked car was hit overnight.",
    "amount_claimed": "1840.00",
    "documents": ["photos"],
    "estimate": [
        {"line_id": "L1", "description": "Replace rear bumper", "net": "661.16", "vat": "138.84"}
    ],
}


def test_estimate_lines_are_stored_exactly(client: TestClient) -> None:
    claim = client.post("/claims", json=CLAIM).json()
    assert claim["documents"] == ["photos"]
    assert claim["customer_status"] == "Draft"
    lines = client.get(f"/claims/{claim['id']}/estimate").json()
    assert lines == [
        {
            "line_id": "L1",
            "description": "Replace rear bumper",
            "net": "661.16",
            "vat": "138.84",
            "betterment": "0.00",
        }
    ]


def test_duplicate_line_ids_and_unknown_documents_are_refused(client: TestClient) -> None:
    twice = {**CLAIM, "estimate": CLAIM["estimate"] * 2}  # type: ignore[operator]
    assert client.post("/claims", json=twice).status_code == 422
    assert client.post("/claims", json={**CLAIM, "documents": ["selfie"]}).status_code == 422


def test_submit_queues_a_job_and_writes_the_audit_log(client: TestClient) -> None:
    claim_id = client.post("/claims", json=CLAIM).json()["id"]
    submitted = client.post(f"/claims/{claim_id}/submit")
    assert submitted.status_code == 202
    assert submitted.json()["customer_status"] == "Being assessed"
    audit = client.get(f"/claims/{claim_id}/audit").json()
    assert [(e["actor"], e["action"]) for e in audit] == [("customer", "submitted")]
    assert client.get(f"/claims/{claim_id}/recommendation").status_code == 404


def test_live_events_send_the_status(client: TestClient) -> None:
    claim_id = client.post("/claims", json=CLAIM).json()["id"]
    client.post(f"/claims/{claim_id}/submit")
    with client.stream("GET", f"/claims/{claim_id}/events?timeout_seconds=1") as response:
        assert response.headers["content-type"].startswith("text/event-stream")
        body = "".join(response.iter_text())
    assert "event: step" in body and '"action":"submitted"' in body.replace(" ", "")
    assert "event: status" in body and "submitted" in body


def test_decision_needs_a_reason_to_reject(client: TestClient) -> None:
    claim_id = client.post("/claims", json=CLAIM).json()["id"]
    reject = {"recommendation_version": 1, "user": "ana.h", "role": "handler", "action": "reject"}
    assert client.post(f"/claims/{claim_id}/decision", json=reject).status_code == 422
    reject |= {"reason_code": "missed_exclusion", "reason": "Clause 6.2 applies."}
    # Valid body, but the claim is a draft: nothing to decide yet.
    assert client.post(f"/claims/{claim_id}/decision", json=reject).status_code == 409
