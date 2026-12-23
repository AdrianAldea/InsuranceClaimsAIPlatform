"""What the claim endpoints share: finding a claim, checking it, and queueing work.

The endpoints in ``routes/`` stay short: they check who is asking and the claim's status,
write the person's input, and call ``queue_job``. In .NET terms this is the application
service that the Minimal API handlers call.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping
from typing import Any

from fastapi import HTTPException, status
from fastapi.encoders import jsonable_encoder
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from claims_api.auth import User
from claims_api.models import (
    AuditEvent,
    Claim,
    ClaimJob,
    ClaimStatus,
    EstimateLine,
    Person,
    Recommendation,
)
from claims_api.schemas import AuditEventRead, ClaimRead, CustomerClaimRead

AnyClaimRead = ClaimRead | CustomerClaimRead


# --- finding and checking a claim -----------------------------------------------------


def find_claim(session: Session, claim_id: uuid.UUID, user: User, lock: bool = False) -> Claim:
    query = select(Claim).where(Claim.id == claim_id)
    if lock:
        query = query.with_for_update()  # two clicks on "Submit" cannot both pass the check
    claim = session.scalars(query).first()
    # 404 also for someone else's claim, so customers cannot probe which claims exist.
    if claim is None or not (user.is_staff or claim.policy_number in user.policies):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "claim not found")
    return claim


def require_customer(user: User) -> None:
    """``find_claim`` already checked that the claim is theirs."""
    if user.is_staff:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "only the customer can do this")


def require_status(claim: Claim, *allowed: ClaimStatus) -> None:
    if claim.status not in allowed:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"not possible while the claim is {claim.status.value}"
        )


def estimate_of(session: Session, claim_id: uuid.UUID) -> list[EstimateLine]:
    query = select(EstimateLine).where(EstimateLine.claim_id == claim_id).order_by(EstimateLine.id)
    return list(session.scalars(query))


def latest_recommendation(session: Session, claim_id: uuid.UUID) -> Recommendation | None:
    query = (
        select(Recommendation)
        .where(Recommendation.claim_id == claim_id)
        .order_by(Recommendation.version.desc())
        .limit(1)
    )
    return session.scalars(query).first()


# --- changing a claim -----------------------------------------------------------------


def replace_estimate(
    session: Session, claim_id: uuid.UUID, lines: Iterable[Mapping[str, Any]]
) -> None:
    """The new lines, typed in or read from a PDF, take the place of all the old ones."""
    session.execute(delete(EstimateLine).where(EstimateLine.claim_id == claim_id))
    session.add_all(EstimateLine(claim_id=claim_id, **line) for line in lines)
    session.flush()


def record(
    session: Session, claim_id: uuid.UUID, user: User, action: str, detail: dict[str, Any]
) -> None:
    """One audit row, saved with the rest of the caller's transaction. ``detail`` holds IDs
    and fixed codes only, never what a person typed: the row can never be deleted, and the
    database refuses any other key (migration 0007)."""
    _remember_name(session, user)
    session.add(AuditEvent(claim_id=claim_id, actor=user.actor, action=action, detail=detail))


def _remember_name(session: Session, user: User) -> None:
    """The history stores the person's id; this keeps the name that goes with it."""
    query = insert(Person).values(id=user.id, name=user.name)
    session.execute(
        query.on_conflict_do_update(
            index_elements=[Person.id],
            set_={"name": query.excluded.name},
            where=Person.name.is_distinct_from(query.excluded.name),  # no write when unchanged
        )
    )


def queue_job(
    session: Session,
    claim: Claim,
    kind: str,
    payload: dict[str, Any],
    user: User,
    action: str,
    codes: dict[str, Any] | None = None,
) -> None:
    """Job and audit row in the same transaction as the change: all three or none.

    What the person wrote is in the job, which is deleted with the claim. The audit row gets
    the job's id, and ``codes``: what else the permanent log should say about this action."""
    detail = codes or {}
    if kind == "resume":
        # Ties the answer to the pause it answers (see the worker's run_job).
        interrupt_id = _latest_pause(session, claim).get("interrupt_id")
        payload = {**payload, "interrupt_id": interrupt_id}
        detail = {**detail, "interrupt_id": interrupt_id}
    job = ClaimJob(claim_id=claim.id, kind=kind, payload=jsonable_encoder(payload))
    session.add(job)
    session.flush()  # gets the id, still inside the transaction
    record(session, claim.id, user, action, {**detail, "job_id": job.id})
    session.commit()
    session.refresh(claim)


def _latest_pause(session: Session, claim: Claim) -> dict[str, Any]:
    """What the claim last waited for: the worker writes a ``waiting_...`` audit row with
    the pause's id and, for a question, the missing documents."""
    query = (
        select(AuditEvent.detail)
        .where(AuditEvent.claim_id == claim.id, AuditEvent.action.startswith("waiting_"))
        .order_by(AuditEvent.id.desc())
        .limit(1)
    )
    return dict(session.scalar(query) or {})


# --- showing a claim ------------------------------------------------------------------


def with_names(session: Session, events: Iterable[AuditEvent]) -> list[AuditEventRead]:
    """History rows as people read them: ``handler:EMP-001`` becomes ``handler:adrian``. The
    worker, and a person whose name was removed, stay as they are stored."""
    rows = [AuditEventRead.model_validate(event) for event in events]
    ids = {row.actor.partition(":")[2] for row in rows}
    people = session.scalars(select(Person).where(Person.id.in_(ids)))
    names = {person.id: person.name for person in people}
    for row in rows:
        role, _, person_id = row.actor.partition(":")
        if person_id in names:
            row.actor = f"{role}:{names[person_id]}"
    return rows


def present(session: Session, claim: Claim, user: User) -> AnyClaimRead:
    """The claim as this person may see it: customers never get the internal status."""
    extra = {
        "question": _open_question(session, claim),
        "last_error": _last_error(session, claim),
    }
    everything = ClaimRead.model_validate(claim).model_copy(update=extra)
    if user.is_staff:
        return everything
    return CustomerClaimRead.model_validate(everything, from_attributes=True)


def _open_question(session: Session, claim: Claim) -> list[str] | None:
    if claim.status != ClaimStatus.WAITING_FOR_CUSTOMER:
        return None
    return [str(item) for item in _latest_pause(session, claim).get("missing", [])]


def _last_error(session: Session, claim: Claim) -> str | None:
    """Why the worker gave up on the claim, for the staff member who runs it again."""
    if claim.status != ClaimStatus.NEEDS_ATTENTION:
        return None
    query = (
        select(ClaimJob.last_error)
        .where(ClaimJob.claim_id == claim.id, ClaimJob.status == "failed")
        .order_by(ClaimJob.id.desc())
        .limit(1)
    )
    return session.scalar(query)
