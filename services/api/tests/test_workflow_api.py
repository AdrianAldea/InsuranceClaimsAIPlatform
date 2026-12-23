"""Workflow endpoints that need no worker. The full flow is in the worker's test_runner.py."""

import json
from pathlib import Path
from threading import Timer

import pytest
from fastapi.testclient import TestClient
from simple_pdf import make_pdf
from sqlalchemy import text

from claims_api import db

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
            **dict.fromkeys(("file_id", "page", "box")),  # null: the line was typed in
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


def test_a_customer_page_is_refreshed_when_a_file_was_read(client: TestClient) -> None:
    claim_id = client.post("/claims", json=CLAIM).json()["id"]
    client.post(f"/claims/{claim_id}/submit")

    def the_worker_reads_a_file() -> None:
        row = "INSERT INTO audit_event (claim_id, actor, action, detail) VALUES (:id, :a, :b, '{}')"
        with db.get_engine().begin() as conn:
            conn.execute(text(row), {"id": claim_id, "a": "worker", "b": "file_read"})

    later = Timer(0.5, the_worker_reads_a_file)  # between the first and the second look
    later.start()
    with client.stream("GET", f"/claims/{claim_id}/events?timeout_seconds=2") as response:
        body = "".join(response.iter_text())
    later.join()
    # The same status twice: the page loads the lines of the scan. What was read is not said.
    assert body.count("event: status") == 2 and "file_read" not in body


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
    mihai = {"Authorization": "Bearer dev-mihai"}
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
    claim_id = client.post("/claims", json=CLAIM).json()["id"]
    url = f"/claims/{claim_id}/files"

    def send(content: bytes, kind: str = "repair_estimate") -> str:
        files = {"file": ("x.pdf", content, "application/pdf")}
        response = client.post(url, data={"kind": kind}, files=files)
        assert response.status_code == 422
        detail: str = response.json()["detail"]
        return detail

    assert "only PDF" in send(b"MZ\x90\x00 not a pdf")
    assert "no text and no picture" in send(make_pdf([[]]))
    assert "no estimate lines" in send(make_pdf([["Just a letter"]]))
    wrong_total = make_pdf([["L1 Bumper 100.00 21.00", "Total 100.00 21.00 999.00"]])
    assert "total says 999.00" in send(wrong_total)


def test_live_updates_resume_after_the_last_event_and_end_on_a_final_status(
    client: TestClient, staff: TestClient
) -> None:
    claim_id = client.post("/claims", json=CLAIM).json()["id"]
    client.post(f"/claims/{claim_id}/submit")
    last = staff.get(f"/claims/{claim_id}/audit").json()[-1]["id"]
    url = f"/claims/{claim_id}/events?timeout_seconds=1"
    with staff.stream("GET", url, headers={"Last-Event-ID": str(last)}) as response:
        body = "".join(response.iter_text())
    assert "event: step" not in body  # nothing new since the browser's last event
    with db.get_engine().begin() as conn:
        conn.execute(text("UPDATE claim SET status = 'approved' WHERE id = :id"), {"id": claim_id})
    with staff.stream("GET", url) as response:
        body = "".join(response.iter_text())
    assert "event: end" in body  # the browser closes the stream instead of reconnecting


def test_a_customer_can_delete_a_draft_but_not_a_submitted_claim(client: TestClient) -> None:
    draft = client.post("/claims", json={**CLAIM, "estimate": [], "amount_claimed": "0"}).json()
    assert client.delete(f"/claims/{draft['id']}").status_code == 204
    assert client.get(f"/claims/{draft['id']}").status_code == 404
    submitted = client.post("/claims", json=CLAIM).json()["id"]
    client.post(f"/claims/{submitted}/submit")
    assert client.delete(f"/claims/{submitted}").status_code == 409


def test_bad_input_gets_422_not_500(client: TestClient, staff: TestClient) -> None:
    nul = {**CLAIM, "description": "Hit\x00 overnight."}
    assert client.post("/claims", json=nul).status_code == 422
    # Staff may type any policy number, so this one is not stopped by "not your policy".
    nul = {**CLAIM, "policy_number": "POL\x00-1"}
    assert staff.post("/claims", json=nul).status_code == 422
    line = {"line_id": "L1", "description": "Rear bumper", "net": "661.16", "vat": "138.84"}
    too_much = {**CLAIM, "estimate": [{**line, "betterment": "900.00"}]}
    assert client.post("/claims", json=too_much).status_code == 422
    claim_id = client.post("/claims", json=CLAIM).json()["id"]
    twice = {"text": "Here.", "estimate": [line, line]}
    assert client.post(f"/claims/{claim_id}/answers", json=twice).status_code == 422


