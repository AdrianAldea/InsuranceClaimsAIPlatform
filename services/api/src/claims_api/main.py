"""Builds the FastAPI app. Start it with:  uv run uvicorn claims_api.main:app --reload

Open http://localhost:8000/docs for the interactive API page (Swagger UI).
"""

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text

from claims_api.db import SessionDep
from claims_api.routes import claims, events, files, me, wordings, workflow

app = FastAPI(
    title="Insurance Claims AI Platform API",
    version="0.1.0",
    description="Claims API: claims, the workflow endpoints, audit log and live status.",
    # The "Authorize" button on /docs signs in with Keycloak, as the web app does (PKCE).
    swagger_ui_init_oauth={"clientId": "claims-dev", "usePkceWithAuthorizationCodeGrant": True},
)
for module in (me, claims, files, workflow, events, wordings):
    app.include_router(module.router)


@app.exception_handler(RequestValidationError)
def invalid_request(_request: Request, error: RequestValidationError) -> JSONResponse:
    """FastAPI's own 422 answer, without ``input``: the value that was sent. JSON cannot hold
    every value (NaN, half an emoji), so repeating it could turn the 422 into a 500."""
    reasons = [{k: v for k, v in reason.items() if k != "input"} for reason in error.errors()]
    return JSONResponse({"detail": jsonable_encoder(reasons)}, status_code=422)


@app.get("/health/live", tags=["health"])
def live() -> dict[str, str]:
    """The process is running. Used by Docker and Kubernetes to restart a stuck container."""
    return {"status": "ok"}


@app.get("/health/ready", tags=["health"])
def ready(session: SessionDep) -> dict[str, str]:
    """The API can reach its database, so it may receive traffic."""
    session.execute(text("select 1"))
    return {"status": "ok"}
