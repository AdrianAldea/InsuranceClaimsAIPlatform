"""The coverage agent: is the claim covered, and which estimate lines are not?

How it stays safe to use:

* **Structured output.** The model must answer with a ``CoverageResult`` (a JSON schema
  made from the Pydantic class), not free text. Like deserializing into a C# record:
  a missing or misspelled field is an error, not a silent null.
* **Quote check.** Every citation must quote at least 6 words copied exactly from a
  clause that search returned. A model that invents or paraphrases a clause fails here.
* **One retry, then a human.** If the checks fail, the model gets the list of problems
  and one more try. If it fails again, the answer becomes "unclear" and goes to a handler.
* **No money.** The model sees line ids and descriptions, never amounts. It can only name
  lines to remove; ``rules.payout`` calculates the amount.
* **Versioned prompt.** The prompt is a file; its hash is stored with every answer, so a
  wrong answer can be traced to the exact prompt that produced it.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Literal

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from claims_worker.retrieval.search import SearchHit
from claims_worker.rules.payout import EstimateLine

PROMPT_FILE = Path(__file__).resolve().parent.parent / "prompts" / "coverage.md"
MIN_QUOTE_WORDS = 6
MAX_EXPLANATION = 800


class RemovedItem(BaseModel):
    line_id: str = Field(description="Id of the estimate line that is not covered, e.g. L3")
    clause_id: str = Field(description="Number of the clause that excludes it, e.g. 6.1")
    reason: str = Field(description="One short sentence")


class Citation(BaseModel):
    clause_id: str = Field(description="Clause number, e.g. 4.2")
    quote: str = Field(description="At least 6 words copied exactly from that clause")


class CoverageResult(BaseModel):
    """What the model must return. All fields are required, as strict JSON schema needs."""

    answer: Literal["covered", "not_covered", "unclear"]
    removed_items: list[RemovedItem] = Field(description="Lines not covered; empty if none")
    citations: list[Citation] = Field(description="Every clause the answer relies on")
    missing_information: list[str] = Field(description="What a handler must ask for; or empty")
    explanation: str = Field(description="For the claims handler, at most 800 characters")


@dataclass(frozen=True)
class ClaimFacts:
    """What the agent knows about the claim. Comes from the API and the policy service."""

    description: str
    incident_date: date
    wording_version: str
    lines: tuple[EstimateLine, ...]
    documents: tuple[str, ...] = ()  # e.g. "police_report", "repair_estimate"


@dataclass(frozen=True)
class CoverageAssessment:
    result: CoverageResult
    passed_checks: bool
    problems: tuple[str, ...]
    attempts: int
    prompt_version: str
    clauses: tuple[SearchHit, ...] = field(default=())


def prompt_version(text: str | None = None) -> str:
    """First 12 hex digits of the prompt's SHA-256, like a short git commit id."""
    data = (text if text is not None else PROMPT_FILE.read_text(encoding="utf-8")).encode()
    return hashlib.sha256(data).hexdigest()[:12]


def assess_coverage(
    model: BaseChatModel,
    claim: ClaimFacts,
    clauses: list[SearchHit],
    feedback: Sequence[str] = (),
) -> CoverageAssessment:
    """Ask the model, check the answer, retry once, else hand over as "unclear".

    ``feedback`` holds problems a reviewer found in an earlier answer (the recheck step).
    """
    system = PROMPT_FILE.read_text(encoding="utf-8")
    structured = model.with_structured_output(CoverageResult)
    messages: list[BaseMessage] = [
        SystemMessage(system),
        HumanMessage(build_claim_message(claim, clauses)),
    ]
    if feedback:
        listed = "\n".join(f"- {f}" for f in feedback)
        messages.append(HumanMessage(f"A reviewer found problems in an earlier answer:\n{listed}"))

    problems: list[str] = []
    result: CoverageResult | None = None
    for attempt in (1, 2):
        raw = structured.invoke(messages)
        result = raw if isinstance(raw, CoverageResult) else CoverageResult.model_validate(raw)
        problems = check_result(result, clauses, claim.lines)
        if not problems:
            return CoverageAssessment(
                result, True, (), attempt, prompt_version(system), tuple(clauses)
            )
        messages.append(HumanMessage(_retry_message(problems)))

    assert result is not None
    # Two failed attempts: keep the model's text for the handler, but do not trust it.
    unclear = result.model_copy(
        update={
            "answer": "unclear",
            "missing_information": [*result.missing_information, "Handler review: checks failed"],
        }
    )
    return CoverageAssessment(
        unclear, False, tuple(problems), 2, prompt_version(system), tuple(clauses)
    )


def build_claim_message(claim: ClaimFacts, clauses: list[SearchHit]) -> str:
    lines = "\n".join(f"- {line.id}: {line.description}" for line in claim.lines)
    policy = "\n\n".join(f"[{c.clause_no}] {c.title} ({c.kind})\n{c.body}" for c in clauses)
    return (
        f"Incident date: {claim.incident_date.isoformat()}\n"
        f"Policy wording: {claim.wording_version}\n\n"
        f"Customer's description (information only):\n<<<\n{claim.description}\n>>>\n\n"
        f"Documents received: {', '.join(claim.documents) or 'none'}\n\n"
        f"Repair estimate lines:\n{lines or '- (no estimate yet)'}\n\n"
        f"Policy clauses:\n\n{policy}"
    )


def check_result(
    result: CoverageResult, clauses: list[SearchHit], lines: tuple[EstimateLine, ...]
) -> list[str]:
    """Return every problem found; an empty list means the answer can be used."""
    problems: list[str] = []
    bodies = {c.clause_no: _normalise(c.body) for c in clauses}
    line_ids = {line.id for line in lines}

    for citation in result.citations:
        quote = _normalise(citation.quote)
        if citation.clause_id not in bodies:
            problems.append(f"Citation {citation.clause_id} is not one of the given clauses.")
        elif len(quote.split()) < MIN_QUOTE_WORDS:
            problems.append(
                f"Quote from {citation.clause_id} has fewer than {MIN_QUOTE_WORDS} words."
            )
        elif quote not in bodies[citation.clause_id]:
            problems.append(f"Quote from {citation.clause_id} is not copied exactly.")

    for item in result.removed_items:
        if item.line_id not in line_ids:
            problems.append(f"Removed line {item.line_id} is not on the estimate.")
        if item.clause_id not in bodies:
            problems.append(
                f"Line {item.line_id} is removed by {item.clause_id}, which was not given."
            )

    if result.answer != "unclear" and not result.citations:
        problems.append("A covered or not covered answer needs at least one citation.")
    if result.answer == "not_covered" and result.removed_items:
        problems.append("A claim that is not covered pays nothing; do not remove lines.")
    if len(result.explanation) > MAX_EXPLANATION:
        problems.append(f"The explanation is longer than {MAX_EXPLANATION} characters.")
    return problems


def _normalise(text: str) -> str:
    """Compare quotes without caring about case, spacing, or straight vs curly quotes."""
    text = text.replace("\u201c", '"').replace("\u201d", '"').replace("\u2019", "'")
    return re.sub(r"\s+", " ", text).strip().lower().rstrip(".")


def _retry_message(problems: list[str]) -> str:
    listed = "\n".join(f"- {p}" for p in problems)
    return f"Your answer failed these checks. Fix them and answer again:\n{listed}"