@pytest.mark.parametrize(
    "bad",
    ['"description": "Half an emoji: \\ud83d."', '"amount_claimed": NaN'],
    ids=["text", "NaN"],
)
def test_a_value_that_json_cannot_repeat_gets_422(client: TestClient, bad: str) -> None:
    body = json.dumps(CLAIM)[:-1] + f", {bad}}}"  # the last of two equal keys counts
    response = client.post("/claims", content=body, headers={"Content-Type": "application/json"})
    assert response.status_code == 422
    reason = response.json()["detail"][0]
    assert reason["loc"] == ["body", bad.split('"')[1]] and "input" not in reason


@pytest.mark.parametrize(
    ("name", "in_header"),
    [
        ("declarație.pdf", "filename=\"declara_ie.pdf\"; filename*=UTF-8''declara%C8%9Bie.pdf"),
        # nginx answers 502 to a header with a control character: nobody could open the file.
        ("report\x7f.pdf", "filename=\"report_.pdf\"; filename*=UTF-8''report%7F.pdf"),
    ],
    ids=["accent", "control character"],
)
def test_a_file_with_an_odd_name_can_be_opened(
    client: TestClient, staff: TestClient, name: str, in_header: str
) -> None:
    claim_id = client.post("/claims", json=CLAIM).json()["id"]
    pdf = (SAMPLES / "ana-police-report.pdf").read_bytes()
    files = {"file": (name, pdf, "application/pdf")}
    saved = client.post(f"/claims/{claim_id}/files", data={"kind": "police_report"}, files=files)
    response = staff.get(f"/claims/{claim_id}/files/{saved.json()['id']}")
    assert response.status_code == 200
    assert response.headers["content-disposition"] == f"inline; {in_header}"


def test_an_estimate_must_have_a_total_and_no_unreadable_lines(client: TestClient) -> None:
    claim_id = client.post("/claims", json=CLAIM).json()["id"]

    def refused(rows: list[str]) -> str:
        files = {"file": ("e.pdf", make_pdf([rows]), "application/pdf")}
        response = client.post(
            f"/claims/{claim_id}/files", data={"kind": "repair_estimate"}, files=files
        )
        assert response.status_code == 422
        detail: str = response.json()["detail"]
        return detail

    assert "Total" in refused(["L1 Bumper 100.00 21.00"])
    assert "could not be read" in refused(
        ["L1 Bumper 100.00 21.00", "L2 Paint 50,00 10,50", "Total 100.00 21.00 121.00"]
    )


@pytest.mark.parametrize(
    ("rows", "reason"),
    [
        (["L1 X 100.00 21.00", "Total 100.00 21.00 121.00"], "line L1, description"),
        # The amounts of this one run off the page, where nobody can read them.
        ([f"L1 {'x' * 501} 100.00 21.00", "Total 100.00 21.00 121.00"], "could not be read"),
        (["L1 Bumper 99999999999.00 0.00", "Total 99999999999.00 0.00 99999999999.00"], "net"),
        (
            ["L1 Bumper 9999999999.00 0.00", "L2 Paint 1.00 0.00"]
            + ["Total 10000000000.00 0.00 10000000000.00"],
            "total is too high",
        ),
        (
            [f"L{n} Part 1.00 0.00" for n in range(1, 202)] + ["Total 201.00 0.00 201.00"],
            "at most 200",
        ),
    ],
    ids=["one letter", "long text", "high amount", "high total", "201 lines"],
)
def test_pdf_lines_follow_the_same_rules_as_typed_lines(
    client: TestClient, rows: list[str], reason: str
) -> None:
    claim_id = client.post("/claims", json=CLAIM).json()["id"]
    pages = [rows[i : i + 50] for i in range(0, len(rows), 50)]
    files = {"file": ("e.pdf", make_pdf(pages), "application/pdf")}
    url = f"/claims/{claim_id}/files"
    response = client.post(url, data={"kind": "repair_estimate"}, files=files)
    assert response.status_code == 422
    assert reason in response.json()["detail"]
    lines = client.get(f"/claims/{claim_id}/estimate").json()
    assert [line["description"] for line in lines] == ["Replace rear bumper"]  # unchanged


def test_a_stored_line_that_breaks_todays_rules_can_still_be_read(client: TestClient) -> None:
    claim_id = client.post("/claims", json=CLAIM).json()["id"]
    with db.get_engine().begin() as conn:
        conn.execute(
            text("UPDATE estimate_line SET description = 'X' WHERE claim_id = :id"),
            {"id": claim_id},
        )
    response = client.get(f"/claims/{claim_id}/estimate")
    assert response.status_code == 200
    assert response.json()[0]["description"] == "X"
