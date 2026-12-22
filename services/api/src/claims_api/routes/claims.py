"""Claim endpoints.

Week 1: create, read and list. Week 3: the workflow endpoints. Week 4: signed-in test
users, PDF upload and model-call records.

No endpoint runs an agent itself: each one checks who is asking and the claim's status,
writes the person's input, adds an audit row and queues a job for the worker, in one
transaction. The worker does the slow work, so every request returns at once
(``202 Accepted``).
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator, Sequence
from decimal import Decimal
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from fastapi.encoders import jsonable_encoder
from fastapi.sse import EventSourceResponse, ServerSentEvent
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from claims_api.auth import CurrentUser, User, require
from claims_api.db import get_session, session_factory
from claims_api.documents import DocumentError, parse_estimate, read_pdf
from claims_api.models import (
    AgentRun,
    AuditEvent,
    Claim,
    ClaimFile,
    ClaimJob,
    ClaimStatus,
    Decision,
    EstimateLine,
    Recommendation,
)
from claims_api.schemas import (
    CUSTOMER_STATUS,
    AgentRunRead,
    AnswersIn,
    AuditEventRead,
    ClaimCreate,
    ClaimRead,
    CustomerClaimRead,
    DecisionIn,
    DocumentType,
    EstimateLineIn,
    FileRead,
    RecommendationRead,
    SpecialistIn,
)

router = APIRouter(prefix="/claims", tags=["claims"])

# Annotated[Session, Depends(get_session)] is FastAPI's dependency injection: the
# parameter is filled by calling get_session for every request.
SessionDep = Annotated[Session, Depends(get_session)]
Staff = Annotated[User, Depends(require("handler", "team_lead", "specialist"))]
Decider = Annotated[User, Depends(require("handler", "team_lead"))]
Specialist = Annotated[User, Depends(require("specialist"))]
AnyClaimRead = ClaimRead | CustomerClaimRead

FINAL = {ClaimStatus.APPROVED, ClaimStatus.REJECTED, ClaimStatus.WITHDRAWN, ClaimStatus.CLOSED}
UPLOAD_ALLOWED = {ClaimStatus.DRAFT, ClaimStatus.WAITING_FOR_CUSTOMER}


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


@router.post("", response_model=AnyClaimRead, status_code=status.HTTP_201_CREATED)
def create_claim(body: ClaimCreate, user: CurrentUser, session: SessionDep) -> AnyClaimRead:
    """Create a draft claim. Customers only on their own policies; staff for anyone (a
    claim reported by phone). Agents do not start until the claim is submitted."""
    if not user.is_staff and body.policy_number not in user.policies:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "not your policy")
    claim = Claim(**body.model_dump(exclude={"estimate"}))
    claim.documents = list(body.documents)
    session.add(claim)
    session.flush()  # gets the id, still inside the transaction
    session.add_all(_lines(claim.id, body.estimate))
    session.commit()
    session.refresh(claim)  # loads the number and timestamps set by the database
    return _present(session, claim, user)


@router.get("/{claim_id}", response_model=AnyClaimRead)
def get_claim(claim_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> AnyClaimRead:
    return _present(session, _claim(session, claim_id, user), user)


@router.get("", response_model=list[AnyClaimRead])
def list_claims(
    user: CurrentUser, session: SessionDep, limit: Annotated[int, Query(ge=1, le=100)] = 20
) -> list[AnyClaimRead]:
    """Newest claims first. Customers see only claims on their own policies."""
    query = select(Claim).order_by(Claim.created_at.desc(), Claim.number.desc()).limit(limit)
    if not user.is_staff:
        query = query.where(Claim.policy_number.in_(user.policies))
    return [_present(session, claim, user) for claim in session.scalars(query)]


@router.delete("/{claim_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_draft(claim_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    """The customer deletes a draft they no longer want, for example after a refused PDF.
    Only drafts: a submitted claim is kept. Its audit rows stay (they have no foreign key)."""
    claim = _claim(session, claim_id, user, lock=True)
    _owner_only(claim, user)
    _expect(claim, {ClaimStatus.DRAFT})
    session.add(
        AuditEvent(claim_id=claim_id, actor=_actor(user), action="draft_deleted", detail={})
    )
    session.delete(claim)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{claim_id}/estimate", response_model=list[EstimateLineIn])
def get_estimate(claim_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> list[EstimateLine]:
    _claim(session, claim_id, user)
    return _estimate(session, claim_id)


# --- Files (week 4) -------------------------------------------------------------------


@router.post("/{claim_id}/files", response_model=FileRead, status_code=status.HTTP_201_CREATED)
def upload_file(
    claim_id: uuid.UUID,
    user: CurrentUser,
    session: SessionDep,
    kind: Annotated[DocumentType, Form()],
    file: Annotated[UploadFile, File()],
) -> ClaimFile:
    """Upload a PDF. A repair estimate replaces the claim's estimate lines with the ones
    read from the file, after checking them against the estimate's total.

    A plain ``def``, not ``async def``: FastAPI runs it in its thread pool, so waiting for
    the claim's row lock or reading a big file never blocks other requests."""
    claim = _claim(session, claim_id, user, lock=True)
    _owner_only(claim, user)
    _expect(claim, UPLOAD_ALLOWED)
    content = file.file.read(5 * 1024 * 1024 + 1)
    try:
        pdf = read_pdf(content)
        parsed = parse_estimate(pdf.text) if kind == "repair_estimate" else []
    except DocumentError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
    if session.scalar(
        select(ClaimFile.id).where(ClaimFile.claim_id == claim_id, ClaimFile.sha256 == pdf.sha256)
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "this file was already uploaded")

    stored = ClaimFile(
        claim_id=claim_id,
        kind=kind,
        file_name=(file.filename or "document.pdf").replace("\x00", "")[:255] or "document.pdf",
        content_type="application/pdf",
        size_bytes=len(content),
        page_count=pdf.pages,
        sha256=pdf.sha256,
        text=pdf.text,
        content=content,
    )
    session.add(stored)
    if parsed:
        session.execute(delete(EstimateLine).where(EstimateLine.claim_id == claim_id))
        session.add_all(
            EstimateLine(
                claim_id=claim_id,
                line_id=p.line_id,
                description=p.description,
                net=p.net,
                vat=p.vat,
            )
            for p in parsed
        )
        total = sum((p.net + p.vat for p in parsed), Decimal(0))
        if claim.status == ClaimStatus.DRAFT:
            claim.amount_claimed = total
    claim.documents = sorted({*claim.documents, kind})
    detail = {"kind": kind, "file": stored.file_name, "pages": pdf.pages, "lines": len(parsed)}
    session.add(
        AuditEvent(claim_id=claim_id, actor=_actor(user), action="file_uploaded", detail=detail)
    )
    session.commit()
    session.refresh(stored)
    return stored


