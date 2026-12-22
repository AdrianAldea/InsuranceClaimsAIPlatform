"""Shared pieces for the workflow tests: scripted model answers and a claim builder."""

from __future__ import annotations

from datetime import date
from typing import Any

from claims_worker.agents.fake import ScriptedChatModel
from claims_worker.llm import HashingEmbeddings
from claims_worker.policy_service import InMemoryPolicyService
from claims_worker.workflow.context import WorkflowContext
from claims_worker.workflow.state import ClaimState

ANA_LINES = [
    {"id": "L1", "description": "Replace rear bumper", "net": "661.16", "vat": "138.84"},
    {"id": "L2", "description": "Paint rear bumper", "net": "495.87", "vat": "104.13"},
    {"id": "L3", "description": "Labour for bumper replacement", "net": "165.29", "vat": "34.71"},
    {"id": "L4", "description": "Polish front left door", "net": "198.35", "vat": "41.65"},
]


def lines(raw: list[dict[str, str]]) -> list[Any]:
    return [{**line, "betterment": "0"} for line in raw]


def claim(**changes: Any) -> ClaimState:
    state: dict[str, Any] = {
        "claim_id": "00000000-0000-0000-0000-000000000001",
        "reference": "CLM-1001",
        "policy_number": "POL-2026-0042",
        "incident_date": "2026-11-14",
        "reported_on": "2026-11-15",
        "description": "Someone hit my parked car overnight and drove off.",
        "amount_claimed": "1840.00",
        "documents": ["police_report", "repair_estimate"],
        "estimate": lines(ANA_LINES),
    }
    state.update(changes)
    return state  # type: ignore[return-value]


def intake_answer(kind: str = "parked_damage", known: bool | None = False) -> dict[str, Any]:
    return {
        "incident_type": kind,
        "other_driver_known": known,
        "place": "street",
        "damaged_parts": ["rear bumper"],
        "summary": "Parked car hit by an unknown driver.",
    }


COVERED = {
    "answer": "covered",
    "removed_items": [{"line_id": "L4", "clause_id": "6.1", "reason": "Door not damaged"}],
    "citations": [
        {"clause_id": "4.2", "quote": "caused by another vehicle while your car is parked"},
        {"clause_id": "6.1", "quote": "cosmetic work, such as polishing, on panels"},
    ],
    "missing_information": [],
    "explanation": "Covered under 4.2. Polishing an undamaged door is excluded by 6.1.",
}
INVENTED = {
    **COVERED,
    "citations": [{"clause_id": "4.2", "quote": "we pay for absolutely all damage"}],
}
COVERED_NO_REMOVALS = {
    **COVERED,
    "removed_items": [],
    "citations": [COVERED["citations"][0]],
}


def context(answers: list[Any], database_url: str) -> tuple[WorkflowContext, ScriptedChatModel]:
    model = ScriptedChatModel(answers=answers)
    embedder = HashingEmbeddings()
    ctx = WorkflowContext(
        model=model,
        embeddings=embedder,
        embedding_model=embedder.model_id,
        policy=InMemoryPolicyService(today=date(2026, 12, 21)),
        database_url=database_url,
        today=date(2026, 12, 21),
    )
    return ctx, model


# Two lines: the agents remove L2 under 6.1, which keeps the payout under 5,000 EUR.
BIG_LINES = [
    {
        "id": "L1",
        "description": "Replace rear bumper and boot lid",
        "net": "3000.00",
        "vat": "630.00",
    },
    {"id": "L2", "description": "Polish front left door", "net": "1500.00", "vat": "315.00"},
]
COVERED_TWO_LINES = {
    **COVERED,
    "removed_items": [{"line_id": "L2", "clause_id": "6.1", "reason": "Door not damaged"}],
}
