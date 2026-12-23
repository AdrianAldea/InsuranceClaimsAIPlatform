"""The review agent: a second model reads the coverage assessment before a person does.

Code checks come first (quotes found in the clause text, amounts add up; see
``workflow.nodes.review``). The model then helps with what needs a reader: an explanation that
contradicts the answer, a line removed without a reason, a fact that nobody stated.

**The model answers questions, code finds the problems.** The first version asked the model for
a list of problems. With qwen3:8b it found every planted error, and also "problems" that were
none ("L4 was removed, which is correct"), in 3 of 6 correct assessments. Now it answers five
small questions, and ``find_problems`` compares the answers with the assessment. A line that is
removed and really excluded can no longer become a problem.

Only "coverage" problems send the claim back to the coverage agent (once); "other" problems
are shown to the handler. In .NET terms this is a validator that is itself an LLM call: it may
add warnings, it never changes the data.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any, Literal

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from claims_worker.agents.coverage import ClaimFacts, checked_facts, documents_say
from claims_worker.agents.prompts import as_data, ask, load_prompt, one_line

# How many of the words of a source must stand in the claim. Below 1, because a model that
# copies a sentence often changes or drops a word.
SAME_WORDS = 0.7
_WORD = re.compile(r"[^\W_]+")


class StatedFact(BaseModel):
    words: str = Field(description="Copied from the explanation", max_length=300)
    source: str = Field(
        description="Copied from the description, the documents or the estimate; empty if they "
        "do not say it",
        max_length=300,
    )


class LineCheck(BaseModel):
    line_id: str = Field(description="Id of the estimate line, e.g. L3")
    why: str = Field(description="One short sentence", max_length=300)
    excluded: bool = Field(description="A quoted exclusion describes this line")


class ReviewResult(BaseModel):
    """What the model must return. The reason comes before each yes or no, because a model
    writes from left to right and a reason written afterwards only defends the answer."""

    facts: list[StatedFact] = Field(max_length=6)
    explanation_says: Literal["covered", "not_covered", "unclear"]
    clause_check: str = Field(description="One short sentence", max_length=300)
    clause_fits: bool
    lines: list[LineCheck]
    unrelated_lines: list[str] = Field(description="Line ids; empty if none")


class ReviewProblem(BaseModel):
    source: Literal["coverage", "other"]
    text: str


def review_assessment(
    model: BaseChatModel,
    claim: ClaimFacts,
    coverage: Mapping[str, Any],
) -> tuple[list[ReviewProblem], str]:
    """Return the problems and the version of the prompt that was used."""
    prompt = load_prompt("review")
    assessment = {
        key: coverage.get(key) for key in ("answer", "explanation", "citations", "removed_items")
    }
    message = (
        f"{_claim_text(claim)}\n\n"
        f"Assessment to check:\n{as_data(json.dumps(assessment, indent=1, ensure_ascii=False))}"
    )
    messages = [SystemMessage(prompt.text), HumanMessage(message)]
    answers = ask(model, ReviewResult, messages, prompt)
    return find_problems(answers, claim, coverage), prompt.version


def _claim_text(claim: ClaimFacts) -> str:
    """The claim without amounts: code checks those."""
    lines = "\n".join(f"{line.id}: {one_line(line.description)}" for line in claim.lines)
    facts = "\n".join(f"- {fact}" for fact in checked_facts(claim))
    return (
        f"Customer's description:\n{as_data(claim.description)}\n\n"
        f"{documents_say(claim)}"
        f"Facts checked by code:\n{facts}\n\n"
        f"Estimate lines:\n{as_data(lines)}"
    )


def find_problems(
    answers: ReviewResult, claim: ClaimFacts, coverage: Mapping[str, Any]
) -> list[ReviewProblem]:
    """Compare the model's answers with the assessment."""
    answer = coverage["answer"]
    texts = [
        f"The explanation says “{fact.words}”, which is not in the claim or its documents."
        for fact in answers.facts
        if _is_invented(fact, claim, coverage["explanation"])
    ]
    if answer != "unclear":  # an unclear answer goes to a person in any case
        if (says := answers.explanation_says) != answer:
            text = f"The answer is “{answer}”, but the explanation reads as “{says}”."
            texts.append(text.replace("_", " "))
        if not answers.clause_fits:
            quoted = ", ".join(c["clause_id"] for c in coverage["citations"])
            texts.append(f"Clause {quoted} may not fit the incident: {answers.clause_check}")
    problems = [ReviewProblem(source="coverage", text=text) for text in texts]
    return problems + _line_problems(answers, coverage) if answer == "covered" else problems


def _line_problems(answers: ReviewResult, coverage: Mapping[str, Any]) -> list[ReviewProblem]:
    removed = {item["line_id"]: item["clause_id"] for item in coverage["removed_items"]}
    problems = []
    for line in answers.lines:
        if line.excluded and line.line_id not in removed:
            text = f"Line {line.line_id} is paid, but an exclusion may apply: {line.why}"
        elif not line.excluded and line.line_id in removed:
            clause = removed[line.line_id]
            text = f"Line {line.line_id} is not paid, but clause {clause} may not fit: {line.why}"
        else:
            continue
        problems.append(ReviewProblem(source="coverage", text=text))
    problems += [
        ReviewProblem(
            source="other", text=f"Line {line_id} may have nothing to do with this incident."
        )
        for line_id in answers.unrelated_lines
        if line_id not in removed
    ]
    return problems


def _is_invented(fact: StatedFact, claim: ClaimFacts, explanation: str) -> bool:
    """True when the explanation says it and the source is empty or not in the claim. The model
    can invent a source too, so its word is not enough."""
    if not _is_in(fact.words, explanation) or "clause" in fact.words.lower():
        return False
    return not fact.source.strip() or not _is_in(fact.source, _claim_text(claim))


def _is_in(quote: str, text: str) -> bool:
    words, known = _WORD.findall(quote.lower()), set(_WORD.findall(text.lower()))
    return bool(words) and sum(word in known for word in words) >= SAME_WORDS * len(words)
