"""The SQL for a claim's files, estimate lines and facts. The worker owns these results; the
API only reads them (see docs/architecture.md, section 7)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import psycopg
from psycopg.rows import class_row
from psycopg.types.json import Jsonb

from claims_documents.estimate import EstimateLineRead, Fact
from claims_documents.images import distance
from claims_worker.audit import audit
from claims_worker.workflow.state import EstimateLineState

Connection = psycopg.Connection[Any]

SAME_PHOTO = 5  # of 64 bits; a copy saved again or made smaller differs in 0 to 4


@dataclass(frozen=True)
class StoredFile:
    id: int
    kind: str
    file_name: str
    content_type: str
    storage_path: str | None
    read_status: str
    read_note: str | None
    warnings: list[dict[str, Any]]
    taken_at: datetime | None
    photo_hash: str | None
    photo: dict[str, Any] | None


@dataclass
class ReadResult:
    """What the worker found in one file."""

    status: str = "read"
    note: str | None = None
    read_by: str | None = None
    text: str | None = None  # None: the API already stored the text
    warnings: list[dict[str, Any]] = field(default_factory=list)
    photo: dict[str, Any] | None = None
    lines: list[EstimateLineRead] | None = None  # None: not a scanned estimate
    facts: list[Fact] = field(default_factory=list)
    prompt_version: str | None = None


def files_of(conn: Connection, claim_id: str) -> list[StoredFile]:
    """The claim's files in the order they were sent."""
    with conn.cursor(row_factory=class_row(StoredFile)) as cursor:
        return cursor.execute(
            "SELECT id, kind, file_name, content_type, storage_path, read_status, read_note,"
            " warnings, taken_at, photo_hash, photo"
            " FROM claim_file WHERE claim_id = %s ORDER BY id",
            (claim_id,),
        ).fetchall()


def save_result(conn: Connection, claim_id: str, file: StoredFile, result: ReadResult) -> None:
    """Everything about one file in one transaction: a worker that stops half-way reads this
    file again and the finished ones not."""
    # Many files take a while. This tells other workers that the job is still being done.
    conn.execute(
        "UPDATE claim_job SET locked_at = now() WHERE claim_id = %s AND status = 'running'",
        (claim_id,),
    )
    conn.execute(
        "UPDATE claim_file SET read_status = %s, read_note = %s,"
        " read_by = coalesce(%s, read_by), text = coalesce(%s, text), warnings = %s, photo = %s"
        " WHERE id = %s",
        (
            result.status,
            result.note,
            result.read_by,
            result.text,
            Jsonb(result.warnings),
            Jsonb(result.photo) if result.photo is not None else None,
            file.id,
        ),
    )
    if result.lines is not None:
        _replace_estimate(conn, claim_id, file.id, result.lines)
    # A new estimate replaces the facts of the one before it, such as another car.
    conn.execute(
        "DELETE FROM claim_fact WHERE file_id IN (SELECT id FROM claim_file WHERE id = %s"
        " OR (claim_id = %s AND kind = 'repair_estimate' AND kind = %s))",
        (file.id, claim_id, file.kind),
    )
    for fact in result.facts:
        conn.execute(
            "INSERT INTO claim_fact (claim_id, file_id, name, value, quote, page, box)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (
                claim_id,
                file.id,
                fact.name,
                fact.value,
                fact.quote,
                fact.source.page,
                fact.source.box.as_list(),
            ),
        )
    detail = {"file_id": file.id, "status": result.status}
    if result.prompt_version:
        detail["prompt_version"] = result.prompt_version
    audit(conn, claim_id, "file_read", detail)
    if result.warnings:
        audit(conn, claim_id, "instructions_found", {"file_id": file.id})
    conn.commit()


def _replace_estimate(
    conn: Connection, claim_id: str, file_id: int, lines: Sequence[EstimateLineRead]
) -> None:
    conn.execute("DELETE FROM estimate_line WHERE claim_id = %s", (claim_id,))
    for read in lines:
        line = read.line
        conn.execute(
            "INSERT INTO estimate_line"
            " (claim_id, line_id, description, net, vat, betterment, file_id, page, box)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                claim_id,
                line.line_id,
                line.description,
                line.net,
                line.vat,
                line.betterment,
                file_id,
                read.source.page,
                read.source.box.as_list(),
            ),
        )


def set_missing_amount(conn: Connection, claim_id: str) -> str:
    """The amount claimed. A claim sent with a scanned estimate has none until the scan is
    read; then it is the estimate's total."""
    conn.execute(
        "UPDATE claim SET amount_claimed ="
        " (SELECT coalesce(sum(net + vat), 0) FROM estimate_line WHERE claim_id = claim.id)"
        " WHERE id = %s AND amount_claimed = 0",
        (claim_id,),
    )
    row = conn.execute("SELECT amount_claimed FROM claim WHERE id = %s", (claim_id,)).fetchone()
    conn.commit()
    return str(row[0]) if row else "0.00"


def estimate_of(conn: Connection, claim_id: str) -> list[EstimateLineState]:
    """The estimate as the workflow's state holds it: money as text, never as a float."""
    rows = conn.execute(
        "SELECT line_id, description, net, vat, betterment FROM estimate_line"
        " WHERE claim_id = %s ORDER BY id",
        (claim_id,),
    ).fetchall()
    return [
        {
            "id": row[0],
            "description": row[1],
            "net": str(row[2]),
            "vat": str(row[3]),
            "betterment": str(row[4]),
        }
        for row in rows
    ]


def facts_of(conn: Connection, claim_id: str) -> list[tuple[str, str, str]]:
    """``(kind of document, name, value)`` for each fact."""
    return conn.execute(
        "SELECT f.kind, c.name, c.value FROM claim_fact c JOIN claim_file f ON f.id = c.file_id"
        " WHERE c.claim_id = %s ORDER BY c.id",
        (claim_id,),
    ).fetchall()


def other_claim_with(conn: Connection, claim_id: str, photo_hash: str | None) -> str | None:
    """The number of another claim that has the same photo, also when it was saved again.

    A draft does not count: nobody has asked for money with it. Customers leave drafts behind,
    for example after a lost connection, and then report the same damage again with the same
    photos. When such a draft is submitted after all, its own check finds this claim."""
    if photo_hash is None or not 4 <= int(photo_hash, 16).bit_count() <= 60:
        return None  # an even surface, such as a dark photo, looks like any other
    rows = conn.execute(
        "SELECT f.photo_hash, c.number FROM claim_file f JOIN claim c ON c.id = f.claim_id"
        " WHERE f.claim_id <> %s AND f.photo_hash IS NOT NULL AND c.status <> 'draft'"
        " ORDER BY c.number",
        (claim_id,),
    ).fetchall()
    return next(
        (f"CLM-{number}" for other, number in rows if distance(photo_hash, other) <= SAME_PHOTO),
        None,
    )