@router.get("/{claim_id}/files", response_model=list[FileRead])
def list_files(claim_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> list[ClaimFile]:
    _claim(session, claim_id, user)
    query = select(ClaimFile).where(ClaimFile.claim_id == claim_id).order_by(ClaimFile.id)
    return list(session.scalars(query))


@router.get("/{claim_id}/files/{file_id}")
def download_file(
    claim_id: uuid.UUID, file_id: int, user: CurrentUser, session: SessionDep
) -> Response:
    _claim(session, claim_id, user)
    stored = session.get(ClaimFile, file_id)
    if stored is None or stored.claim_id != claim_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")
    # HTTP headers are Latin-1: a name like "declarație.pdf" goes in filename* (RFC 6266),
    # with a plain ASCII fallback for old clients.
    ascii_name = stored.file_name.encode("ascii", "replace").decode().replace('"', "_")
    disposition = f"inline; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(stored.file_name)}"
    return Response(
        stored.content, media_type="application/pdf", headers={"Content-Disposition": disposition}
    )


# --- The workflow (week 3) ---------------------------------------------------------


@router.post(
    "/{claim_id}/submit", response_model=AnyClaimRead, status_code=status.HTTP_202_ACCEPTED
)
def submit_claim(claim_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> AnyClaimRead:
    """Start the agents for a draft claim."""
    claim = _claim(session, claim_id, user, lock=True)
    _owner_only(claim, user)
    _expect(claim, {ClaimStatus.DRAFT})
    if claim.amount_claimed <= 0:
        raise HTTPException(status.HTTP_409_CONFLICT, "add the repair estimate first")
    claim.status = ClaimStatus.SUBMITTED
    _queue(session, claim, "start", {}, actor=_actor(user), action="submitted")
    return _present(session, claim, user)


@router.post(
    "/{claim_id}/answers", response_model=AnyClaimRead, status_code=status.HTTP_202_ACCEPTED
)
def answer_question(
    claim_id: uuid.UUID, body: AnswersIn, user: CurrentUser, session: SessionDep
) -> AnyClaimRead:
    """The customer answers the workflow's question; the claim continues."""
    claim = _claim(session, claim_id, user, lock=True)
    _owner_only(claim, user)
    _expect(claim, {ClaimStatus.WAITING_FOR_CUSTOMER})
    if body.estimate:
        # A new estimate replaces the old one.
        session.execute(delete(EstimateLine).where(EstimateLine.claim_id == claim_id))
        session.add_all(_lines(claim_id, body.estimate))
        session.flush()
    claim.documents = sorted({*claim.documents, *body.documents})
    claim.status = ClaimStatus.IN_PROGRESS
    payload = {
        "text": body.text,
        "documents": list(claim.documents),
        # The workflow gets the current estimate, typed in or read from an uploaded PDF.
        "estimate": [
            {
                "id": line.line_id,
                "description": line.description,
                "net": str(line.net),
                "vat": str(line.vat),
                "betterment": str(line.betterment),
            }
            for line in _estimate(session, claim_id)
        ],
    }
    _queue(session, claim, "resume", payload, actor=_actor(user), action="answered")
    return _present(session, claim, user)


@router.post(
    "/{claim_id}/specialist", response_model=ClaimRead, status_code=status.HTTP_202_ACCEPTED
)
def specialist_finding(
    claim_id: uuid.UUID, body: SpecialistIn, user: Specialist, session: SessionDep
) -> AnyClaimRead:
    """The fraud specialist's finding. It informs the decision; it never decides alone."""
    claim = _claim(session, claim_id, user, lock=True)
    _expect(claim, {ClaimStatus.WITH_SPECIALIST})
    claim.status = ClaimStatus.IN_PROGRESS
    payload = {**body.model_dump(), "user": user.name}
    _queue(session, claim, "resume", payload, actor=_actor(user), action="specialist_finding")
    return _present(session, claim, user)


@router.post("/{claim_id}/decision", response_model=ClaimRead, status_code=status.HTTP_202_ACCEPTED)
def decide(
    claim_id: uuid.UUID, body: DecisionIn, user: Decider, session: SessionDep
) -> AnyClaimRead:
    """Approve, change or reject, based on one recommendation version."""
    claim = _claim(session, claim_id, user, lock=True)
    _expect(claim, {ClaimStatus.READY_FOR_DECISION})
    latest = _latest_recommendation(session, claim_id)
    if latest is None or latest.version != body.recommendation_version:
        # The recommendation changed since the person looked: they must look again.
        raise HTTPException(status.HTTP_409_CONFLICT, "the recommendation has changed")
    if latest.decided_by_role == "team_lead" and user.role != "team_lead":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "a team lead must decide this claim")
    coverage = latest.coverage or {}
    if body.action not in allowed_actions(coverage):
        answer = coverage.get("answer") or "not assessed"
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"cannot {body.action}: coverage is {answer}, "
            f"policy is {coverage.get('policy_status') or 'unknown'}",
        )
    if body.action == "change":
        known = {line.line_id for line in _estimate(session, claim_id)}
        if unknown := set(body.removed_line_ids) - known:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, f"unknown estimate lines {sorted(unknown)}"
            )

    session.add(
        Decision(
            claim_id=claim_id,
            recommendation_version=body.recommendation_version,
            user_name=user.name,
            role=user.role,
            action=body.action,
            reason_code=body.reason_code,
            reason=body.reason,
            removed_line_ids=body.removed_line_ids,
        )
    )
    claim.status = ClaimStatus.IN_PROGRESS
    payload = {**body.model_dump(), "user": user.name, "role": user.role}
    _queue(session, claim, "resume", payload, actor=_actor(user), action=f"decision_{body.action}")
    return _present(session, claim, user)


