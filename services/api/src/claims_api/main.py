"""Builds the FastAPI app. Start it with:  uv run uvicorn claims_api.main:app --reload

Open http://localhost:8000/docs for the interactive API page (Swagger UI).
"""

from typing import Annotated

from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.orm import Session

from claims_api.db import get_session
from claims_api.routes import claims, wordings

app = FastAPI(
    title="Insurance Claims AI Platform API",
    version="0.1.0",
    description="Claims API: claims, the workflow endpoints, audit log and live status.",
)
app.include_router(claims.router)
app.include_router(wordings.router)


@app.get("/health/live", tags=["health"])
def live() -> dict[str, str]:
    """The process is running. Used by Docker and Kubernetes to restart a stuck container."""
    return {"status": "ok"}


@app.get("/health/ready", tags=["health"])
def ready(session: Annotated[Session, Depends(get_session)]) -> dict[str, str]:
    """The API can reach its database, so it may receive traffic."""
    session.execute(text("select 1"))
    return {"status": "ok"}
