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
from sqlalchemy.orm import Session

from claims_api.auth import User
from claims_api.models import (
    AuditEvent,
    Claim,
    ClaimJob,
    ClaimStatus,
    EstimateLine,
    Recommendation,
)
from claims_api.schemas import ClaimRead, CustomerClaimRead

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
    """One audit row, saved with the rest of the caller's transaction."""
    session.add(AuditEvent(claim_id=claim_id, actor=user.actor, action=action, detail=detail))


def queue_job(
    session: Session, claim: Claim, kind: str, payload: dict[str, Any], user: User, action: str
) -> None:
    """Job and audit row in the same transaction as the change: all three or none."""
    if kind == "resume":
        # Ties the answer to the pause it answers (see the worker's run_job).
        payload = {**payload, "interrupt_id": _latest_pause(session, claim).get("interrupt_id")}
    detail: dict[str, Any] = jsonable_encoder(payload)
    session.add(ClaimJob(claim_id=claim.id, kind=kind, payload=detail))
    record(session, claim.id, user, action, detail)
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


def present(session: Session, claim: Claim, user: User) -> AnyClaimRead:
    """The claim as this person may see it: customers never get the internal status."""
    question = _open_question(session, claim)
    everything = ClaimRead.model_validate(claim).model_copy(update={"question": question})
    if user.is_staff:
        return everything
    return CustomerClaimRead.model_validate(everything, from_attributes=True)


def _open_question(session: Session, claim: Claim) -> list[str] | None:
    if claim.status != ClaimStatus.WAITING_FOR_CUSTOMER:
        return None
    return [str(item) for item in _latest_pause(session, claim).get("missing", [])]
