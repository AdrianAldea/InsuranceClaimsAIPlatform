"""The claim workflow: what people send to the agents, and what the agents produced.

No endpoint runs an agent itself: each one checks who is asking and the claim's status,
writes the person's input, adds an audit row and queues a job for the worker, in one
transaction. The worker does the slow work, so every request returns at once
(``202 Accepted``).
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from claims_api.auth import CurrentUser, Decider, Specialist, Staff, User
from claims_api.claim_service import (
    AnyClaimRead,
    estimate_of,
    find_claim,
    latest_recommendation,
    present,
    queue_job,
    replace_estimate,
    require_customer,
    require_status,
    with_names,
)
from claims_api.db import SessionDep
from claims_api.models import (
    AgentRun,
    AuditEvent,
    ClaimFile,
    ClaimStatus,
    Decision,
    EstimateLine,
    Recommendation,
)
from claims_api.schemas import (
    AgentRunRead,
    AnswersIn,
    AuditEventRead,
    ClaimRead,
    DecisionIn,
    RecommendationRead,
    SpecialistIn,
)

router = APIRouter(prefix="/claims", tags=["claims"])


# --- what people send -----------------------------------------------------------------


@router.post(
    "/{claim_id}/submit", response_model=AnyClaimRead, status_code=status.HTTP_202_ACCEPTED
)
def submit_claim(claim_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> AnyClaimRead:
    """Start the agents for a draft claim."""
    claim = find_claim(session, claim_id, user, lock=True)
    require_customer(user)
    require_status(claim, ClaimStatus.DRAFT)
    if claim.amount_claimed <= 0 and not _has_unread_estimate(session, claim_id):
        raise HTTPException(status.HTTP_409_CONFLICT, "add the repair estimate first")
    claim.status = ClaimStatus.SUBMITTED
    claim.customer_id = user.id
    queue_job(session, claim, "start", {}, user, action="submitted")
    return present(session, claim, user)


@router.post(
    "/{claim_id}/answers", response_model=AnyClaimRead, status_code=status.HTTP_202_ACCEPTED
)
def answer_question(
    claim_id: uuid.UUID, body: AnswersIn, user: CurrentUser, session: SessionDep
) -> AnyClaimRead:
    """The customer answers the workflow's question; the claim continues."""
    claim = find_claim(session, claim_id, user, lock=True)
    require_customer(user)
    require_status(claim, ClaimStatus.WAITING_FOR_CUSTOMER)
    if body.estimate:
        replace_estimate(session, claim_id, [line.model_dump() for line in body.estimate])
    claim.documents = sorted({*claim.documents, *body.documents})
    claim.status = ClaimStatus.IN_PROGRESS
    payload = {
        "text": body.text,
        "documents": claim.documents,
        # The workflow gets the current estimate, typed in or read from an uploaded PDF.
        "estimate": [_workflow_line(line) for line in estimate_of(session, claim_id)],
    }
    queue_job(session, claim, "resume", payload, user, action="answered")
    return present(session, claim, user)


@router.post(
    "/{claim_id}/specialist", response_model=ClaimRead, status_code=status.HTTP_202_ACCEPTED
)
def specialist_finding(
    claim_id: uuid.UUID, body: SpecialistIn, user: Specialist, session: SessionDep
) -> AnyClaimRead:
    """The fraud specialist's finding. It informs the decision; it never decides alone."""
    claim = find_claim(session, claim_id, user, lock=True)
    require_status(claim, ClaimStatus.WITH_SPECIALIST)
    claim.status = ClaimStatus.IN_PROGRESS
    payload = {**body.model_dump(), "user": user.name}
    queue_job(session, claim, "resume", payload, user, action="specialist_finding")
    return present(session, claim, user)


@router.post("/{claim_id}/decision", response_model=ClaimRead, status_code=status.HTTP_202_ACCEPTED)
def decide(
    claim_id: uuid.UUID, body: DecisionIn, user: Decider, session: SessionDep
) -> AnyClaimRead:
    """Approve, change or reject, based on one recommendation version."""
    claim = find_claim(session, claim_id, user, lock=True)
    require_status(claim, ClaimStatus.READY_FOR_DECISION)
    _check_decision(
        body, user, latest_recommendation(session, claim_id), estimate_of(session, claim_id)
    )
    session.add(
        Decision(claim_id=claim_id, user_name=user.name, role=user.role, **body.model_dump())
    )
    claim.status = ClaimStatus.IN_PROGRESS
    payload = {**body.model_dump(), "user": user.name, "role": user.role}
    codes = body.model_dump(include={"recommendation_version", "reason_code", "removed_line_ids"})
    if body.cover_type:
        codes["cover_type"] = body.cover_type
    queue_job(
        session, claim, "resume", payload, user, action=f"decision_{body.action}", codes=codes
    )
    return present(session, claim, user)


