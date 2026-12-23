"""Whole claims, from the customer's report to the letter, clicked through in a browser.

Everything is real except the model's answers: React behind nginx, the API, the worker,
PostgreSQL and the .NET policy service, each in its own container.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from playwright.sync_api import expect
from screen import (
    THREE_DAYS_AGO,
    SignIn,
    claim_id_of,
    confirm,
    expect_status,
    give_reason,
    open_claim,
    open_quoted_clauses,
    report_collision,
)
from stack import Stack


def test_ana_reports_a_claim_and_adrian_approves_it(
    stack: Stack, sign_in: SignIn, samples: Path
) -> None:
    """The main journey, with both PDFs. Neither window is ever reloaded: every change
    arrives through live updates."""
    ana = sign_in("Ana")
    ana.get_by_role("link", name="Report a claim").click()
    ana.get_by_label("Date of the incident").fill("2026-11-14")
    ana.get_by_label("What happened?").fill(
        "My car was parked outside my block. Someone hit the rear bumper and drove off."
    )
    ana.get_by_label("Repair estimate:").set_input_files(samples / "ana-repair-estimate.pdf")
    ana.get_by_role("button", name="Submit the claim").click()
    claim_id = claim_id_of(ana)

    # The lines were read from the PDF. The 2026 wording needs a police report.
    expect(ana.get_by_role("cell", name="Polish front left door")).to_be_visible()
    expect(ana.get_by_text("Please send a police report.")).to_be_visible()

    adrian = sign_in("Adrian")
    open_claim(adrian, claim_id)
    expect_status(adrian, "Waiting for customer")

    ana.get_by_label("File", exact=True).set_input_files(samples / "ana-police-report.pdf")
    expect(ana.get_by_role("button", name="ana-police-report.pdf")).to_be_visible()
    ana.get_by_label("Message").fill("Here is the police report.")
    ana.get_by_role("button", name="Send").click()

    expect_status(adrian, "Ready for decision")
    expect(adrian.get_by_role("row", name="Proposed payout")).to_contain_text("1400.00 EUR")
    expect(adrian.get_by_role("row", name="Polish front left door")).to_contain_text("Not paid")
    expect(adrian.get_by_role("button", name="Confirm decision")).to_be_disabled()
    open_quoted_clauses(adrian, "4.2", "6.1")
    expect(adrian.locator("mark").first).to_have_text(
        "caused by another vehicle while your car is parked"
    )
    confirm(adrian)

    expect_status(adrian, "Approved")
    expect(ana.locator(".letter")).to_contain_text("We will pay 1400.00 EUR.")
    expect(ana.locator(".letter")).to_contain_text("not covered: L4")

    # Every step happened once, except intake: before and after the police report.
    counts = Counter(stack.actions(claim_id))
    assert counts["intake"] == 2
    for step in ("submitted", "answered", "coverage", "fraud", "decision_approve", "finished"):
        assert counts[step] == 1, step


def test_a_rejection_reaches_the_customer_with_its_reason(stack: Stack, sign_in: SignIn) -> None:
    claim_id = report_collision(stack, "900.00")
    ana, adrian = sign_in("Ana"), sign_in("Adrian")
    open_claim(ana, claim_id)
    open_claim(adrian, claim_id)
    adrian.get_by_role("radio", name="Reject").check()
    expect(adrian.get_by_role("button", name="Confirm decision")).to_be_disabled()
    give_reason(adrian, "missed_exclusion", "The damage is older than the incident.")
    confirm(adrian)
    expect_status(adrian, "Rejected")
    expect(ana.locator(".letter")).to_contain_text("We cannot pay this claim.")
    expect(ana.locator(".letter")).to_contain_text("The damage is older than the incident.")


def test_a_suspicious_claim_goes_to_the_fraud_specialist_first(
    stack: Stack, sign_in: SignIn
) -> None:
    # Elena: 3 claims in the last 24 months, and 17 days after her policy started.
    claim_id = stack.report_claim(
        "elena",
        policy_number="POL-2026-0203",
        incident_date="2026-02-01",
        description="I drove into a pole in a car park.",
        amount_claimed="1600.00",
        estimate=[{"line_id": "L1", "description": "Front bumper", "net": "1600.00"}],
    )
    radu, adrian = sign_in("Radu"), sign_in("Adrian")
    open_claim(radu, claim_id)
    open_claim(adrian, claim_id)
    expect_status(adrian, "With specialist")
    expect(adrian.get_by_role("button", name="Confirm decision")).to_have_count(0)

    expect(radu.get_by_text("3 claims in the last 24 months")).to_be_visible()
    expect(radu.get_by_text("A fraud specialist looks first from 0.15.")).to_be_visible()
    radu.get_by_label("Notes").fill("All three have police reports.")
    radu.get_by_role("button", name="Send finding").click()

    expect_status(adrian, "Ready for decision")
    expect(adrian.get_by_text("All three have police reports.")).to_be_visible()
    open_quoted_clauses(adrian, "4.1")
    confirm(adrian)
    expect_status(adrian, "Approved")
    expect(adrian.locator(".letter")).to_contain_text("We will pay 1450.00 EUR.")


def test_above_5000_eur_only_the_team_lead_decides(stack: Stack, sign_in: SignIn) -> None:
    claim_id = report_collision(stack, "9000.00")
    adrian = sign_in("Adrian")
    open_claim(adrian, claim_id)
    expect(adrian.get_by_text("a team lead decides it")).to_be_visible()
    expect(adrian.get_by_role("button", name="Confirm decision")).to_have_count(0)
    # The API refuses too: hiding a button is not a rule.
    approve = {"recommendation_version": 1, "action": "approve"}
    stack.call("POST", f"/claims/{claim_id}/decision", "adrian", approve, expect=403)

    ioana = sign_in("Ioana")
    open_claim(ioana, claim_id)
    open_quoted_clauses(ioana, "4.1")
    confirm(ioana)
    expect_status(ioana, "Approved")
    expect(ioana.locator(".letter")).to_contain_text("We will pay 8800.00 EUR.")


def test_a_handlers_change_above_5000_eur_goes_to_the_team_lead(
    stack: Stack, sign_in: SignIn
) -> None:
    """The agents remove L2 (3,430.00 EUR, a handler's amount). Adrian keeps it: 5,245.00."""
    claim_id = stack.report_claim(
        "ana",
        policy_number="POL-2026-0042",
        incident_date=THREE_DAYS_AGO,
        description="I drove into a wall. Please polish the door too.",
        amount_claimed="5445.00",
        estimate=[
            {"line_id": "L1", "description": "Front bumper", "net": "3000.00", "vat": "630.00"},
            {"line_id": "L2", "description": "Polish door", "net": "1500.00", "vat": "315.00"},
        ],
    )
    adrian = sign_in("Adrian")
    open_claim(adrian, claim_id)
    adrian.get_by_label("Change lines").check()
    adrian.get_by_label("L2 Polish door").uncheck()
    give_reason(adrian, "wrong_amount", "The door was hit as well.")
    confirm(adrian)
    expect(adrian.get_by_text("adrian chose to pay 5245.00 EUR")).to_be_visible()
    expect(adrian.get_by_text("a team lead decides it")).to_be_visible()

    ioana = sign_in("Ioana")
    open_claim(ioana, claim_id)
    ioana.get_by_label("Change lines").check()
    ioana.get_by_label("L2 Polish door").uncheck()
    give_reason(ioana, "wrong_amount", "Agreed.")
    confirm(ioana)
    expect_status(ioana, "Approved")
    expect(ioana.locator(".letter")).to_contain_text("We will pay 5245.00 EUR.")


def test_stolen_parts_stop_at_their_own_limit(stack: Stack, sign_in: SignIn) -> None:
    """3,388.00 EUR of seats, but clause 4.4 pays up to 3,000. The handler corrects the
    cover type first, to see that the choice changes the amount."""
    claim_id = stack.report_claim(
        "ana",
        policy_number="POL-2026-0042",
        incident_date=THREE_DAYS_AGO,
        description="Thieves stole the seats of my car at night. I went to the police.",
        amount_claimed="3388.00",
        estimate=[{"line_id": "L1", "description": "Two seats", "net": "2800.00", "vat": "588.00"}],
    )
    adrian = sign_in("Adrian")
    open_claim(adrian, claim_id)
    expect(adrian.get_by_role("row", name="Limit for stolen parts (reached)")).to_contain_text(
        "3000.00"
    )
    expect(adrian.get_by_role("row", name="Proposed payout")).to_contain_text("2800.00 EUR")
    adrian.get_by_label("Change lines").check()
    expect(adrian.get_by_label("What happened")).to_have_value("theft_of_parts")
    adrian.get_by_label("What happened").select_option("collision")
    give_reason(adrian, "wrong_clause", "The seats were damaged in a collision.")
    confirm(adrian)
    expect_status(adrian, "Approved")
    expect(adrian.locator(".letter")).to_contain_text("We will pay 3188.00 EUR.")


def test_a_cancelled_policy_can_only_be_rejected(stack: Stack, sign_in: SignIn) -> None:
    claim_id = stack.report_claim(
        "radu.ilie",
        policy_number="POL-2025-0009",
        incident_date="2026-07-15",  # cancelled on 30 June
        description="I drove into a pole.",
        amount_claimed="900.00",
        estimate=[{"line_id": "L1", "description": "Front bumper", "net": "900.00"}],
    )
    adrian = sign_in("Adrian")
    open_claim(adrian, claim_id)
    expect(adrian.get_by_text("The policy was cancelled on the incident date.")).to_be_visible()
    expect(adrian.get_by_role("radio")).to_have_count(1)
    expect(adrian.get_by_role("radio", name="Reject")).to_be_checked()


def test_an_invented_quote_never_becomes_a_payout(stack: Stack, sign_in: SignIn) -> None:
    """The model quotes a clause that does not say that, on every attempt."""
    claim_id = report_collision(stack, "900.00", "I hit a deer near the forest.")
    adrian = sign_in("Adrian")
    open_claim(adrian, claim_id)
    expect(adrian.get_by_text("did not pass the checks")).to_be_visible()
    expect(adrian.get_by_text("No amount proposed")).to_be_visible()
    expect(adrian.get_by_label("Approve as proposed")).to_have_count(0)
    # Nothing from the refused answer is filled in: Adrian has to say what happened.
    expect(adrian.get_by_label("What happened")).to_have_value("")
    assert stack.actions(claim_id).count("coverage_recheck") == 1  # one more try, not a loop
