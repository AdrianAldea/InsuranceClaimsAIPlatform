"""Creating, reading and deleting claims.

The other claim endpoints are next to this file: ``files.py`` (documents and photos),
``workflow.py`` (what people send to the agents, and what the agents produced) and
``events.py`` (live updates).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import select

from claims_api.auth import CurrentUser
from claims_api.claim_service import (
    AnyClaimRead,
    estimate_of,
    find_claim,
    present,
    record,
    replace_estimate,
    require_customer,
    require_status,
)
from claims_api.db import SessionDep
from claims_api.models import Claim, ClaimStatus, EstimateLine
from claims_api.routes.files import file_store
from claims_api.schemas import ClaimCreate, EstimateLineRead

router = APIRouter(prefix="/claims", tags=["claims"])


@router.post("", response_model=AnyClaimRead, status_code=status.HTTP_201_CREATED)
def create_claim(body: ClaimCreate, user: CurrentUser, session: SessionDep) -> AnyClaimRead:
    """Create a draft claim. Customers only on their own policies; staff for anyone (a
    claim reported by phone). Agents do not start until the claim is submitted."""
    if not user.is_staff and body.policy_number not in user.policies:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "not your policy")
    fields = body.model_dump()
    estimate = fields.pop("estimate")
    claim = Claim(**fields)
    session.add(claim)
    session.flush()  # gets the id, still inside the transaction
    replace_estimate(session, claim.id, estimate)
    session.commit()
    session.refresh(claim)  # loads the number and timestamps set by the database
    return present(session, claim, user)


@router.get("/{claim_id}", response_model=AnyClaimRead)
def get_claim(claim_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> AnyClaimRead:
    return present(session, find_claim(session, claim_id, user), user)


@router.get("", response_model=list[AnyClaimRead])
def list_claims(
    user: CurrentUser, session: SessionDep, limit: Annotated[int, Query(ge=1, le=100)] = 20
) -> list[AnyClaimRead]:
    """Newest claims first. Customers see only claims on their own policies."""
    query = select(Claim).order_by(Claim.created_at.desc(), Claim.number.desc()).limit(limit)
    if not user.is_staff:
        query = query.where(Claim.policy_number.in_(user.policies))
    return [present(session, claim, user) for claim in session.scalars(query)]


@router.delete("/{claim_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_draft(claim_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    """The customer deletes a draft they no longer want, for example after a refused PDF.
    Only drafts: a submitted claim is kept. Its audit rows stay (they have no foreign key)."""
    claim = find_claim(session, claim_id, user, lock=True)
    require_customer(user)
    require_status(claim, ClaimStatus.DRAFT)
    record(session, claim_id, user, "draft_deleted", {})
    session.delete(claim)
    session.commit()
    file_store().delete_claim(claim_id)  # after the commit: a file without a row harms nobody
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{claim_id}/estimate", response_model=list[EstimateLineRead])
def get_estimate(claim_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> list[EstimateLine]:
    find_claim(session, claim_id, user)
    return estimate_of(session, claim_id)
