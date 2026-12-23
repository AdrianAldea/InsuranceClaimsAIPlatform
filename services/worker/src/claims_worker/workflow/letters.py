"""The decision letter, from a fixed template. Code fills it in; no model writes it."""

from __future__ import annotations

from decimal import Decimal
from string import Template

APPROVED = Template(
    """Claim $reference

Dear customer,

We have assessed your claim for the incident on $incident_date under policy
$policy_number. We will pay $amount EUR.

$details
If you disagree with this decision, reply to this letter within 30 days.

Claims team"""
)

REJECTED = Template(
    """Claim $reference

Dear customer,

We have assessed your claim for the incident on $incident_date under policy
$policy_number. We cannot pay this claim.

Reason: $reason

If you disagree with this decision, reply to this letter within 30 days.

Claims team"""
)


def approval_letter(
    reference: str,
    incident_date: str,
    policy_number: str,
    amount: str,
    excess: str,
    limit: str | None,
    removed: list[str],
) -> str:
    """``limit``: the most the policy pays for this incident, when the costs are above it."""
    details = f"The excess of {excess} EUR has been deducted."
    if Decimal(excess) == 0:
        details = "No excess has been deducted."
    if limit:
        details = f"The policy pays up to {limit} EUR for this incident.\n{details}"
    if removed:
        details += "\nThese estimate lines are not covered: " + ", ".join(removed) + "."
    return APPROVED.substitute(
        reference=reference,
        incident_date=incident_date,
        policy_number=policy_number,
        amount=amount,
        details=details + "\n",
    )


def rejection_letter(reference: str, incident_date: str, policy_number: str, reason: str) -> str:
    return REJECTED.substitute(
        reference=reference,
        incident_date=incident_date,
        policy_number=policy_number,
        reason=reason or "the policy does not cover this incident.",
    )
