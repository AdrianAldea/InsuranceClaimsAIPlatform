"""Sign-in for the tests of everything else: "Bearer dev-ana" is Ana, without Keycloak.

It exists only here. The application itself has no test users and no way to switch the token
check off; ``test_sign_in.py`` tests that check with real signed tokens, and the end-to-end
tests in ``e2e/`` sign in on the real Keycloak.
"""

from __future__ import annotations

from claims_api.auth import TokenVerifier, User, get_verifier, not_signed_in
from claims_api.main import app

TEST_USERS = {
    f"dev-{user.name}": user
    for user in (
        User("CUS-001", "ana", "customer", ("POL-2026-0042",)),
        User("CUS-002", "mihai", "customer", ("POL-2025-0117",)),
        User("CUS-003", "elena", "customer", ("POL-2026-0203",)),
        User("CUS-004", "radu.ilie", "customer", ("POL-2025-0009",)),
        User("EMP-001", "adrian", "handler"),
        User("EMP-002", "ioana", "team_lead"),
        User("EMP-003", "radu", "specialist"),
    )
}


class FakeVerifier(TokenVerifier):
    def __init__(self) -> None:
        pass  # no keys to read

    def verify(self, token: str) -> User:
        if token not in TEST_USERS:
            raise not_signed_in()
        return TEST_USERS[token]


def use_fake_sign_in() -> None:
    app.dependency_overrides[get_verifier] = FakeVerifier
