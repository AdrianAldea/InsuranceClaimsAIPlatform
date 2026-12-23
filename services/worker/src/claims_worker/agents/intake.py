"""The intake agent: turn the customer's words into facts, then list what is missing.

The split matters: the **model** reads free text (what happened, which parts, was the
other driver known). **Code** decides what is missing, from those facts and from a
document checklist per wording version. A model is good at reading; a checklist should
not depend on a model's mood.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from claims_worker.agents.prompts import as_data, ask, load_prompt

IncidentType = Literal["collision", "parked_damage", "hail_storm_flood", "theft", "glass", "other"]


class IntakeFacts(BaseModel):
    incident_type: IncidentType
    other_driver_known: bool | None = Field(
        description="true: details given; false: driver left or unknown; null: no other driver"
    )
    place: str = Field(
        description="Name of the town, road or country where it happened, copied from the "
        "customer's words; empty when there is no name"
    )
    country: str | None = Field(
        description="English name of the country the place is in, for example Romania; "
        "null when the text names no place"
    )
    damaged_parts: list[str]
    summary: str = Field(description="One or two sentences for the claims handler")


def extract_facts(
    model: BaseChatModel, description: str, answers: Sequence[str] = ()
) -> tuple[IntakeFacts, str]:
    """Return the facts and the version of the prompt that produced them."""
    prompt = load_prompt("intake")
    text = description + "".join(f"\n\nLater answer from the customer:\n{a}" for a in answers)
    messages = [SystemMessage(prompt.text), HumanMessage(as_data(text))]
    return ask(model, IntakeFacts, messages, prompt), prompt.version


# Documents each wording asks for, by incident type. The 2026 wording added the police
# report for a parked car hit by an unknown driver (clauses 4.2 and 8.3).
POLICE_REPORT_NEEDED: dict[str, set[str]] = {
    "COMP-2025": {"theft"},
    "COMP-2026": {"theft", "parked_damage_unknown_driver"},
}


def missing_items(
    facts: IntakeFacts,
    wording_version: str | None,
    documents: Sequence[str],
    estimate_lines: int,
) -> list[str]:
    """What the customer still has to send before the claim can be assessed."""
    missing: list[str] = []
    if estimate_lines == 0:
        missing.append("repair_estimate")
    case: str = facts.incident_type
    if facts.incident_type == "parked_damage" and facts.other_driver_known is False:
        case = "parked_damage_unknown_driver"
    needs_report = case in POLICE_REPORT_NEEDED.get(wording_version or "", set())
    if needs_report and "police_report" not in documents:
        missing.append("police_report")
    return missing
