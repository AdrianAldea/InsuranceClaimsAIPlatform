"""Live updates for an open claim page, with Server-Sent Events.

The web app listens with an ``EventSource`` that sends the access token in a header, like
every other call (the browser's own ``EventSource`` can only put it in the URL, where proxies
write it to their logs). This version polls the database once a second; PostgreSQL
LISTEN/NOTIFY can replace that later.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query
from fastapi.sse import EventSourceResponse, ServerSentEvent
from sqlalchemy import select

from claims_api.auth import CurrentUser, User
from claims_api.claim_service import find_claim, with_names
from claims_api.db import session_factory
from claims_api.models import AuditEvent, Claim, ClaimStatus
from claims_api.schemas import CUSTOMER_STATUS

router = APIRouter(prefix="/claims", tags=["claims"])

FINAL = {ClaimStatus.APPROVED, ClaimStatus.REJECTED, ClaimStatus.WITHDRAWN, ClaimStatus.CLOSED}


def _may_follow(claim_id: uuid.UUID, user: CurrentUser) -> User:
    """Checks access before the live-updates answer starts. Inside the stream it is too late
    for a 404: the browser already has its 200, sees a broken stream and tries for ever.

    Its own short session, not SessionDep: that one stays open until the answer ends, so
    every open claim page would hold a database connection for minutes."""
    with session_factory()() as session:
        find_claim(session, claim_id, user)
    return user


@router.get("/{claim_id}/events", response_class=EventSourceResponse)
async def claim_events(
    claim_id: uuid.UUID,
    user: Annotated[User, Depends(_may_follow)],
    timeout_seconds: Annotated[int, Query(ge=1, le=3600)] = 300,
    last_event_id: Annotated[int, Header(ge=0)] = 0,
) -> AsyncIterator[ServerSentEvent]:
    """Live updates (Server-Sent Events). Staff get one event per finished step and per
    status change. Customers get only their customer-facing status, once more after each file
    that was read: the lines of a scanned estimate, or why it was refused, are on their page."""
    last_shown: str | None = None
    # On a reconnect the browser sends Last-Event-ID: send only the steps after it.
    last_step = last_event_id
    for _ in range(timeout_seconds):
        status, steps = await asyncio.to_thread(_read_progress, claim_id, last_step)
        if status is None:
            return  # the draft was deleted
        if steps:
            last_step = steps[-1]["id"]
        if user.is_staff:
            for step in steps:
                yield ServerSentEvent(event="step", id=str(step["id"]), data=step)
        shown = status.value if user.is_staff else CUSTOMER_STATUS[status]
        file_read = any(step["action"] == "file_read" for step in steps)
        if shown != last_shown or (file_read and not user.is_staff):
            last_shown = shown
            yield ServerSentEvent(event="status", data={"status": shown})
        if status in FINAL:
            # Tells the browser to close the stream; otherwise EventSource reconnects.
            yield ServerSentEvent(event="end", data={"status": shown})
            return
        await asyncio.sleep(1)


def _read_progress(
    claim_id: uuid.UUID, after: int
) -> tuple[ClaimStatus | None, list[dict[str, Any]]]:
    """The claim's status now, and the steps finished after audit row ``after``."""
    with session_factory()() as session:
        claim = session.get(Claim, claim_id)
        if claim is None:
            return None, []
        query = (
            select(AuditEvent)
            .where(AuditEvent.claim_id == claim_id, AuditEvent.id > after)
            .order_by(AuditEvent.id)
        )
        steps = [
            {"id": e.id, "actor": e.actor, "action": e.action, "at": e.created_at.isoformat()}
            for e in with_names(session, session.scalars(query))
        ]
        return claim.status, steps