@router.post("/{claim_id}/retry", response_model=ClaimRead, status_code=status.HTTP_202_ACCEPTED)
def retry_claim(claim_id: uuid.UUID, user: Decider, session: SessionDep) -> AnyClaimRead:
    """Run a claim again after the worker gave up on it (needs_attention), for example
    when the model was not running. It continues from the last finished step."""
    claim = _claim(session, claim_id, user, lock=True)
    _expect(claim, {ClaimStatus.NEEDS_ATTENTION})
    claim.status = ClaimStatus.IN_PROGRESS
    _queue(session, claim, "continue", {}, actor=_actor(user), action="retried")
    return _present(session, claim, user)


@router.get("/{claim_id}/recommendation", response_model=RecommendationRead)
def get_recommendation(claim_id: uuid.UUID, user: Staff, session: SessionDep) -> Recommendation:
    _claim(session, claim_id, user)
    latest = _latest_recommendation(session, claim_id)
    if latest is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no recommendation yet")
    return latest


@router.get("/{claim_id}/audit", response_model=list[AuditEventRead])
def get_audit(claim_id: uuid.UUID, user: Staff, session: SessionDep) -> list[AuditEvent]:
    """The full history, oldest first. Staff only: it shows internal steps."""
    _claim(session, claim_id, user)
    query = select(AuditEvent).where(AuditEvent.claim_id == claim_id).order_by(AuditEvent.id)
    return list(session.scalars(query))


