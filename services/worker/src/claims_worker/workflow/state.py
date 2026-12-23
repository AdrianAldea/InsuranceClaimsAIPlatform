"""What the workflow remembers about one claim between steps.

The checkpointer saves this after every step, as JSON in PostgreSQL, so only plain
values go in: strings, numbers, lists and dicts. Money is a string ("1400.00") and is
turned into ``Decimal`` where it is used, never into a float.

``total=False`` means every key is optional: each step adds the keys it produces. A step
returns only the keys it changed, and LangGraph merges them into the state, like a PATCH.
"""

from __future__ import annotations

from typing import Any, TypedDict


class EstimateLineState(TypedDict):
    id: str
    description: str
    net: str
    vat: str
    betterment: str


class ClaimState(TypedDict, total=False):
    # Set when the claim is submitted
    claim_id: str
    reference: str  # CLM-1001
    policy_number: str
    incident_date: str  # ISO date
    reported_on: str  # ISO date the claim was submitted
    description: str
    amount_claimed: str
    documents: list[str]
    estimate: list[EstimateLineState]

    # What the files say (the read_files step)
    document_facts: list[str]  # "police report, incident date: 2026-11-14"
    document_checks: dict[str, Any]  # problems, not_in_photos, signals; see rules/documents.py

    # Intake and the customer questions
    policy: dict[str, Any]
    facts: dict[str, Any]
    missing: list[str]
    answers: list[str]
    questions: int
    status_note: str

    # Assessment
    coverage: dict[str, Any]
    rechecks: int
    fraud: dict[str, Any]
    payout: dict[str, Any] | None
    review: dict[str, Any]
    decided_by_role: str

    # People
    specialist: dict[str, Any]
    decision: dict[str, Any]
    outcome: dict[str, Any]

    # Which prompt version produced each model answer, for the audit log
    prompt_versions: dict[str, str]
