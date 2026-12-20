"""Claim endpoints for week 1: create a draft, read one, list recent ones.

Submitting, files, answers and decisions are added in week 3.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from claims_api.db import get_session
from claims_api.models import Claim
from claims_api.schemas import ClaimCreate, ClaimRead

router = APIRouter(prefix="/claims", tags=["claims"])

# Annotated[Session, Depends(get_session)] is FastAPI's dependency injection: the
# parameter is filled by calling get_session for every request.
SessionDep = Annotated[Session, Depends(get_session)]


@router.post("", response_model=ClaimRead, status_code=status.HTTP_201_CREATED)
def create_claim(body: ClaimCreate, session: SessionDep) -> Claim:
    """Create a draft claim. Agents do not start until the claim is submitted."""
    claim = Claim(**body.model_dump())
    session.add(claim)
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
    """Newest claims first. Access rules per role arrive with sign-in in week 3."""
    query = select(Claim).order_by(Claim.created_at.desc(), Claim.number.desc()).limit(limit)
    return list(session.scalars(query))
