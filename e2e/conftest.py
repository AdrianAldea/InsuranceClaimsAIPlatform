"""Shared setup for the end-to-end tests: one Docker stack per run, one browser per person.

Playwright's pytest plugin gives the ``browser`` fixture and the options ``--headed`` and
``--slowmo 500`` (watch the tests click through the app).
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Browser, Page, expect
from screen import SignIn, sign_in_on_keycloak
from stack import REPO, WEB, Stack

RESULTS = REPO / "test-results"

# The screen follows the worker through live updates; give a slow PC time.
expect.set_options(timeout=30_000)


@pytest.fixture(scope="session")
def stack() -> Iterator[Stack]:
    """Build and start everything once, and remove it (with its database) at the end.
    E2E_KEEP=1 leaves it running, to look at the claims on http://localhost:3100."""
    running = Stack()
    try:
        running.start()
        yield running
    finally:
        RESULTS.mkdir(exist_ok=True)
        logs = running.compose("logs", "--no-color", "--timestamps")
        (RESULTS / "stack.log").write_text(logs, encoding="utf-8")
        if os.environ.get("E2E_KEEP") != "1":
            running.down()


@pytest.fixture(scope="session")
def browser_type_launch_args(browser_type_launch_args: dict[str, Any]) -> dict[str, Any]:
    """E2E_CHROMIUM: use a Chromium that is already installed."""
    if path := os.environ.get("E2E_CHROMIUM"):
        return {**browser_type_launch_args, "executable_path": path}
    return browser_type_launch_args


@pytest.fixture
def sign_in(stack: Stack, browser: Browser, request: pytest.FixtureRequest) -> Iterator[SignIn]:
    """``sign_in("Ana")`` opens a separate browser window signed in as that person, so two
    people can look at the same claim at the same time. A JavaScript error on any page
    fails the test; on a failure a screenshot of every window is kept."""
    windows: dict[str, Page] = {}
    errors: list[str] = []

    def open_window(name: str) -> Page:
        page = browser.new_context(base_url=WEB).new_page()
        page.on("pageerror", lambda error: errors.append(f"{name}: {error}"))
        page.goto("/")
        sign_in_on_keycloak(page, name.lower())
        expect(page.get_by_role("button", name="Sign out")).to_be_visible()
        windows[name] = page
        return page

    yield open_window

    if getattr(request.node, "failed", False):
        RESULTS.mkdir(exist_ok=True)
        for name, page in windows.items():
            page.screenshot(path=RESULTS / f"{request.node.name}-{name}.png", full_page=True)
    for page in windows.values():
        page.context.close()
    assert errors == []


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]) -> Any:
    report = yield
    if report.failed:
        setattr(item, "failed", True)  # noqa: B010  read by sign_in above
    return report


@pytest.fixture
def samples() -> Path:
    return REPO / "data" / "samples"
