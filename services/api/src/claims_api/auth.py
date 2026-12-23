"""Who is calling, and what they may do.

People sign in on Keycloak's own page, so this API never sees a password. Keycloak gives the
browser an *access token*: a small signed JSON document (a JWT) that says who the person is
and which role they have. Every request carries it as ``Authorization: Bearer <token>``.

``TokenVerifier`` checks four things before a token is believed:

* the signature, with Keycloak's public keys, so nobody can write their own token;
* the issuer: it comes from our Keycloak and realm;
* the audience: it was made for ``claims-api`` (the worker's token for the policy service is
  refused here, and a person's token is refused there);
* the time: an access token lives for five minutes.

The API decides what a person may do from the token only, and never trusts a user name or a
role sent in the request body.

In .NET terms: ``current_user`` is ``AddJwtBearer`` with these checks as its
``TokenValidationParameters``, and ``require(...)`` is ``[Authorize(Roles = "...")]``.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Any, Literal, cast, get_args

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2AuthorizationCodeBearer

from claims_api.config import Settings, get_settings

log = logging.getLogger(__name__)

Role = Literal["customer", "handler", "team_lead", "specialist"]
ROLES: frozenset[str] = frozenset(get_args(Role))
STAFF: frozenset[str] = ROLES - {"customer"}


@dataclass(frozen=True)
class User:
    id: str  # "CUS-001": customers have the id the policy service knows them by
    name: str  # the user name they sign in with, "ana"
    role: Role
    policies: tuple[str, ...] = ()  # customers: the policies they hold
    full_name: str = ""  # "Ana Marin", for the screen

    @property
    def is_staff(self) -> bool:
        return self.role in STAFF

    @property
    def actor(self) -> str:
        """How this person is stored in the audit log, for example ``handler:EMP-001``. An
        id, not a name, because the log is kept for ever."""
        return f"{self.role}:{self.id}"


def user_from_claims(claims: dict[str, Any]) -> User:
    """The person described by a checked token. ``person_id``, ``roles`` and ``policies`` are
    added by the realm (infra/helm/claims/files/keycloak/claims-realm.json)."""
    roles = ROLES.intersection(claims.get("roles", []))
    if len(roles) != 1 or not claims.get("person_id"):
        # Signed in, but not set up for this application: a 403, not "sign in again".
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "your account has no role in the claims application"
        )
    return User(
        id=claims["person_id"],
        name=claims["preferred_username"],
        role=cast(Role, next(iter(roles))),
        policies=tuple(claims.get("policies", [])),
        full_name=claims.get("name", ""),
    )


class TokenVerifier:
    """Checks access tokens. Keycloak's public keys are fetched every five minutes and kept in
    between. A token signed with a key it does not know makes it ask again at once, so new keys
    need no restart; at most every 5 seconds, so that invented tokens cannot flood Keycloak."""

    def __init__(self, issuer: str, audience: str, jwks_url: str) -> None:
        self.issuer = issuer
        self.audience = audience
        self.keys = jwt.PyJWKClient(jwks_url, timeout=5, cooldown_duration=5)

    def verify(self, token: str) -> User:
        try:
            claims = jwt.decode(
                token,
                self.keys.get_signing_key_from_jwt(token),
                algorithms=["RS256"],  # never read from the token: "none" must not work
                issuer=self.issuer,
                audience=self.audience,
                options={"require": ["exp", "iss", "aud", "preferred_username"]},
                leeway=10,  # seconds: two computers' clocks are never exactly the same
            )
        except jwt.PyJWKClientConnectionError as error:
            log.error("cannot read the sign-in service's keys: %s", error)
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE, "the sign-in service does not answer"
            ) from error
        except jwt.PyJWTError as error:
            # The reason is for the log; the caller only learns that the token is no good.
            log.info("token refused: %s", error)
            raise not_signed_in() from error
        return user_from_claims(claims)


def not_signed_in() -> HTTPException:
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        "sign in first",
        headers={"WWW-Authenticate": "Bearer"},
    )


@lru_cache
def get_verifier() -> TokenVerifier:
    """One for the whole process, so all requests share the keys. Tests replace it with
    ``app.dependency_overrides[get_verifier]`` (see tests/conftest.py)."""
    settings = get_settings()
    return TokenVerifier(settings.oidc_issuer, settings.oidc_audience, settings.oidc_jwks_url)


# Declares the sign-in in OpenAPI, so the "Authorize" button of the API page (/docs) goes to
# Keycloak. auto_error=False: we raise our own 401 below. Settings() and not get_settings():
# this runs on import, and must not fix the settings before a test or a script has set its own.
_OIDC = f"{Settings().oidc_issuer}/protocol/openid-connect"
bearer = OAuth2AuthorizationCodeBearer(
    authorizationUrl=f"{_OIDC}/auth", tokenUrl=f"{_OIDC}/token", auto_error=False
)


# "def", not "async def": the first call may wait for Keycloak's keys, so it runs in a thread.
def current_user(
    token: Annotated[str | None, Depends(bearer)],
    verifier: Annotated[TokenVerifier, Depends(get_verifier)],
) -> User:
    if not token:
        raise not_signed_in()
    return verifier.verify(token)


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
