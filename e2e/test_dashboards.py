"""Grafana shows what happened to the claims, without anybody clicking it together."""

from __future__ import annotations

from typing import Any

import httpx2 as httpx
from platform_client import wait_until
from playwright.sync_api import Browser, expect
from screen import report_collision
from stack import GRAFANA, Stack


def rules() -> dict[str, dict[str, Any]]:
    """The alert rules as Grafana sees them now, by title."""
    answer = httpx.get(
        f"{GRAFANA}/api/prometheus/grafana/api/v1/rules",
        auth=("admin", "admin"),
        trust_env=False,
    )
    answer.raise_for_status()
    groups = answer.json()["data"]["groups"]
    return {rule["name"]: rule for group in groups for rule in group["rules"]}


def test_the_dashboard_and_the_alerts_work(stack: Stack, browser: Browser) -> None:
    claim_id = report_collision(stack, "900.00")
    stack.wait_for_status(claim_id, "ready_for_decision")
    approve = {"recommendation_version": 1, "action": "approve"}
    stack.call("POST", f"/claims/{claim_id}/decision", "adrian", approve)

    context = browser.new_context(base_url=GRAFANA, viewport={"width": 1600, "height": 1400})
    page = context.new_page()
    page.goto("/")  # nobody has to sign in to look
    for title in ("Need attention", "Time to a recommendation", "Model time per step"):
        expect(page.get_by_role("heading", name=title)).to_be_visible()
    expect(page.get_by_text("half of the claims", exact=True)).to_be_visible()
    expect(page.get_by_text("as proposed", exact=True)).to_be_visible()
    # Grafana puts this mark on a panel whose query failed.
    expect(page.get_by_test_id("data-testid Panel status error")).to_have_count(0)
    context.close()

    # Every rule has been checked at least once and none has an error.
    wait_until(
        lambda: all(rule["health"] == "ok" for rule in rules().values()) and len(rules()) == 6,
        f"6 healthy alert rules, but got { {k: v['health'] for k, v in rules().items()} }",
        timeout=90,
        every=3,
    )