@router.post("/{claim_id}/retry", response_model=ClaimRead, status_code=status.HTTP_202_ACCEPTED)
def retry_claim(claim_id: uuid.UUID, user: Decider, session: SessionDep) -> AnyClaimRead:
    """Run a claim again after the worker gave up on it (needs_attention), for example
    when the model was not running. It continues from the last finished step."""
    claim = find_claim(session, claim_id, user, lock=True)
    require_status(claim, ClaimStatus.NEEDS_ATTENTION)
    claim.status = ClaimStatus.IN_PROGRESS
    queue_job(session, claim, "continue", {}, user, action="retried")
    return present(session, claim, user)


# --- what the agents produced (staff only) --------------------------------------------


@router.get("/{claim_id}/recommendation", response_model=RecommendationRead)
def get_recommendation(claim_id: uuid.UUID, user: Staff, session: SessionDep) -> Recommendation:
    find_claim(session, claim_id, user)
    latest = latest_recommendation(session, claim_id)
    if latest is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no recommendation yet")
    return latest


@router.get("/{claim_id}/audit", response_model=list[AuditEventRead])
def get_audit(claim_id: uuid.UUID, user: Staff, session: SessionDep) -> list[AuditEventRead]:
    """The full history, oldest first. Staff only: it shows internal steps."""
    find_claim(session, claim_id, user)
    query = select(AuditEvent).where(AuditEvent.claim_id == claim_id).order_by(AuditEvent.id)
    return with_names(session, session.scalars(query))


@router.get("/{claim_id}/agent-runs", response_model=list[AgentRunRead])
def get_agent_runs(claim_id: uuid.UUID, user: Staff, session: SessionDep) -> list[AgentRun]:
    """Every model call for this claim: step, model, tokens and time."""
    find_claim(session, claim_id, user)
    query = select(AgentRun).where(AgentRun.claim_id == claim_id).order_by(AgentRun.id)
    return list(session.scalars(query))


# --- rules ----------------------------------------------------------------------------


def allowed_actions(coverage: dict[str, Any]) -> set[str]:
    """Approve pays the agents' proposal, so it needs "covered". When the policy was in
    force, a person may correct any other answer with "change" (with a reason; the
    team-lead limit is checked on the final amount). A cancelled, lapsed or unknown
    policy can only be rejected."""
    if coverage.get("policy_status") != "active":
        return {"reject"}
    if coverage.get("answer") == "covered":
        return {"approve", "change", "reject"}
    return {"change", "reject"}


def _check_decision(
    body: DecisionIn, user: User, latest: Recommendation | None, estimate: list[EstimateLine]
) -> None:
    """Refuse a decision that this person may not make on this claim."""
    if latest is None or latest.version != body.recommendation_version:
        # The recommendation changed since the person looked: they must look again.
        raise HTTPException(status.HTTP_409_CONFLICT, "the recommendation has changed")
    if latest.decided_by_role == "team_lead" and user.role != "team_lead":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "a team lead must decide this claim")
    if body.action not in allowed_actions(latest.coverage):
        answer = latest.coverage.get("answer") or "not assessed"
        policy = latest.coverage.get("policy_status") or "unknown"
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"cannot {body.action}: coverage is {answer}, policy is {policy}",
        )
    # Only "change" may name lines (see DecisionIn), so this is empty for the others.
    if unknown := set(body.removed_line_ids) - {line.line_id for line in estimate}:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"unknown estimate lines {sorted(unknown)}"
        )


def _has_unread_estimate(session: Session, claim_id: uuid.UUID) -> bool:
    """A scanned estimate has no amount until the worker has read it."""
    query = select(ClaimFile.id).where(
        ClaimFile.claim_id == claim_id,
        ClaimFile.kind == "repair_estimate",
        ClaimFile.read_status == "waiting",
    )
    return session.scalar(query.limit(1)) is not None


def _workflow_line(line: EstimateLine) -> dict[str, str]:
    """An estimate line as the worker's state holds it: money as text, never as a float."""
    return {
        "id": line.line_id,
        "description": line.description,
        "net": str(line.net),
        "vat": str(line.vat),
        "betterment": str(line.betterment),
    }
