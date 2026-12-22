"""Builds the FastAPI app. Start it with:  uv run uvicorn claims_api.main:app --reload

Open http://localhost:8000/docs for the interactive API page (Swagger UI).
"""

from fastapi import FastAPI
from sqlalchemy import text

from claims_api.db import SessionDep
from claims_api.routes import claims, events, files, wordings, workflow

app = FastAPI(
    title="Insurance Claims AI Platform API",
    version="0.1.0",
    description="Claims API: claims, the workflow endpoints, audit log and live status.",
)
for module in (claims, files, workflow, events, wordings):
    app.include_router(module.router)


@app.get("/health/live", tags=["health"])
def live() -> dict[str, str]:
    """The process is running. Used by Docker and Kubernetes to restart a stuck container."""
    return {"status": "ok"}


@app.get("/health/ready", tags=["health"])
def ready(session: SessionDep) -> dict[str, str]:
    """The API can reach its database, so it may receive traffic."""
    session.execute(text("select 1"))
    return {"status": "ok"}
