"""Migration 0007 cleans the audit rows of older versions, once. It cannot be undone, so it
must remove every text and name, and keep who, what and when."""

from __future__ import annotations

import os
import uuid

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from claims_api import db

ALEMBIC = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
OLD_ROWS = [
    ("customer:ana", "answered", '{"text": "My words", "interrupt_id": "p1", "estimate": []}'),
    ("worker", "waiting_question", '{"type": "q", "missing": ["photos"], "interrupt_id": "p1"}'),
    ("handler:adrian", "decision_reject", '{"reason": "x", "user": "adrian", "role": "handler"}'),
    ("worker", "finalize", '{"outcome": {"letter": "Dear customer"}}'),
]


def test_old_rows_lose_texts_and_names_and_keep_the_rest(client: TestClient) -> None:
    claim_id = uuid.uuid4()
    command.downgrade(ALEMBIC, "0006")
    with db.get_engine().begin() as conn:
        for actor, action, detail in OLD_ROWS:
            conn.execute(
                text(
                    "INSERT INTO audit_event (claim_id, actor, action, detail)"
                    " VALUES (:claim, :actor, :action, cast(:detail AS jsonb))"
                ),
                {"claim": claim_id, "actor": actor, "action": action, "detail": detail},
            )
    command.upgrade(ALEMBIC, "head")

    with db.get_engine().begin() as conn:
        rows = conn.execute(
            text("SELECT actor, action, detail FROM audit_event WHERE claim_id = :id ORDER BY id"),
            {"id": claim_id},
        ).all()
    assert [tuple(row) for row in rows] == [
        ("customer:CUS-001", "answered", {"interrupt_id": "p1"}),
        # A claim that waits for its customer still needs both of these.
        ("worker", "waiting_question", {"missing": ["photos"], "interrupt_id": "p1"}),
        ("handler:EMP-001", "decision_reject", {"role": "handler"}),
        ("worker", "finalize", {}),
    ]
    # The rows are protected again.
    with pytest.raises(DBAPIError, match="cannot be changed"), db.get_engine().begin() as conn:
        conn.execute(text("UPDATE audit_event SET actor = 'someone else'"))
