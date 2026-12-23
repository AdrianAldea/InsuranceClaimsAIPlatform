"""Which limit and excess a claim uses, and in which countries the policy pays.

The amounts of the two hand tests of 2026-12-23 are here: stolen parts were paid above the
3,000 euro of clause 4.4, and a new windscreen was paid with the wrong excess (5.3).
"""

from __future__ import annotations

from datetime import date
from typing import Any, get_args

import pytest
from fastapi.testclient import TestClient
from langgraph.types import Command
from workflow_helpers import (
    COVERED_NO_REMOVALS,
    STAFF,
    Run,
    claim,
    intake_answer,
    lines,
    new_claim,
    status,
    worker_process,
)

from claims_api import schemas
from claims_worker.agents.intake import IncidentType
from claims_worker.policy_service import InMemoryPolicyService
from claims_worker.rules.cover_types import (
    COVER_CLAUSE,
    COVER_FOR_INCIDENT,
    COVER_TYPES,
    payout_terms,
)
from claims_worker.rules.territory import EEA_ONLY, EU, in_territory, named_country

ANA = InMemoryPolicyService().get_limits("POL-2026-0042", date(2026, 10, 5))


def terms(cover_type: str | None, wording: str = "COMP-2026", **changes: str) -> tuple[str, str]:
    result = payout_terms(cover_type, wording, {**ANA, **changes})
    return str(result.limit), str(result.excess)


# --- the rules ----------------------------------------------------------------------------


@pytest.mark.parametrize("cover_type", ["collision", "parked", "weather", None])
def test_the_normal_limit_and_excess(cover_type: str | None) -> None:
    assert terms(cover_type) == ("15000.00", "200.00")


def test_stolen_parts_have_their_own_limit() -> None:
    assert terms("theft_of_parts") == ("3000.00", "200.00")
    assert terms("theft_of_parts", "COMP-2025") == ("3000.00", "200.00")
    # A cover limit below 3,000 still holds.
    assert terms("theft_of_parts", coverLimit="2500.00") == ("2500.00", "200.00")


def test_the_glass_excess_depends_on_the_wording() -> None:
    assert terms("glass_repair") == ("15000.00", "0.00")
    assert terms("glass_replacement") == ("15000.00", "100.00")
    # 2025: "The excess applies to every glass claim."
    assert terms("glass_repair", "COMP-2025") == ("15000.00", "200.00")
    assert terms("glass_replacement", "COMP-2025") == ("15000.00", "200.00")


def test_the_api_and_the_worker_know_the_same_cover_types() -> None:
    assert get_args(schemas.CoverType) == COVER_TYPES
    assert set(COVER_CLAUSE) == set(COVER_TYPES)
    # Every kind of incident is mapped, and every cover type fits exactly one of them.
    assert set(COVER_FOR_INCIDENT) == set(get_args(IncidentType))
    assert sorted(t for fitting in COVER_FOR_INCIDENT.values() for t in fitting) == sorted(
        COVER_TYPES
    )


def test_territory() -> None:
    assert len(EU) == 27 and len(EU | EEA_ONLY) == 30
    assert in_territory("Romania") is True
    assert in_territory("Norway") is True  # in the EEA, not in the EU
    assert in_territory("The Netherlands") is True
    assert in_territory("Czech Republic") is True
    assert in_territory("switzerland") is False
    assert in_territory("United Kingdom") is False
    for unknown in (None, "", " null", "Unknown"):
        assert in_territory(unknown) is None


@pytest.mark.parametrize(
    ("country", "place", "words", "named"),
    [
        ("Switzerland", "Zurich", "On a trip to Zurich I drove into a bollard.", True),
        ("Switzerland", "", "It happened in switzerland.", True),
        ("Turkey", "Turkey", "I got a report from the Turkish police.", True),
        ("Switzerland", "near Zurich", "hit a deer near zurich", True),
        ("Romania", "Bulevardul Unirii", "Pe Bulevardul Unirii am lovit un stalp.", True),
        ("United Kingdom", "outside my block", "The car was parked outside my block.", False),
        ("United Kingdom", "Outside my block", "Outside my block. It was dark.", False),
        ("United Kingdom", "", "The garage says the control unit is broken.", False),
        ("United Kingdom", "London", "The car was parked outside my block.", False),
        ("null", "Zurich", "On a trip to Zurich", False),
    ],
)
def test_a_country_counts_only_when_the_customer_names_a_place(
    country: str, place: str, words: str, named: bool
) -> None:
    assert named_country(country, place, words) == (country if named else None)


# --- in the workflow ----------------------------------------------------------------------


def answer(cover_type: str, clause: str, quote: str) -> dict[str, Any]:
    citation = {"clause_id": clause, "quote": quote}
    return {**COVERED_NO_REMOVALS, "cover_type": cover_type, "citations": [citation]}


THEFT = answer("theft_of_parts", "4.4", "We pay for parts stolen from your car")
GLASS = answer("glass_replacement", "5.3", "repair or replace the windscreen, windows and sunroof")
STOLEN = lines(
    [
        {"id": "L1", "description": "Two front seats", "net": "2800.00", "vat": "588.00"},
        {"id": "L2", "description": "Radio unit", "net": "700.00", "vat": "147.00"},
    ]
)
WINDSCREEN = lines(
    [{"id": "L1", "description": "Replace windscreen", "net": "500.00", "vat": "105.00"}]
)


