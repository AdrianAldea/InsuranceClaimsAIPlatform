"""Claim endpoints.

Week 1: create, read and list. Week 3: the workflow endpoints. None of them runs an agent
itself: each one checks the claim's status, writes the person's input, adds an audit row
and queues a job for the worker, in one transaction. The worker does the slow work, so
every request returns at once (``202 Accepted``).
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator, Sequence
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.sse import EventSourceResponse, ServerSentEvent
from sqlalchemy import select
from sqlalchemy.orm import Session

from claims_api.db import get_session, session_factory
from claims_api.models import (
    AuditEvent,
    Claim,
    ClaimJob,
    ClaimStatus,
    Decision,
    EstimateLine,
    Recommendation,
)
from claims_api.schemas import (
    AnswersIn,
    AuditEventRead,
    ClaimCreate,
    ClaimRead,
    DecisionIn,
    EstimateLineIn,
    RecommendationRead,
    SpecialistIn,
)

router = APIRouter(prefix="/claims", tags=["claims"])

# Annotated[Session, Depends(get_session)] is FastAPI's dependency injection: the
# parameter is filled by calling get_session for every request.
SessionDep = Annotated[Session, Depends(get_session)]

FINAL = {ClaimStatus.APPROVED, ClaimStatus.REJECTED, ClaimStatus.WITHDRAWN, ClaimStatus.CLOSED}


@router.post("", response_model=ClaimRead, status_code=status.HTTP_201_CREATED)
def create_claim(body: ClaimCreate, session: SessionDep) -> Claim:
    """Create a draft claim. Agents do not start until the claim is submitted."""
    claim = Claim(**body.model_dump(exclude={"estimate"}))
    claim.documents = list(body.documents)
    session.add(claim)
    session.flush()  # gets the id, still inside the transaction
    session.add_all(_lines(claim.id, body.estimate))
    session.commit()
    session.refresh(claim)  # loads the number and timestamps set by the database
    return claim


@router.get("/{claim_id}", response_model=ClaimRead)
def get_claim(claim_id: uuid.UUID, session: SessionDep) -> Claim:
    claim = session.get(Claim, claim_id)
    if claim is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "claim not found")
    return claim


@router.get("", response_model=list[ClaimRead])
def list_claims(
    session: SessionDep, limit: Annotated[int, Query(ge=1, le=100)] = 20
) -> list[Claim]:
    """Newest claims first. Access rules per role arrive with sign-in in week 4."""
    query = select(Claim).order_by(Claim.created_at.desc(), Claim.number.desc()).limit(limit)
    return list(session.scalars(query))


@router.get("/{claim_id}/estimate", response_model=list[EstimateLineIn])
def get_estimate(claim_id: uuid.UUID, session: SessionDep) -> list[EstimateLine]:
    _claim(session, claim_id)
    query = select(EstimateLine).where(EstimateLine.claim_id == claim_id).order_by(EstimateLine.id)
    return list(session.scalars(query))


# --- The workflow (week 3) ---------------------------------------------------------


@router.post("/{claim_id}/submit", response_model=ClaimRead, status_code=status.HTTP_202_ACCEPTED)
def submit_claim(claim_id: uuid.UUID, session: SessionDep) -> Claim:
    """Start the agents for a draft claim."""
    claim = _claim(session, claim_id, lock=True)
    _expect(claim, {ClaimStatus.DRAFT})
    claim.status = ClaimStatus.SUBMITTED
    _queue(session, claim, "start", {}, actor="customer", action="submitted")
    return claim


@router.post("/{claim_id}/answers", response_model=ClaimRead, status_code=status.HTTP_202_ACCEPTED)
def answer_question(claim_id: uuid.UUID, body: AnswersIn, session: SessionDep) -> Claim:
    """The customer answers the workflow's question; the claim continues."""
    claim = _claim(session, claim_id, lock=True)
    _expect(claim, {ClaimStatus.WAITING_FOR_CUSTOMER})
    if body.estimate:
        # A new estimate replaces the old one, in the table and in the workflow.
        session.query(EstimateLine).filter(EstimateLine.claim_id == claim_id).delete()
        session.add_all(_lines(claim_id, body.estimate))
    claim.documents = sorted({*claim.documents, *body.documents})
    claim.status = ClaimStatus.IN_PROGRESS
    payload = {
        "text": body.text,
        "documents": list(body.documents),
        "estimate": [
            {
                "id": line.line_id,
                "description": line.description,
                "net": str(line.net),
                "vat": str(line.vat),
                "betterment": str(line.betterment),
            }
            for line in body.estimate
        ],
    }
    _queue(session, claim, "resume", payload, actor="customer", action="answered")
    return claim


@router.post(
    "/{claim_id}/specialist", response_model=ClaimRead, status_code=status.HTTP_202_ACCEPTED
)
def specialist_finding(claim_id: uuid.UUID, body: SpecialistIn, session: SessionDep) -> Claim:
    """The fraud specialist's finding. It informs the decision; it never decides alone."""
    claim = _claim(session, claim_id, lock=True)
    _expect(claim, {ClaimStatus.WITH_SPECIALIST})
    claim.status = ClaimStatus.IN_PROGRESS
    _queue(
        session, claim, "resume", body.model_dump(), actor=f"specialist:{body.user}",
        action="specialist_finding",
    )  # fmt: skip
    return claim


