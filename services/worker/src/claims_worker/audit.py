"""Writes the permanent log."""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg.types.json import Jsonb


def audit(
    conn: psycopg.Connection[Any], claim_id: str, action: str, detail: dict[str, Any]
) -> None:
    """One row in the permanent log. ``detail`` holds IDs, versions and fixed codes only: the
    database refuses any other key (migration 0007), because rows can never be deleted."""
    conn.execute(
        "INSERT INTO audit_event (claim_id, actor, action, detail) VALUES (%s, 'worker', %s, %s)",
        (claim_id, action, Jsonb(detail)),
    )
