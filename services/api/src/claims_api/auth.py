"""Test users for the first release (the plan: "Test users with customer, handler and
team-lead roles"). Keycloak replaces this later (Phase 5); the endpoints keep the same
checks, only where the user comes from changes.

Each request carries ``Authorization: Bearer <token>``. The tokens are fixed and public on
purpose: this is a demo, not security. What matters is that the **API** decides who may do
what, from the token, and never trusts a user name or role sent in the request body.

In .NET terms: ``current_user`` is the authentication handler, and ``require(...)`` is an
``[Authorize(Roles = "...")]`` attribute.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import Depends, HTTPException, Query, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

Role = Literal["customer", "handler", "team_lead", "specialist"]
STAFF: frozenset[str] = frozenset({"handler", "team_lead", "specialist"})


@dataclass(frozen=True)
class User:
    id: str  # customers have the id the policy service knows them by
    name: str
    role: Role
    policies: tuple[str, ...] = ()  # customers: the policies they hold

    @property
    def is_staff(self) -> bool:
        return self.role in STAFF

    @property
    def actor(self) -> str:
        """How this person is stored in the audit log, for example ``handler:EMP-001``. An
        id, not a name, because the log is kept for ever."""
        return f"{self.role}:{self.id}"


TEST_USERS: dict[str, User] = {
    f"dev-{u.name}": u
    for u in (
        User("CUS-001", "ana", "customer", ("POL-2026-0042",)),
        User("CUS-002", "mihai", "customer", ("POL-2025-0117",)),
        User("CUS-003", "elena", "customer", ("POL-2026-0203",)),
        User("CUS-004", "radu.ilie", "customer", ("POL-2025-0009",)),
        User("EMP-001", "adrian", "handler"),
        User("EMP-002", "ioana", "team_lead"),
        User("EMP-003", "radu", "specialist"),
    )
}
ACTOR_NAMES = {u.actor: f"{u.role}:{u.name}" for u in TEST_USERS.values()}


def actor_name(actor: str) -> str:
    """The audit log's ``handler:EMP-001`` as people read it: ``handler:adrian``. Anything
    else stays as it is: the worker, a user who no longer exists, rows from before ids."""
    return ACTOR_NAMES.get(actor, actor)


# Declares the Bearer scheme in OpenAPI, so Swagger UI (/docs) shows an "Authorize" button
# where you paste dev-ana, dev-adrian, ... auto_error=False: we raise our own 401 below.
bearer = HTTPBearer(auto_error=False, description="A test user token, e.g. dev-adrian")


def current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    token: Annotated[str | None, Query(include_in_schema=False)] = None,
) -> User:
    """The signed-in user. ``?token=`` is accepted too, because a browser's EventSource
    (live updates) cannot send headers."""
    value = credentials.credentials if credentials else token
    user = TEST_USERS.get(value or "")
    if user is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "sign in with a test user token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def require(*roles: Role) -> Callable[[User], User]:
    """Dependency that lets only the given roles through (403 for anyone else)."""

    def check(user: CurrentUser) -> User:
        if user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"needs role: {', '.join(roles)}")
        return user

    return check


# Shorthand for the endpoints: ``user: Staff`` both checks the role and passes the user in.
Staff = Annotated[User, Depends(require("handler", "team_lead", "specialist"))]
Decider = Annotated[User, Depends(require("handler", "team_lead"))]
Specialist = Annotated[User, Depends(require("specialist"))]
