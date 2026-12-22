"""Who may see and do what, for every endpoint with a claim id.

These rules are one line each in the files under routes/. A review of the tests deleted those
lines one by one and no test failed; now each one has a test here.
"""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader, PdfWriter
from simple_pdf import make_pdf
from sqlalchemy import text

from claims_api import db

SAMPLES = Path(__file__).resolve().parents[3] / "data" / "samples"
REPORT = (SAMPLES / "ana-police-report.pdf").read_bytes()
MIHAI = {"Authorization": "Bearer dev-mihai"}
IOANA = {"Authorization": "Bearer dev-ioana"}  # team lead
RADU = {"Authorization": "Bearer dev-radu"}  # fraud specialist
CLAIM: dict[str, Any] = {
    "policy_number": "POL-2026-0042",
    "incident_date": "2026-11-14",
    "description": "My parked car was hit overnight.",
    "amount_claimed": "800.00",
    "estimate": [{"line_id": "L1", "description": "Rear bumper", "net": "661.16", "vat": "138.84"}],
}


def new_claim(client: TestClient) -> str:
    claim_id: str = client.post("/claims", json=CLAIM).json()["id"]
    return claim_id


def upload(client: TestClient, claim_id: str, pdf: bytes, kind: str = "police_report") -> Any:
    files = {"file": ("x.pdf", pdf, "application/pdf")}
    return client.post(f"/claims/{claim_id}/files", data={"kind": kind}, files=files)


def put_in_status(claim_id: str, status: str) -> None:
    """The worker moves a claim to these statuses; here the test does."""
    with db.get_engine().begin() as conn:
        conn.execute(
            text("UPDATE claim SET status = :s WHERE id = :id"), {"s": status, "id": claim_id}
        )


def ready_for_decision(client: TestClient, decided_by: str) -> str:
    claim_id = new_claim(client)
    coverage = json.dumps({"answer": "covered", "policy_status": "active"})
    with db.get_engine().begin() as conn:
        conn.execute(
            text(
                "INSERT INTO recommendation"
                " (claim_id, version, coverage, fraud, problems, decided_by_role)"
                " VALUES (:id, 1, :coverage, '{}', '[]', :role)"
            ),
            {"id": claim_id, "coverage": coverage, "role": decided_by},
        )
    put_in_status(claim_id, "ready_for_decision")
    return claim_id


def test_another_customer_finds_nothing_under_the_claims_address(client: TestClient) -> None:
    claim_id = new_claim(client)
    file_id = upload(client, claim_id, REPORT).json()["id"]
    for path in ("", "/estimate", "/files", f"/files/{file_id}", "/events?timeout_seconds=1"):
        url = f"/claims/{claim_id}{path}"
        assert client.get(url).status_code == 200, path  # Ana, the owner
        assert client.get(url, headers=MIHAI).status_code == 404, path


def test_the_claim_list_shows_customers_only_their_own_claims(
    client: TestClient, staff: TestClient
) -> None:
    new_claim(client)
    client.post("/claims", json={**CLAIM, "policy_number": "POL-2025-0117"}, headers=MIHAI)
    assert [c["policy_number"] for c in client.get("/claims").json()] == ["POL-2026-0042"]
    assert len(staff.get("/claims").json()) == 2


def test_a_file_is_only_found_under_its_own_claim(client: TestClient) -> None:
    first, second = new_claim(client), new_claim(client)
    file_id = upload(client, first, REPORT).json()["id"]
    assert client.get(f"/claims/{second}/files/{file_id}").status_code == 404


def test_only_the_customer_uploads_and_not_while_the_agents_work(
    client: TestClient, staff: TestClient
) -> None:
    claim_id = new_claim(client)
    assert upload(staff, claim_id, REPORT).status_code == 403
    client.post(f"/claims/{claim_id}/submit")
    assert upload(client, claim_id, REPORT).status_code == 409


def test_a_handler_cannot_decide_a_team_leads_claim(client: TestClient, staff: TestClient) -> None:
    claim_id = ready_for_decision(client, "team_lead")
    approve = {"recommendation_version": 1, "action": "approve"}
    url = f"/claims/{claim_id}/decision"
    assert staff.post(url, json=approve).status_code == 403
    assert staff.post(url, json=approve, headers=IOANA).status_code == 202


def test_a_change_cannot_name_lines_that_do_not_exist(
    client: TestClient, staff: TestClient
) -> None:
    claim_id = ready_for_decision(client, "handler")
    change = {
        "recommendation_version": 1,
        "action": "change",
        "reason_code": "other",
        "reason": "Not damaged.",
        "removed_line_ids": ["L9"],
    }
    response = staff.post(f"/claims/{claim_id}/decision", json=change)
    assert response.status_code == 422 and "L9" in response.json()["detail"]


def test_run_again_is_for_stopped_claims_and_not_for_the_specialist(
    client: TestClient, staff: TestClient
) -> None:
    claim_id = new_claim(client)
    url = f"/claims/{claim_id}/retry"
    assert staff.post(url).status_code == 409  # nothing went wrong
    put_in_status(claim_id, "needs_attention")
    assert staff.post(url, headers=RADU).status_code == 403
    assert staff.post(url).status_code == 202


def encrypted_pdf() -> bytes:
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(make_pdf([["Secret"]]))))
    writer.encrypt("password", algorithm="RC4-128")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def damaged_pdf() -> bytes:
    """The text's length is a name instead of a number. pypdf then fails with a TypeError, not
    with its own PdfReadError, which used to give a 500."""
    pdf = make_pdf([["Hello"]])
    assert b"/Length 45" in pdf
    return pdf.replace(b"/Length 45", b"/Length /X")


@pytest.mark.parametrize(
    ("make", "message"),
    [
        (lambda: b"%PDF-" + b"x" * (5 * 1024 * 1024), "larger than 5 MB"),
        (lambda: make_pdf([["Page"]] * 21), "more than 20 pages"),
        (encrypted_pdf, "password-protected"),
        (
            lambda: make_pdf([["L1 A 1.00 0.00", "L1 B 1.00 0.00", "Total 2.00 0.00 2.00"]]),
            "appears twice",
        ),
        (damaged_pdf, "could not be read"),
    ],
    ids=["too big", "too long", "password", "line number twice", "damaged"],
)
def test_pdf_limits(client: TestClient, make: Any, message: str) -> None:
    response = upload(client, new_claim(client), make(), "repair_estimate")
    assert response.status_code == 422 and message in response.json()["detail"]
