"""PDF uploads through nginx, and what one person may not see of another's claim."""

from __future__ import annotations

from pathlib import Path

import pytest
from playwright.sync_api import Page, expect
from screen import SignIn, claim_id_of, open_claim, report_collision
from simple_pdf import make_pdf
from stack import Stack

MB = 1024 * 1024


def pdf_file(name: str, content: bytes) -> dict[str, object]:
    return {"name": name, "mimeType": "application/pdf", "buffer": content}


def report_with_pdf(page: Page, content: bytes) -> str:
    page.get_by_role("link", name="Report a claim").click()
    page.get_by_label("Date of the incident").fill("2026-11-14")
    page.get_by_label("What happened?").fill("My car was parked outside my block when it was hit.")
    page.get_by_label("Repair estimate:").set_input_files(
        pdf_file("estimate.pdf", content)  # type: ignore[arg-type]
    )
    page.get_by_role("button", name="Submit the claim").click()
    return claim_id_of(page)


def test_a_refused_estimate_can_be_replaced(sign_in: SignIn, samples: Path) -> None:
    ana = sign_in("Ana")
    report_with_pdf(ana, make_pdf([["L1 Bumper 100.00 21.00", "Total 100.00 21.00 999.00"]]))
    expect(ana.get_by_text("total says 999.00")).to_be_visible()  # why it was refused
    expect(ana.locator(".status-line")).to_have_text("Draft")

    ana.get_by_label("File", exact=True).set_input_files(samples / "ana-repair-estimate.pdf")
    expect(ana.get_by_role("cell", name="Replace rear bumper")).to_be_visible()
    ana.get_by_role("button", name="Submit the claim").click()
    expect(ana.get_by_text("Please send a police report.")).to_be_visible()


def test_a_draft_can_be_deleted(stack: Stack, sign_in: SignIn) -> None:
    ana = sign_in("Ana")
    claim_id = report_with_pdf(ana, b"not a PDF at all")
    expect(ana.get_by_text("only PDF files and JPEG or PNG photos are accepted")).to_be_visible()
    ana.get_by_role("button", name="Delete the draft").click()
    expect(ana.get_by_role("heading", name="My claims")).to_be_visible()
    stack.call("GET", f"/claims/{claim_id}", "ana", expect=404)


@pytest.mark.parametrize(
    ("size", "message"),
    [
        (5 * MB, "Uploaded: big.pdf"),
        (5 * MB + 1, "the file is larger than 5 MB"),  # the API's message, not nginx's 413
    ],
)
def test_the_5_mb_limit_through_nginx(sign_in: SignIn, size: int, message: str) -> None:
    ana = sign_in("Ana")
    report_with_pdf(ana, b"not a PDF at all")  # leaves a draft
    report = make_pdf([["Police report 123"]])
    ana.get_by_label("Upload a PDF").select_option("police_report")
    ana.get_by_label("File", exact=True).set_input_files(
        pdf_file("big.pdf", report + b"\n" * (size - len(report)))  # type: ignore[arg-type]
    )
    expect(ana.get_by_text(message)).to_be_visible()


def test_customers_see_only_their_own_claims_and_no_internal_steps(
    stack: Stack, sign_in: SignIn
) -> None:
    claim_id = report_collision(stack, "900.00")
    stack.wait_for_status(claim_id, "ready_for_decision")
    reference = stack.call("GET", f"/claims/{claim_id}", "ana")["reference"]

    ana = sign_in("Ana")
    open_claim(ana, claim_id)
    expect(ana.locator(".status-line")).to_have_text("Being assessed")
    for internal in ("Recommendation", "Fraud score", "Model calls", "History", "Proposed"):
        expect(ana.get_by_text(internal)).to_have_count(0)

    mihai = sign_in("Mihai")
    expect(mihai.get_by_text("No claims yet.")).to_be_visible()
    with mihai.expect_response("**/events?*") as live_updates:
        mihai.goto(f"/#/claims/{claim_id}")
    assert live_updates.value.status == 404  # not a 200 that breaks off
    expect(mihai.get_by_text("claim not found")).to_be_visible()

    adrian = sign_in("Adrian")
    expect(adrian.get_by_role("link", name=reference)).to_be_visible()
