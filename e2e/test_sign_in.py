"""Signing in and out with the real Keycloak, through the same address as the app."""

from __future__ import annotations

import httpx2 as httpx
from playwright.sync_api import expect
from screen import SignIn, report_collision, sign_in_on_keycloak
from stack import WEB, Stack


def test_a_link_to_a_claim_survives_the_sign_in_and_a_reload(stack: Stack, sign_in: SignIn) -> None:
    """Somebody opens a link from a colleague while signed out."""
    claim_id = report_collision(stack, "900.00")
    page = sign_in("Ioana")
    page.get_by_role("button", name="Sign out").click()
    expect(page.get_by_role("button", name="Sign in")).to_be_visible()

    page.goto(f"/#/claims/{claim_id}")
    sign_in_on_keycloak(page, "adrian")
    expect(page.get_by_role("heading", level=1)).to_contain_text("CLM-")
    expect(page.get_by_text("Adrian Pop (Claims handler)")).to_be_visible()

    page.reload()  # the tokens are gone from memory; Keycloak still knows this browser
    expect(page.get_by_role("heading", level=1)).to_contain_text("CLM-")


def test_after_signing_out_the_next_person_starts_on_their_own_list(sign_in: SignIn) -> None:
    page = sign_in("Adrian")
    expect(page.get_by_role("heading", name="Claims")).to_be_visible()
    page.get_by_role("button", name="Sign out").click()
    page.get_by_role("button", name="Sign in").click()
    # Keycloak asks for a password again: the session ended there too, not only in the app.
    expect(page.get_by_label("Username or email")).to_be_visible()

    page.get_by_label("Username or email").fill("mihai")
    page.get_by_label("Password", exact=True).fill("not the password")
    page.get_by_role("button", name="Sign In").click()
    expect(page.get_by_text("Invalid username or password.")).to_be_visible()

    page.get_by_label("Password", exact=True).fill("claims")
    page.get_by_role("button", name="Sign In").click()
    expect(page.get_by_role("heading", name="My claims")).to_be_visible()


def test_the_open_side_doors_are_closed(stack: Stack) -> None:
    def status(path: str, token: str | None = None) -> int:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return httpx.get(f"{WEB}{path}", headers=headers, trust_env=False).status_code

    assert status("/api/claims", stack.token("ana")) == 200
    assert status("/api/claims") == 401
    assert status("/api/claims", "dev-adrian") == 401  # the test users of the first weeks
    header, body, signature = stack.token("ana").split(".")
    assert status("/api/claims", f"{header}.{body}x.{signature}") == 401
    # A token in the address would end up in log files.
    assert status(f"/api/claims?token={stack.token('ana')}") == 401
    # Keycloak's admin pages stay on their own port, away from customers.
    assert status("/auth/admin/") == 404
    assert status("/auth/realms/master") == 404
