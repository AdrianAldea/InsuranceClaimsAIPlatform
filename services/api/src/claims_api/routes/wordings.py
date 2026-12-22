"""Policy wordings, read-only. The handler screen shows the full clause next to each quote,
so the person can check the agent's citation in its context."""

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from claims_api.auth import Staff
from claims_api.db import SessionDep
from claims_api.models import PolicyClause
from claims_api.schemas import ClauseRead

router = APIRouter(prefix="/wordings", tags=["policy wordings"])


@router.get("/{version}/clauses", response_model=list[ClauseRead])
def list_clauses(version: str, session: SessionDep, _user: Staff) -> list[PolicyClause]:
    query = select(PolicyClause).where(PolicyClause.wording_version == version)
    clauses = sorted(session.scalars(query), key=lambda c: tuple(map(int, c.clause_no.split("."))))
    if not clauses:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown wording version")
    return clauses
