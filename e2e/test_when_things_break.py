"""What happens when a part of the platform stops, with real processes being stopped."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from platform_client import wait_until
from playwright.sync_api import expect
from screen import (
    THREE_DAYS_AGO,
    SignIn,
    claim_id_of,
    expect_status,
    open_claim,
    report_collision,
)
from stack import Stack


def test_the_model_is_down_and_adrian_runs_the_claim_again(stack: Stack, sign_in: SignIn) -> None:
    with stack.model_mode("down"):
        claim_id = report_collision(stack, "900.00")

        def gave_up() -> bool:
            stack.skip_retry_waits(claim_id)
            return stack.status(claim_id) == "needs_attention"

        wait_until(gave_up, "the worker to give up after 3 attempts", timeout=120)
        adrian = sign_in("Adrian")
        open_claim(adrian, claim_id)
        expect_status(adrian, "Needs attention")
        expect(adrian.get_by_text("The agents stopped on this claim")).to_be_visible()
        expect(adrian.get_by_text("Last error:")).not_to_contain_text("unknown error")

    adrian.get_by_role("button", name="Run again").click()  # the model is back
    expect_status(adrian, "Ready for decision")
    attempts = stack.sql(
        f"SELECT attempts FROM claim_job WHERE claim_id = '{claim_id}' ORDER BY id LIMIT 1"  # noqa: S608
    )
    assert attempts == "3"


def test_the_worker_is_killed_in_the_middle_of_a_model_call(stack: Stack) -> None:
    """``docker kill`` is a power cut: no clean-up code runs. The claim must still finish,
    with no step done twice."""
    with stack.model_mode("hang"):
        claim_id = report_collision(stack, "900.00")
        stack.wait_for_status(claim_id, "in_progress")
        stack.kill("worker")
    stack.compose("start", "worker")
    stack.wait_for_status(claim_id, "ready_for_decision")
    counts = Counter(stack.actions(claim_id))
    assert counts["intake"] == counts["coverage"] == counts["recommendation"] == 1


def test_a_restart_while_waiting_for_a_person_loses_nothing(stack: Stack, sign_in: SignIn) -> None:
    claim_id = report_collision(stack, "900.00")
    stack.wait_for_status(claim_id, "ready_for_decision")
    stack.compose("restart", "--timeout", "1", "worker", "db", "api")
    wait_until(stack.ready, "the API to answer again")

    adrian = sign_in("Adrian")
    open_claim(adrian, claim_id)
    adrian.get_by_role("button", name="▸ 4.1").click()
    adrian.get_by_role("button", name="Confirm decision").click()
    expect_status(adrian, "Approved")
    expect(adrian.locator(".letter")).to_contain_text("We will pay 700.00 EUR.")


def test_a_claim_that_could_not_be_submitted_is_not_sent_twice(
    stack: Stack, sign_in: SignIn, samples: Path
) -> None:
    """Found by hand: the form stayed open, the second click made a second claim with the same
    photo, and that one went to the fraud specialist."""
    ana = sign_in("Ana")
    ana.route("**/submit", lambda route: route.fulfill(status=502), times=1)
    ana.get_by_role("link", name="Report a claim").click()
    ana.get_by_label("Date of the incident").fill(THREE_DAYS_AGO)
    ana.get_by_label("What happened?").fill("I drove into a pole and broke the rear bumper.")
    ana.get_by_label("Repair estimate:").set_input_files(samples / "ana-repair-estimate.pdf")
    ana.get_by_role("button", name="Submit the claim").click()

    claim_id = claim_id_of(ana)
    expect(ana.get_by_text("Not submitted: Bad Gateway")).to_be_visible()
    ana.get_by_role("button", name="Submit the claim").click()
    expect(ana.get_by_text("Being assessed")).to_be_visible()
    stack.wait_for_status(claim_id, "ready_for_decision")


def test_pages_recover_after_the_api_was_starting(stack: Stack, sign_in: SignIn) -> None:
    """While the API container starts, nginx answers 502. Found with these tests: a page that
    met one 502 on its live updates never changed again, and one that met it while loading
    kept showing the error. The 502 is played by Playwright, because the real one lasts
    only a second or two and a test could miss it."""
    claim_id = report_collision(stack, "900.00")
    stack.wait_for_status(claim_id, "ready_for_decision")
    ana, adrian = sign_in("Ana"), sign_in("Adrian")

    ana.route("**/events", lambda route: route.fulfill(status=502))
    adrian.route("**/api/claims/**", lambda route: route.fulfill(status=502))
    with ana.expect_response("**/events"):
        open_claim(ana, claim_id)
    with adrian.expect_response("**/events"):
        adrian.goto(f"/#/claims/{claim_id}")
    expect(adrian.locator(".error")).to_be_visible()
    ana.unroute_all()
    adrian.unroute_all()  # the API is up again

    expect_status(adrian, "Ready for decision")  # without a reload
    approve = {"recommendation_version": 1, "action": "approve"}
    stack.call("POST", f"/claims/{claim_id}/decision", "adrian", approve)
    expect(ana.locator(".letter")).to_contain_text("We will pay 700.00 EUR.")