@router.get("/{claim_id}/agent-runs", response_model=list[AgentRunRead])
def get_agent_runs(claim_id: uuid.UUID, user: Staff, session: SessionDep) -> list[AgentRun]:
    """Every model call for this claim: step, model, tokens and time."""
    _claim(session, claim_id, user)
    query = select(AgentRun).where(AgentRun.claim_id == claim_id).order_by(AgentRun.id)
    return list(session.scalars(query))


def _may_follow(claim_id: uuid.UUID, user: CurrentUser) -> User:
    """Checks access before the live-updates answer starts. Inside the stream it is too late
    for a 404: the browser already has its 200, sees a broken stream and tries for ever.

    Its own short session, not SessionDep: that one stays open until the answer ends, so
    every open claim page would hold a database connection for minutes."""
    with session_factory()() as session:
        _claim(session, claim_id, user)
    return user


@router.get("/{claim_id}/events", response_class=EventSourceResponse)
async def claim_events(
    claim_id: uuid.UUID,
    user: Annotated[User, Depends(_may_follow)],
    timeout_seconds: Annotated[int, Query(ge=1, le=3600)] = 300,
    last_event_id: Annotated[int, Header(ge=0)] = 0,
) -> AsyncIterator[ServerSentEvent]:
    """Live updates (Server-Sent Events). Staff get one event per finished step and per
    status change; customers only their customer-facing status.

    The browser listens with ``new EventSource(url + "?token=...")``. This version polls the
    database once a second; PostgreSQL LISTEN/NOTIFY can replace that later.
    """
    last_status: str | None = None
    # On a reconnect the browser sends Last-Event-ID: send only the steps after it.
    last_event = last_event_id
    for _ in range(timeout_seconds):
        current, events = await asyncio.to_thread(_read_progress, claim_id, last_event)
        if current is None:
            return
        if user.is_staff:
            for event in events:
                yield ServerSentEvent(event="step", id=str(event["id"]), data=event)
        if events:
            last_event = events[-1]["id"]
        shown = current if user.is_staff else CUSTOMER_STATUS[ClaimStatus(current)]
        if shown != last_status:
            last_status = shown
            yield ServerSentEvent(event="status", data={"status": shown})
        if ClaimStatus(current) in FINAL:
            # Tells the browser to close the stream; otherwise EventSource reconnects.
            yield ServerSentEvent(event="end", data={"status": shown})
            return
        await asyncio.sleep(1)


