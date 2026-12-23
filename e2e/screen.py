"""Small steps on the screen that several tests share, named after what a person does.

The tests find buttons and fields by their visible text or label, as a person (or a screen
reader) does, so they keep working when the HTML around them changes.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date, timedelta

from platform_client import PASSWORD
from playwright.sync_api import Page, expect
from stack import Stack

SignIn = Callable[[str], Page]  # the sign_in fixture in conftest.py

# A claim is reported on the day the test runs. With a fixed incident date it would be reported
# later every day, and the fraud score would send a large one to the specialist one day. Ana's
# policy ends on 28 February 2027 (seed.json).
THREE_DAYS_AGO = min(date.today() - timedelta(days=3), date(2027, 2, 28)).isoformat()  # noqa: DTZ011


def sign_in_on_keycloak(page: Page, username: str, password: str = PASSWORD) -> None:
    """From the app's start page, through Keycloak's own page, and back."""
    page.get_by_role("button", name="Sign in").click()
    page.get_by_label("Username or email").fill(username)
    page.get_by_label("Password", exact=True).fill(password)
    page.get_by_role("button", name="Sign In").click()


def open_claim(page: Page, claim_id: str) -> None:
    page.goto(f"/#/claims/{claim_id}")
    expect(page.get_by_role("heading", level=1)).to_contain_text("CLM-")


def claim_id_of(page: Page) -> str:
    page.wait_for_url(re.compile(r"#/claims/[0-9a-f-]{36}$"))
    return page.url.rsplit("/", 1)[1]


def expect_status(page: Page, label: str) -> None:
    expect(page.locator(".badge")).to_have_text(label)


def open_quoted_clauses(page: Page, *numbers: str) -> None:
    for number in numbers:
        page.get_by_role("button", name=re.compile(rf"▸ {re.escape(number)}\b")).click()


def give_reason(page: Page, code: str, reason: str) -> None:
    page.get_by_label("Reason code").select_option(code)
    page.get_by_label("Reason (shown in the letter").fill(reason)


def confirm(page: Page) -> None:
    page.get_by_role("button", name="Confirm decision").click()


def report_collision(
    stack: Stack, amount: str, description: str = "I drove into a pole and broke the bumper."
) -> str:
    return stack.report_claim(
        "ana",
        policy_number="POL-2026-0042",
        incident_date=THREE_DAYS_AGO,
        description=description,
        amount_claimed=amount,
        estimate=[{"line_id": "L1", "description": "Front end", "net": amount}],
    )
