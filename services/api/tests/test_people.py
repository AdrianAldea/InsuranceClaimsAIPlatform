"""Names in the history: stored as ids, shown as names, and a name can be removed."""

from __future__ import annotations

import os
import uuid

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text

from claims_api import db

ALEMBIC = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
CLAIM = {
    "policy_number": "POL-2026-0042",
    "incident_date": "2026-11-14",
    "description": "My parked car was hit overnight.",
    "amount_claimed": "800.00",
}


def sql(statement: str, **values: object) -> None:
    with db.get_engine().begin() as conn:
        conn.execute(text(statement), values)


def test_the_history_shows_names_until_they_are_removed(
    client: TestClient, staff: TestClient
) -> None:
    sql("DELETE FROM person")
    claim_id = client.post("/claims", json=CLAIM).json()["id"]
    client.post(f"/claims/{claim_id}/submit")
    history = f"/claims/{claim_id}/audit"
    assert [e["actor"] for e in staff.get(history).json()] == ["customer:ana"]
    stream = staff.get(f"/claims/{claim_id}/events?timeout_seconds=1").text
    assert "customer:ana" in stream

    sql("DELETE FROM person WHERE id = 'CUS-001'")
    assert [e["actor"] for e in staff.get(history).json()] == ["customer:CUS-001"]


def test_old_claims_get_their_customer_from_the_history(client: TestClient) -> None:
    submitted, draft = uuid.uuid4(), uuid.uuid4()
    command.downgrade(ALEMBIC, "0007")
    for claim_id in (submitted, draft):
        sql(
            "INSERT INTO claim (id, status, policy_number, incident_date, description,"
            " amount_claimed) VALUES (:id, 'draft', 'POL-2025-0117', '2026-02-10', 'Old', 1)",
            id=claim_id,
        )
    sql(
        "INSERT INTO audit_event (claim_id, actor, action) VALUES"
        " (:id, 'customer:CUS-002', 'submitted'), (:id, 'customer:CUS-002', 'answered')",
        id=submitted,
    )
    command.upgrade(ALEMBIC, "head")
    with db.get_engine().connect() as conn:
        customers = conn.execute(text("SELECT id, customer_id FROM claim"))
        assert {row.id: row.customer_id for row in customers} == {submitted: "CUS-002", draft: None}
        adrian = conn.scalar(text("SELECT name FROM person WHERE id = 'EMP-001'"))
    assert adrian == "adrian"
