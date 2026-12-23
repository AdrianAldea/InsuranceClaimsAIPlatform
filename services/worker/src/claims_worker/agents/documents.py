"""The document agent: reads the facts out of a report, each with the words that say it.

The model may only point at the text. Code then looks the quote up in the document: a fact
whose quote is not there word for word is dropped, and the place where the quote was found
becomes the highlighted spot on the handler's screen. So the model cannot invent a fact, and
it never has to know a position.
"""

from __future__ import annotations

import logging
import re
from datetime import date
from typing import Literal

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from claims_documents import ReadText
from claims_documents.estimate import Fact
from claims_worker.agents.prompts import as_data, ask, load_prompt

log = logging.getLogger(__name__)
LONGEST_TEXT = 12_000  # characters for the model: about 3,000 tokens
LONGEST_VALUE = 200

FactName = Literal[
    "report_number",
    "report_date",
    "incident_date",
    "place",
    "vehicle_registration",
    "other_driver",
    "what_happened",
]
DATES = {"report_date", "incident_date"}
COPIED = {"report_number", "vehicle_registration"}  # the value itself must be in the quote


class DocumentFact(BaseModel):
    name: FactName
    value: str = Field(description="The fact; a date as YYYY-MM-DD")
    quote: str = Field(description="The words of the document that say it, copied exactly")


class DocumentFacts(BaseModel):
    facts: list[DocumentFact] = Field(description="At most one of each name")


def read_facts(model: BaseChatModel, kind: str, read: ReadText) -> tuple[list[Fact], str]:
    """The facts that the document really states, and the version of the prompt."""
    prompt = load_prompt("documents")
    message = f"Kind of document: {kind}\n\nText:\n{as_data(read.text[:LONGEST_TEXT])}"
    messages = [SystemMessage(prompt.text), HumanMessage(message)]
    answer = ask(model, DocumentFacts, messages, prompt)
    facts: dict[str, Fact] = {}
    for fact in answer.facts:
        checked = _check(fact, read)
        if checked is None:
            log.info("dropped a %s that the document does not state", fact.name)
        else:
            facts.setdefault(fact.name, checked)
    return list(facts.values()), prompt.version


def _check(fact: DocumentFact, read: ReadText) -> Fact | None:
    value = " ".join(fact.value.split())[:LONGEST_VALUE]
    quote = " ".join(fact.quote.split())
    if fact.name in COPIED and _letters(value) not in _letters(quote):
        # qwen3:8b read "Accident report 118/2026" and quoted "Accident report 11". Such a
        # value is a copy, so it can be its own quote. It still has to stand in the document.
        quote = value
    source = read.find(quote)
    if not value or source is None:
        return None
    if fact.name in DATES and value not in _dates(quote):
        return None
    if fact.name == "report_number":
        value = _TITLE.sub("", value)
        if not re.search(r"\d", value):
            return None  # only the title of the document
    return Fact(fact.name, value, quote, source)


# The words in front of a number: "Accident report", "Invoice no.". A series such as "TM" in
# "TM 118" has two letters and stays.
_TITLE = re.compile(r"^(?:(?:[^\W\d_]{3,}(?:-[^\W\d_]+)*|no|nr)[.:]?\s+)+(?=.*\d)", re.IGNORECASE)


def _letters(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()


def _dates(text: str) -> set[str]:
    """Every date in the text as YYYY-MM-DD: 2026-11-14, 14.11.2026, 14/11/2026,
    14 November 2026."""
    found: list[tuple[str, str, str]] = []
    found += re.findall(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", text)
    found += [(y, m, d) for d, m, y in re.findall(r"\b(\d{1,2})[./](\d{1,2})[./](\d{4})\b", text)]
    for day, name, year in re.findall(r"\b(\d{1,2})\.? ([A-Za-z]{3,9})\.? (\d{4})\b", text):
        if name[:3].lower() in _MONTHS:
            found.append((year, str(_MONTHS.index(name[:3].lower()) + 1), day))
    dates = set()
    for year, month, day in found:
        try:
            dates.add(date(int(year), int(month), int(day)).isoformat())
        except ValueError:
            continue  # 2026-13-40 is a number that looks like a date
    return dates