def test_stolen_parts_stop_at_3000_before_the_excess(wordings_loaded: str) -> None:
    run = Run([intake_answer("theft", None), THEFT], wordings_loaded)
    run.go(claim(estimate=STOLEN, amount_claimed="4235.00"))
    payout = run.state["payout"]
    assert (payout["amount"], payout["limit"], payout["capped_at_limit"]) == (
        "2800.00", "3000.00", True)  # fmt: skip
    run.go(Command(resume={"action": "approve", "user": "adrian", "role": "handler"}))
    outcome = run.state["outcome"]
    assert outcome["amount"] == "2800.00"
    assert "up to 3000.00 EUR for this incident" in outcome["letter"]
    assert "The excess of 200.00 EUR has been deducted." in outcome["letter"]


def test_a_new_windscreen_takes_the_glass_excess(wordings_loaded: str) -> None:
    run = Run([intake_answer("glass", None), GLASS], wordings_loaded)
    run.go(claim(estimate=WINDSCREEN, amount_claimed="605.00"))
    assert run.state["payout"]["amount"] == "505.00"
    run.go(Command(resume={"action": "approve", "user": "adrian", "role": "handler"}))
    assert run.state["outcome"]["amount"] == "505.00"
    assert "The excess of 100.00 EUR has been deducted." in run.state["outcome"]["letter"]


def test_a_repaired_windscreen_has_no_excess(wordings_loaded: str) -> None:
    run = Run(
        [intake_answer("glass", None), {**GLASS, "cover_type": "glass_repair"}], wordings_loaded
    )
    run.go(claim(estimate=WINDSCREEN, amount_claimed="605.00"))
    run.go(Command(resume={"action": "approve", "user": "adrian", "role": "handler"}))
    assert run.state["outcome"]["amount"] == "605.00"
    assert "No excess has been deducted." in run.state["outcome"]["letter"]


def test_an_assessment_from_before_cover_types_keeps_its_amount(wordings_loaded: str) -> None:
    """A claim that waits for a decision during the update: the person sees 4,035.00 and that
    is what approving pays. The new limit applies when they choose the cover type."""
    run = Run([intake_answer("theft", None), THEFT], wordings_loaded)
    run.go(claim(estimate=STOLEN, amount_claimed="4235.00"))
    old = {key: value for key, value in run.state["coverage"].items() if key != "cover_type"}
    run.graph.update_state(run.config, {"coverage": old}, as_node="route_decision")
    run.go(Command(resume={"action": "approve", "user": "adrian", "role": "handler"}))
    assert run.state["outcome"]["amount"] == "4035.00"


# --- the person corrects the cover type ---------------------------------------------------


def test_a_person_can_correct_the_cover_type(api: TestClient, wordings_loaded: str) -> None:
    """The agents call it parked damage; the handler sees that parts were stolen."""
    with worker_process(wordings_loaded, [intake_answer(known=True), COVERED_NO_REMOVALS]) as work:
        claim_id = new_claim(api)
        work()
        assert status(api, claim_id) == "ready_for_decision"
        url = f"/claims/{claim_id}/decision"
        body: dict[str, Any] = {"recommendation_version": 1, "action": "approve"}
        glass = {"cover_type": "glass_replacement"}
        refused = api.post(url, json={**body, **glass}, headers=STAFF)
        assert refused.status_code == 422 and "only used with action" in refused.text
        reason = {"action": "change", "reason_code": "wrong_clause", "reason": "Only glass."}
        unknown = {"cover_type": "injury"}
        assert api.post(url, json={**body, **reason, **unknown}, headers=STAFF).status_code == 422
        assert api.post(url, json={**body, **reason, **glass}, headers=STAFF).status_code == 202
        work()
    final = api.get(f"/claims/{claim_id}", headers=STAFF).json()
    assert final["amount_approved"] == "1740.00"  # 1840.00 - 100.00, not - 200.00
    history = api.get(f"/claims/{claim_id}/audit", headers=STAFF).json()
    decided = next(row for row in history if row["action"] == "decision_change")
    assert decided["detail"]["cover_type"] == "glass_replacement"


def test_the_team_lead_is_told_about_a_corrected_cover_type(wordings_loaded: str) -> None:
    """2,800.00 EUR for stolen parts; as a collision it is above what a handler may pay."""
    run = Run([intake_answer("theft", None), THEFT], wordings_loaded)
    big = lines([{"id": "L1", "description": "Front end", "net": "5000.00", "vat": "1050.00"}])
    run.go(claim(amount_claimed="6050.00", estimate=big))
    change = {"action": "change", "cover_type": "collision", "user": "adrian", "role": "handler"}
    assert run.go(Command(resume=change)) == {"type": "approval", "role": "team_lead"}
    note = run.state["review"]["problems"][-1]["text"]
    assert "5850.00 EUR" in note and note.endswith("changed the cover type to collision.")