# --- helpers --------------------------------------------------------------------------


def _claim(session: Session, claim_id: uuid.UUID, user: User, lock: bool = False) -> Claim:
    query = select(Claim).where(Claim.id == claim_id)
    if lock:
        query = query.with_for_update()  # two clicks on "Submit" cannot both pass the check
    claim = session.scalars(query).first()
    # 404 also for someone else's claim, so customers cannot probe which claims exist.
    if claim is None or not (user.is_staff or claim.policy_number in user.policies):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "claim not found")
    return claim


def _owner_only(claim: Claim, user: User) -> None:
    if user.is_staff:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "only the customer can do this")


def _expect(claim: Claim, allowed: set[ClaimStatus]) -> None:
    if claim.status not in allowed:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"not possible while the claim is {claim.status.value}"
        )


def _actor(user: User) -> str:
    return f"{user.role}:{user.name}"


def _queue(
    session: Session, claim: Claim, kind: str, payload: dict[str, Any], actor: str, action: str
) -> None:
    """Job and audit row in the same transaction as the change: all three or none."""
    if kind == "resume":
        # Ties the answer to the pause it answers (see the worker's run_job).
        payload = {**payload, "interrupt_id": _open_pause_id(session, claim)}
    detail: dict[str, Any] = jsonable_encoder(payload)
    session.add(ClaimJob(claim_id=claim.id, kind=kind, payload=detail))
    session.add(AuditEvent(claim_id=claim.id, actor=actor, action=action, detail=detail))
    session.commit()
    session.refresh(claim)


def _present(session: Session, claim: Claim, user: User) -> AnyClaimRead:
    question = _open_question(session, claim)
    if user.is_staff:
        return ClaimRead.model_validate(claim).model_copy(update={"question": question})
    return CustomerClaimRead(
        id=claim.id,
        reference=claim.reference,
        customer_status=CUSTOMER_STATUS[claim.status],
        policy_number=claim.policy_number,
        incident_date=claim.incident_date,
        description=claim.description,
        amount_claimed=claim.amount_claimed,
        documents=claim.documents,
        amount_approved=claim.amount_approved,
        decision_letter=claim.decision_letter,
        question=question,
        created_at=claim.created_at,
    )


def _open_question(session: Session, claim: Claim) -> list[str] | None:
    if claim.status != ClaimStatus.WAITING_FOR_CUSTOMER:
        return None
    query = (
        select(AuditEvent.detail)
        .where(AuditEvent.claim_id == claim.id, AuditEvent.action == "waiting_question")
        .order_by(AuditEvent.id.desc())
        .limit(1)
    )
    detail = session.scalar(query) or {}
    missing = detail.get("missing", [])
    return [str(m) for m in missing] if isinstance(missing, list) else []


def _open_pause_id(session: Session, claim: Claim) -> str | None:
    query = (
        select(AuditEvent.detail)
        .where(AuditEvent.claim_id == claim.id, AuditEvent.action.like("waiting_%"))
        .order_by(AuditEvent.id.desc())
        .limit(1)
    )
    detail = session.scalar(query) or {}
    value = detail.get("interrupt_id")
    return str(value) if value else None


def _estimate(session: Session, claim_id: uuid.UUID) -> list[EstimateLine]:
    query = select(EstimateLine).where(EstimateLine.claim_id == claim_id).order_by(EstimateLine.id)
    return list(session.scalars(query))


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