@router.post("/{claim_id}/decision", response_model=ClaimRead, status_code=status.HTTP_202_ACCEPTED)
def decide(claim_id: uuid.UUID, body: DecisionIn, session: SessionDep) -> Claim:
    """Approve, change or reject, based on one recommendation version."""
    claim = _claim(session, claim_id, lock=True)
    _expect(claim, {ClaimStatus.READY_FOR_DECISION})
    latest = _latest_recommendation(session, claim_id)
    if latest is None or latest.version != body.recommendation_version:
        # The recommendation changed since the person looked: they must look again.
        raise HTTPException(status.HTTP_409_CONFLICT, "the recommendation has changed")
    if latest.decided_by_role == "team_lead" and body.role != "team_lead":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "a team lead must decide this claim")
    if body.action == "change":
        known = set(
            session.scalars(select(EstimateLine.line_id).where(EstimateLine.claim_id == claim_id))
        )
        if unknown := set(body.removed_line_ids) - known:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, f"unknown estimate lines {sorted(unknown)}"
            )

    session.add(
        Decision(
            claim_id=claim_id,
            recommendation_version=body.recommendation_version,
            user_name=body.user,
            role=body.role,
            action=body.action,
            reason_code=body.reason_code,
            reason=body.reason,
            removed_line_ids=body.removed_line_ids,
        )
    )
    claim.status = ClaimStatus.IN_PROGRESS
    _queue(
        session, claim, "resume", body.model_dump(), actor=f"{body.role}:{body.user}",
        action=f"decision_{body.action}",
    )  # fmt: skip
    return claim


@router.get("/{claim_id}/recommendation", response_model=RecommendationRead)
def get_recommendation(claim_id: uuid.UUID, session: SessionDep) -> Recommendation:
    _claim(session, claim_id)
    latest = _latest_recommendation(session, claim_id)
    if latest is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no recommendation yet")
    return latest


@router.get("/{claim_id}/audit", response_model=list[AuditEventRead])
def get_audit(claim_id: uuid.UUID, session: SessionDep) -> list[AuditEvent]:
    """The full history, oldest first."""
    _claim(session, claim_id)
    query = select(AuditEvent).where(AuditEvent.claim_id == claim_id).order_by(AuditEvent.id)
    return list(session.scalars(query))


@router.get("/{claim_id}/events", response_class=EventSourceResponse)
async def claim_events(
    claim_id: uuid.UUID, timeout_seconds: Annotated[int, Query(ge=1, le=3600)] = 300
) -> AsyncIterator[ServerSentEvent]:
    """Live updates (Server-Sent Events): one event per finished step and per status change.

    The browser listens with ``new EventSource(url)``. This version polls the database once
    a second; PostgreSQL LISTEN/NOTIFY can replace the polling later without changing
    what the browser receives.
    """
    last_status: str | None = None
    last_event = 0
    for _ in range(timeout_seconds):
        current, events = await asyncio.to_thread(_read_progress, claim_id, last_event)
        if current is None:
            yield ServerSentEvent(event="error", data={"detail": "claim not found"})
            return
        for event in events:
            last_event = event["id"]
            yield ServerSentEvent(event="step", id=str(event["id"]), data=event)
        if current != last_status:
            last_status = current
            yield ServerSentEvent(event="status", data={"status": current})
        if ClaimStatus(current) in FINAL:
            return
        await asyncio.sleep(1)


# --- helpers --------------------------------------------------------------------------


def _claim(session: Session, claim_id: uuid.UUID, lock: bool = False) -> Claim:
    query = select(Claim).where(Claim.id == claim_id)
    if lock:
        query = query.with_for_update()  # two clicks on "Submit" cannot both pass the check
    claim = session.scalars(query).first()
    if claim is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "claim not found")
    return claim


def _expect(claim: Claim, allowed: set[ClaimStatus]) -> None:
    if claim.status not in allowed:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"not possible while the claim is {claim.status.value}"
        )


def _queue(
    session: Session, claim: Claim, kind: str, payload: dict[str, Any], actor: str, action: str
) -> None:
    """Job and audit row in the same transaction as the change: all three or none."""
    session.add(ClaimJob(claim_id=claim.id, kind=kind, payload=_jsonable(payload)))
    session.add(
        AuditEvent(claim_id=claim.id, actor=actor, action=action, detail=_jsonable(payload))
    )
    session.commit()
    session.refresh(claim)


def _jsonable(payload: dict[str, Any]) -> dict[str, Any]:
    from fastapi.encoders import jsonable_encoder

    result: dict[str, Any] = jsonable_encoder(payload)
    return result


def _lines(claim_id: uuid.UUID, lines: Sequence[EstimateLineIn]) -> list[EstimateLine]:
    return [EstimateLine(claim_id=claim_id, **line.model_dump()) for line in lines]


def _latest_recommendation(session: Session, claim_id: uuid.UUID) -> Recommendation | None:
    query = (
        select(Recommendation)
        .where(Recommendation.claim_id == claim_id)
        .order_by(Recommendation.version.desc())
        .limit(1)
    )
    return session.scalars(query).first()


def _read_progress(claim_id: uuid.UUID, after: int) -> tuple[str | None, list[dict[str, Any]]]:
    with session_factory()() as session:
        claim = session.get(Claim, claim_id)
        if claim is None:
            return None, []
        query = (
            select(AuditEvent)
            .where(AuditEvent.claim_id == claim_id, AuditEvent.id > after)
            .order_by(AuditEvent.id)
        )
        events = [
            {"id": e.id, "actor": e.actor, "action": e.action, "at": e.created_at.isoformat()}
            for e in session.scalars(query)
        ]
        return claim.status.value, events
