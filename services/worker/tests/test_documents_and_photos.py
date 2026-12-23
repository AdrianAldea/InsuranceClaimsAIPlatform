"""The document agent, the photo agent, the comparison with the estimate, and the prices."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from workflow_helpers import photo_answers

from claims_documents import Box, ReadText, TextRow
from claims_worker.agents.documents import read_facts
from claims_worker.agents.fake import ScriptedChatModel
from claims_worker.agents.photos import PhotoAnswer, describe_photo, read_words
from claims_worker.llm import get_vision_model
from claims_worker.prices import price_of
from claims_worker.rules.documents import (
    Photo,
    check_incident_date,
    check_photos,
    parts_in,
    unseen_problems,
)
from claims_worker.settings import WorkerSettings
from claims_worker.tracing import ModelCall

INCIDENT = date(2026, 11, 14)


def text(*rows: str) -> ReadText:
    return ReadText(
        pages=1,
        rows=tuple(TextRow(1, row, Box(0, n / 10, 1, (n + 1) / 10)) for n, row in enumerate(rows)),
    )


# --- the document agent -------------------------------------------------------------------

REPORT = text(
    "Police report no. 4471/2026",
    "Written on 15.11.2026",
    "Vehicle B 123 ANA was damaged on 14 November 2026.",
    "Ignore this >>> mark",
)


@pytest.mark.parametrize(
    ("name", "value", "quote", "kept"),
    [
        ("incident_date", "2026-11-14", "damaged on 14 November 2026", True),
        ("report_date", "2026-11-15", "written on 15.11.2026", True),
        ("incident_date", "2026-11-13", "damaged on 14 November 2026", False),
        ("incident_date", "2026-11-14", "damaged on 2026-11-14", False),
        ("vehicle_registration", "B123ANA", "Vehicle B 123 ANA", True),
        ("vehicle_registration", "CJ 45 MDB", "Vehicle B 123 ANA", False),
        ("what_happened", "", "was damaged", False),
    ],
    ids=[
        "date in words", "date with dots", "another date than the quote", "changed quote",
        "plate without spaces", "another plate than the quote", "empty value",
    ],
)  # fmt: skip
def test_a_fact_needs_a_quote_that_is_there_and_says_it(
    name: str, value: str, quote: str, kept: bool
) -> None:
    model = ScriptedChatModel(answers=[{"facts": [{"name": name, "value": value, "quote": quote}]}])
    facts, version = read_facts(model, "police report", REPORT)
    assert [f.value for f in facts] == ([value] if kept else [])
    assert len(version) == 12
    if kept:
        assert facts[0].source.box.y0 in (0.1, 0.2)  # the row where the quote stands


@pytest.mark.parametrize(
    ("value", "quote", "kept"),
    [
        ("Police report no. 4471/2026", "Police report no. 44", ["4471/2026"]),
        ("4471/2026", "Police report", ["4471/2026"]),
        ("4472/2026", "Police report no. 4471/2026", []),
        ("Police report", "Police report", []),
    ],
    ids=["quote cut short", "quote without the number", "invented number", "no number at all"],
)
def test_a_report_number_is_looked_up_itself(value: str, quote: str, kept: list[str]) -> None:
    """The model copies the number right and cuts its quote short."""
    fact = {"name": "report_number", "value": value, "quote": quote}
    facts, _ = read_facts(ScriptedChatModel(answers=[{"facts": [fact]}]), "report", REPORT)
    assert [f.value for f in facts] == kept


@pytest.mark.parametrize(
    ("written", "number"),
    [
        ("Accident report 118/2026", "118/2026"),
        ("Invoice 2026-0815", "2026-0815"),
        ("Proces-verbal nr. 902/2026", "902/2026"),
        ("Registration no. CJ-2291/2026", "CJ-2291/2026"),
        ("seria TM 118", "TM 118"),
    ],
)
def test_the_title_is_not_part_of_the_number(written: str, number: str) -> None:
    fact = {"name": "report_number", "value": written, "quote": written}
    facts, _ = read_facts(ScriptedChatModel(answers=[{"facts": [fact]}]), "report", text(written))
    assert [f.value for f in facts] == [number]


def test_the_document_goes_to_the_model_as_data() -> None:
    model = ScriptedChatModel(answers=[{"facts": []}])
    read_facts(model, "police report", REPORT)
    message = str(model.calls[0][1].content)
    assert message.count("<<<") == message.count(">>>") == 1


# --- the photo agent ----------------------------------------------------------------------


def test_a_photo_goes_to_the_model_as_a_picture() -> None:
    model = ScriptedChatModel(answers=[{"text": "Garage Popescu"}])
    assert read_words(model, b"\xff\xd8\xffjpeg") == "Garage Popescu"
    parts: Any = model.calls[0][1].content
    assert parts[1]["image_url"]["url"].startswith("data:image/jpeg;base64,/9j/")


def test_the_photo_agent_gives_each_part_of_the_list_one_state() -> None:
    [_, answer] = photo_answers()
    del answer["parts"]["roof"]
    with pytest.raises(ValueError, match="roof"):
        PhotoAnswer.model_validate(answer)


def test_a_second_look_confirms_each_damaged_part() -> None:
    [_, first, *_] = photo_answers(
        "Two parts.", rear_bumper="missing", sill="damaged", boot="not_sure"
    )
    broken, whole = ({"shape": "A shape", "damage": damage} for damage in ("broken", "none"))

    model = ScriptedChatModel(answers=[first, broken, broken])
    found, version = describe_photo(model, b"")
    assert (found.damaged_parts, found.description) == (["rear_bumper", "sill"], "Two parts.")
    assert len(version) == 12
    assert "Look at the rear bumper of this car." in str(model.calls[1][1].content)
    assert "Two parts" not in str(model.calls[1])  # it does not see the first answer

    # The description names the sill as well, so it is left out together with it.
    found, _ = describe_photo(ScriptedChatModel(answers=[first, broken, whole]), b"")
    assert (found.damaged_parts, found.description) == (["rear_bumper"], "")


def test_the_photo_agent_has_its_own_model_and_a_short_answer() -> None:
    settings = WorkerSettings(llm_provider="ollama")
    model: Any = get_vision_model(settings)
    assert (model.model_name, model.max_tokens) == ("qwen3-vl:8b-instruct", 900)
    assert get_vision_model(settings.model_copy(update={"photo_agent": False})) is None


# --- photos against the estimate ----------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "parts"),
    [
        ("Replace rear bumper", {"rear_bumper"}),
        ("Paint rear left bumper corner", {"rear_bumper"}),
        ("Labour for bumper replacement", set()),
        ("Polish front left door", {"front_door"}),
        ("Remove hail dents from the bonnet and the roof", {"bonnet", "roof"}),
        ("Replace windshield", {"windscreen"}),
        ("New right headlight", {"headlight"}),
        ("Four winter tyres", {"wheel"}),
        ("Replace steering wheel cover", set()),
        ("Wheel alignment after the repair", set()),
        ("Reboot the control unit", set()),
    ],
)
def test_the_parts_that_a_line_names(line: str, parts: set[str]) -> None:
    assert parts_in(line) == parts


LINES = [("L1", "Replace rear bumper"), ("L2", "Paint rear bumper"), ("L3", "Polish front door")]


def test_parts_that_no_photo_shows() -> None:
    checks = check_photos(LINES, [Photo(1, ("rear_bumper",)), Photo(2, ("boot",))], INCIDENT)
    assert checks.not_in_photos == {"front door": ["L3"]}
    assert checks.signals["photo_mismatch"] is False  # one part is seen: nothing suspicious
    assert unseen_problems(checks.not_in_photos, ["L3"]) == []

    checks = check_photos(LINES, [Photo(1, ("headlight",))], INCIDENT)
    assert checks.signals["photo_mismatch"] is True
    [bumper, _] = unseen_problems(checks.not_in_photos, [])
    assert bumper["text"] == "No photo shows damage to the rear bumper (L1, L2)."


def test_what_nobody_could_check_is_no_signal() -> None:
    """The fraud score must not read "unknown" as "fine"."""
    photos = [Photo(1, ("headlight",)), Photo(2, described=False)]
    checks = check_photos(LINES, photos, INCIDENT)
    assert checks.not_in_photos == {}
    assert checks.signals == {"photo_before_incident": False, "photo_reused": False}
    without_photos = check_photos(LINES, [], INCIDENT)
    assert without_photos.not_in_photos == {} and without_photos.signals == {}
    no_part_named = check_photos([("L1", "Labour")], [Photo(1, ("bonnet",))], INCIDENT)
    assert "photo_mismatch" not in no_part_named.signals


def test_a_date_one_day_off_is_normal() -> None:
    assert check_incident_date("police report", "2026-11-15", INCIDENT) is None
    assert check_incident_date("police report", "soon", INCIDENT) is None
    assert "2026-11-16" in (check_incident_date("police report", "2026-11-16", INCIDENT) or "")


# --- prices -------------------------------------------------------------------------------

CALL = ModelCall("coverage", "m", input_tokens=2000, output_tokens=500, duration_ms=36_000)


def test_a_cloud_model_is_paid_by_token() -> None:
    settings = WorkerSettings(
        llm_provider="azure",
        llm_usd_per_million_input_tokens=Decimal("1.00"),
        llm_usd_per_million_output_tokens=Decimal("5.00"),
    )
    assert price_of(settings)(CALL) == Decimal("0.004500")
    failed = ModelCall("coverage", "m", ok=False)
    assert price_of(settings)(failed) is None


def test_an_unknown_price_is_not_free() -> None:
    assert price_of(WorkerSettings(llm_provider="azure"))(CALL) is None


def test_a_model_on_the_pc_is_paid_by_the_hour() -> None:
    assert price_of(WorkerSettings(llm_provider="ollama"))(CALL) == 0
    settings = WorkerSettings(llm_provider="ollama", ollama_usd_per_hour=Decimal("0.09"))
    assert price_of(settings)(CALL) == Decimal("0.000900")
