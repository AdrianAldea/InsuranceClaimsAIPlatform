"""The permanent history holds no personal data: only IDs, versions and fixed codes.

``audit_event`` rows can never be deleted, so whatever gets in stays for ever. The first test
puts a marker in every text that a person, a file or the model writes, runs a claim from
report to letter, and looks for the marker in the stored rows.
"""

from __future__ import annotations

from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from simple_pdf import make_pdf
from workflow_helpers import COVERED, STAFF, intake_answer, status, worker_process

MARK = "PRIVATE"
RADU = {"Authorization": "Bearer dev-radu"}  # fraud specialist
NAMES = ("ana", "adrian", "radu")
# Ana's policy term started on 2026-03-01: an incident soon after it, reported late, with an
# amount far above the estimate, scores 0.6 and goes to the fraud specialist.
CLAIM: dict[str, Any] = {
    "policy_number": "POL-2026-0042",
    "incident_date": "2026-03-10",
    "description": f"{MARK} My parked car was hit overnight.",
    "amount_claimed": "1900.00",
    "documents": ["repair_estimate"],
    "estimate": [
        {"line_id": "L1", "description": f"{MARK} bumper", "net": "661.16", "vat": "138.84"},
        {"line_id": "L4", "description": f"{MARK} door", "net": "198.35", "vat": "41.65"},
    ],
}


def stored_rows(url: str, claim_id: str) -> list[tuple[str, str, dict[str, Any]]]:
    """Actor, action and detail as they are in the database, not as the API shows them."""
    with psycopg.connect(url) as conn:
        return conn.execute(
            "SELECT actor, action, detail FROM audit_event WHERE claim_id = %s ORDER BY id",
            (claim_id,),
        ).fetchall()


def test_no_text_or_name_reaches_the_permanent_history(
    api: TestClient, wordings_loaded: str
) -> None:
    intake = {**intake_answer(), "place": f"{MARK} street", "summary": f"{MARK} summary"}
    coverage = {
        **COVERED,
        "removed_items": [{"line_id": "L4", "clause_id": "6.1", "reason": f"{MARK} reason"}],
        "explanation": f"{MARK} explanation",
    }
    claim_id = api.post("/claims", json=CLAIM).json()["id"]
    api.post(f"/claims/{claim_id}/submit")
    with worker_process(wordings_loaded, [intake]) as work:
        work()
    report = {"file": (f"{MARK} report.pdf", make_pdf([["Police report"]]), "application/pdf")}
    kind = {"kind": "police_report"}
    assert api.post(f"/claims/{claim_id}/files", data=kind, files=report).status_code == 201
    api.post(f"/claims/{claim_id}/answers", json={"text": f"{MARK} answer"})
    with worker_process(wordings_loaded, [intake, coverage]) as work:
        work()
    finding = {"finding": "suspicious", "notes": f"{MARK} notes"}
    url = f"/claims/{claim_id}/specialist"
    assert api.post(url, json=finding, headers=RADU).status_code == 202
    with worker_process(wordings_loaded, []) as work:
        work()
    reject = {
        "recommendation_version": 2,
        "action": "reject",
        "reason_code": "missing_fact",
        "reason": f"{MARK} because",
    }
    url = f"/claims/{claim_id}/decision"
    assert api.post(url, json=reject, headers=STAFF).status_code == 202
    with worker_process(wordings_loaded, []) as work:
        work()
    assert status(api, claim_id) == "rejected"
    assert MARK in api.get(f"/claims/{claim_id}").json()["decision_letter"]

    rows = stored_rows(wordings_loaded, claim_id)
    for actor, action, detail in rows:
        assert MARK not in str(detail), action
        assert actor.partition(":")[2] not in NAMES, action
        assert not set(NAMES) & set(map(str, detail.values())), action

    # What it does keep is enough to follow the claim and find the rest.
    details = {action: detail for _, action, detail in rows}
    assert details["waiting_question"]["missing"] == ["police_report"]
    assert details["file_uploaded"].keys() == {"file_id", "kind", "pages", "lines"}
    assert details["answered"].keys() == {"job_id", "interrupt_id"}
    assert details["answered"]["interrupt_id"] == details["waiting_question"]["interrupt_id"]
    assert details["intake"]["wording_version"] == "COMP-2026"
    assert details["intake"]["prompt_version"] and details["coverage"]["prompt_version"]
    assert details["decision_reject"]["reason_code"] == "missing_fact"
    assert details["decision_reject"]["recommendation_version"] == 2
    assert details["finalize"] == details["finished"] == {"status": "rejected"}


def test_an_error_message_is_shown_to_staff_but_not_kept_for_ever(
    api: TestClient, wordings_loaded: str
) -> None:
    """An error can quote the claim: a refused model answer is part of its message."""
    claim_id = api.post("/claims", json=CLAIM).json()["id"]
    api.post(f"/claims/{claim_id}/submit")
    with worker_process(wordings_loaded, [ValueError(f"{MARK} model answer")] * 6) as work:
        for _ in range(3):
            work()
    assert status(api, claim_id) == "needs_attention"

    (*_, last) = stored_rows(wordings_loaded, claim_id)
    assert last[1] == "needs_attention" and last[2]["error_type"] == "ValueError"
    assert MARK not in str(last)
    assert MARK in api.get(f"/claims/{claim_id}", headers=STAFF).json()["last_error"]
    assert "last_error" not in api.get(f"/claims/{claim_id}").json()  # not for the customer


def test_the_history_shows_names_for_the_ids(api: TestClient, wordings_loaded: str) -> None:
    claim_id = api.post("/claims", json=CLAIM).json()["id"]
    api.post(f"/claims/{claim_id}/submit")
    assert stored_rows(wordings_loaded, claim_id)[0][0] == "customer:CUS-001"
    with psycopg.connect(wordings_loaded) as conn:  # someone who no longer works here
        conn.execute(
            "INSERT INTO audit_event (claim_id, actor, action) VALUES (%s, %s, 'retried')",
            (claim_id, "handler:EMP-999"),
        )
    shown = [e["actor"] for e in api.get(f"/claims/{claim_id}/audit", headers=STAFF).json()]
    assert shown == ["customer:ana", "handler:EMP-999"]


@pytest.mark.parametrize("detail", ['{"text": "My car"}', '{"job_id": 1, "user": "ana"}', '["x"]'])
def test_the_database_refuses_anything_else(
    detail: str, api: TestClient, wordings_loaded: str
) -> None:
    with psycopg.connect(wordings_loaded) as conn, pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO audit_event (claim_id, actor, action, detail)"
            " VALUES (gen_random_uuid(), 'worker', 'test', %s)",
            (detail,),
        )
