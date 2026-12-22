"""Workflow endpoints that need no worker. The full flow is in the worker's test_runner.py."""

from pathlib import Path

from fastapi.testclient import TestClient


def as_user(name: str) -> dict[str, str]:
    return {"Authorization": f"Bearer dev-{name}"}


SAMPLES = Path(__file__).resolve().parents[3] / "data" / "samples"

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
    assert "status" not in claim  # customers never see the internal status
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


def test_submit_queues_a_job_and_writes_the_audit_log(
    client: TestClient, staff: TestClient
) -> None:
    claim_id = client.post("/claims", json=CLAIM).json()["id"]
    submitted = client.post(f"/claims/{claim_id}/submit")
    assert submitted.status_code == 202
    assert submitted.json()["customer_status"] == "Being assessed"
    audit = staff.get(f"/claims/{claim_id}/audit").json()
    assert [(e["actor"], e["action"]) for e in audit] == [("customer:ana", "submitted")]
    assert staff.get(f"/claims/{claim_id}/recommendation").status_code == 404
    assert staff.get(f"/claims/{claim_id}").json()["status"] == "submitted"


def test_live_events_send_the_status(client: TestClient, staff: TestClient) -> None:
    claim_id = client.post("/claims", json=CLAIM).json()["id"]
    client.post(f"/claims/{claim_id}/submit")
    url = f"/claims/{claim_id}/events?timeout_seconds=1"
    with staff.stream("GET", url) as response:
        assert response.headers["content-type"].startswith("text/event-stream")
        body = "".join(response.iter_text())
    assert "event: step" in body and '"action":"submitted"' in body.replace(" ", "")
    # Customers get their status only, never the internal steps.
    with client.stream("GET", url) as response:
        body = "".join(response.iter_text())
    assert "event: step" not in body and "Being assessed" in body


def test_decision_needs_a_reason_to_reject(staff: TestClient, client: TestClient) -> None:
    claim_id = client.post("/claims", json=CLAIM).json()["id"]
    reject = {"recommendation_version": 1, "action": "reject"}
    assert staff.post(f"/claims/{claim_id}/decision", json=reject).status_code == 422
    reject |= {"reason_code": "missed_exclusion", "reason": "Clause 6.2 applies."}
    # Valid body, but the claim is a draft: nothing to decide yet.
    assert staff.post(f"/claims/{claim_id}/decision", json=reject).status_code == 409


def test_who_may_do_what(client: TestClient, staff: TestClient) -> None:
    assert client.get("/claims", headers={"Authorization": ""}).status_code == 401
    claim_id = client.post("/claims", json=CLAIM).json()["id"]
    other = {**CLAIM, "policy_number": "POL-2025-0117"}
    assert client.post("/claims", json=other).status_code == 403  # not Ana's policy
    mihai = as_user("mihai")
    assert client.get(f"/claims/{claim_id}", headers=mihai).status_code == 404
    assert client.get(f"/claims/{claim_id}/audit").status_code == 403  # staff only
    assert staff.post(f"/claims/{claim_id}/submit").status_code == 403  # customer only
    decision = {"recommendation_version": 1, "action": "approve"}
    assert client.post(f"/claims/{claim_id}/decision", json=decision).status_code == 403
    specialist = {"finding": "clear"}
    assert staff.post(f"/claims/{claim_id}/specialist", json=specialist).status_code == 403


def test_pdf_estimate_replaces_the_lines(client: TestClient, staff: TestClient) -> None:
    empty = {**CLAIM, "estimate": [], "amount_claimed": "0"}
    claim_id = client.post("/claims", json=empty).json()["id"]
    assert client.post(f"/claims/{claim_id}/submit").status_code == 409  # no amount yet
    pdf = (SAMPLES / "ana-repair-estimate.pdf").read_bytes()
    files = {"file": ("estimate.pdf", pdf, "application/pdf")}
    response = client.post(
        f"/claims/{claim_id}/files", data={"kind": "repair_estimate"}, files=files
    )
    assert response.status_code == 201, response.text
    assert response.json()["page_count"] == 1
    lines = client.get(f"/claims/{claim_id}/estimate").json()
    assert [line["line_id"] for line in lines] == ["L1", "L2", "L3", "L4"]
    claim = client.get(f"/claims/{claim_id}").json()
    assert claim["amount_claimed"] == "1840.00"
    assert "repair_estimate" in claim["documents"]
    # The same file twice is refused; the file can be downloaded by staff.
    again = client.post(f"/claims/{claim_id}/files", data={"kind": "repair_estimate"}, files=files)
    assert again.status_code == 409
    file_id = response.json()["id"]
    download = staff.get(f"/claims/{claim_id}/files/{file_id}")
    assert download.content == pdf


def test_bad_files_are_refused_with_a_reason(client: TestClient) -> None:
    from simple_pdf import make_pdf

    claim_id = client.post("/claims", json=CLAIM).json()["id"]
    url = f"/claims/{claim_id}/files"

    def send(content: bytes, kind: str = "repair_estimate") -> str:
        files = {"file": ("x.pdf", content, "application/pdf")}
        response = client.post(url, data={"kind": kind}, files=files)
        assert response.status_code == 422
        detail: str = response.json()["detail"]
        return detail

    assert "only PDF" in send(b"MZ\x90\x00 not a pdf")
    assert "scanned" in send(make_pdf([[]]))
    assert "no estimate lines" in send(make_pdf([["Just a letter"]]))
    wrong_total = make_pdf([["L1 Bumper 100.00 21.00", "Total 100.00 21.00 999.00"]])
    assert "total says 999.00" in send(wrong_total)
