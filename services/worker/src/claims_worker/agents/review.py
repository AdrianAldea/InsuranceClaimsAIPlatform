"""The review agent: a second model reads the coverage assessment before a person does.

Code checks come first (quotes found in the clause text, amounts add up; see
``workflow.nodes.review``). The model then helps with what needs a reader: an explanation that
contradicts the answer, a line removed without a reason, a fact that nobody stated.

**It checks blind, and code compares.** The first version showed the model the assessment and
asked for the problems. qwen3:8b then also reported things that were right ("L4 was removed,
which is correct"), in 7 of 18 correct assessments. The second version asked small questions,
and the model copied the mistakes: it saw "L1 removed: a new bumper is cosmetic work" and agreed.
Now it does not see the answer, or which lines were removed. It gives its own reading, and
``find_problems`` compares the two.

**It points, and does not say yes or no.** Asked "does the clause fit?", the model wrote "Yes,
the clause applies" and then ``false``. So it copies words or names a clause, and code decides.

Every problem sends the claim back to the coverage agent, once. In .NET terms this is a
validator that is itself an LLM call: it may add warnings, it never changes the data.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from typing import Any, Literal

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from claims_worker.agents.coverage import ClaimFacts, checked_facts, documents_say
from claims_worker.agents.prompts import as_data, ask, load_prompt, one_line

# Limits for the model's answer. Without them it sometimes went on until its last token.
MAX_STATEMENTS = 12
MAX_LINES = 30  # of a longer estimate, the lines that are not paid are always among them
SHORT = 200  # characters

# How many of the longer words of a text must stand in the claim. Below 1, because a model that
# copies a sentence often changes or drops a word.
SAME_WORDS = 0.7
_WORD = re.compile(r"[^\W_]+")
_LONGER = 4  # letters; shorter words are in every text
_STEM = 5  # letters that are compared, so that "cracked" and "cracks" are the same word
_REPORTING = {"also", "claim", "customer", "said", "says", "sent", "that", "this", "with"}
_CLAUSE_NUMBER = re.compile(r"\d+\.\d+")
_SENTENCE_END = re.compile(r"(?<=[\w)][.!?])\s+(?=[A-Z])")
# A sentence with one of these words is about the policy or about the repair, such as "both
# lines are needed". The other questions check those; here the model often calls them invented,
# because the customer of course did not say them.
_ABOUT_POLICY = r"clauses?|policy|paid|pays?|cover(?:s|ed)?|exclu\w+"
_NOT_ABOUT_THE_CLAIM = re.compile(
    rf"\b(?:{_ABOUT_POLICY}|lines?|repairs?|replac\w+)\b", re.IGNORECASE
)
_POLICY_WORDS = re.compile(rf"\b(?:{_ABOUT_POLICY}|\d+\.\d+)\b", re.IGNORECASE)


class StatementCheck(BaseModel):
    number: int
    evidence: str = Field(description="Words copied from the claim, or: nothing", max_length=SHORT)
    verdict: Literal["in_claim", "not_in_claim"]


class LineCheck(BaseModel):
    line_id: str = Field(description="Id of the estimate line, e.g. L3", max_length=10)
    why: str = Field(description="One short sentence", max_length=SHORT)
    excluded: bool = Field(description="A clause that excludes something describes this line")


class ReviewResult(BaseModel):
    """What the model must return. The reason comes before each yes or no, because a model
    writes from left to right and a reason written afterwards only defends the answer."""

    statements: list[StatementCheck] = Field(max_length=MAX_STATEMENTS)
    conclusion: str = Field(description="Words copied from the explanation", max_length=SHORT)
    explanation_says: Literal["covered", "not_covered", "unclear"]
    clause_check: str = Field(description="What happened, in one sentence", max_length=SHORT)
    clause: str = Field(description="Number of the clause, such as 4.2, or: none", max_length=20)
    lines: list[LineCheck] = Field(max_length=MAX_LINES)


def review_assessment(
    model: BaseChatModel,
    claim: ClaimFacts,
    coverage: Mapping[str, Any],
) -> tuple[list[str], str]:
    """Return the problems and the version of the prompt that was used."""
    prompt = load_prompt("review")
    said = statements(coverage["explanation"])
    numbered = "\n".join(f"{number}. {text}" for number, text in enumerate(said, start=1))
    clauses = "\n".join(f"[{c['clause_id']}] {one_line(c['quote'])}" for c in coverage["citations"])
    message = (
        f"{_claim_text(claim, _removed(coverage))}\n\n"
        f"Clauses of the policy:\n{as_data(clauses or 'none')}\n\n"
        f"Explanation:\n{as_data(' '.join(about_the_answer(claim, coverage)))}\n\n"
        f"Statements:\n{as_data(numbered or 'none')}"
    )
    messages = [SystemMessage(prompt.text), HumanMessage(message)]
    answers = ask(model, ReviewResult, messages, prompt)
    return find_problems(answers, claim, coverage), prompt.version


def statements(explanation: str) -> list[str]:
    """The sentences of the explanation that are about what happened."""
    found = [text for text in _sentences(explanation) if not _NOT_ABOUT_THE_CLAIM.search(text)]
    return found[:MAX_STATEMENTS]


def about_the_answer(claim: ClaimFacts, coverage: Mapping[str, Any]) -> list[str]:
    """The explanation without the sentences about lines that are not paid.

    "The scratch is excluded, it existed before" ends a right explanation of a covered claim.
    The model then read the whole explanation as "not covered". It also must not be told which
    lines were removed.
    """
    names = {line.id: line.description for line in claim.lines}
    known = {
        word
        for item in coverage["removed_items"]
        for word in _stems(f"{names.get(item['line_id'], '')} {item['reason']}")
    }
    sentences = _sentences(coverage["explanation"])
    kept = [text for text in sentences if not _stands_in(_POLICY_WORDS.sub(" ", text), known)]
    return kept or sentences


def _sentences(explanation: str) -> list[str]:
    return _SENTENCE_END.split(one_line(explanation))


def _removed(coverage: Mapping[str, Any]) -> dict[str, str]:
    """Line id -> the clause that it is not paid by."""
    return {item["line_id"]: item["clause_id"] for item in coverage["removed_items"]}


def _claim_text(claim: ClaimFacts, removed: Mapping[str, str]) -> str:
    """The claim without amounts: code checks those."""
    first = sorted(claim.lines, key=lambda line: line.id not in removed)[:MAX_LINES]
    lines = "\n".join(f"{ln.id}: {one_line(ln.description)}" for ln in claim.lines if ln in first)
    facts = "\n".join(f"- {fact}" for fact in checked_facts(claim))
    return (
        f"The customer wrote:\n{as_data(claim.description)}\n\n"
        f"{documents_say(claim)}"
        f"Facts checked by code:\n{facts}\n\n"
        f"Estimate lines:\n{as_data(lines)}"
    )


def find_problems(
    answers: ReviewResult, claim: ClaimFacts, coverage: Mapping[str, Any]
) -> list[str]:
    """Compare the model's reading with the assessment."""
    said = statements(coverage["explanation"])
    invented = [
        said[check.number - 1]
        for check in answers.statements
        if 1 <= check.number <= len(said) and _is_invented(check, said[check.number - 1], claim)
    ]
    problems = [f"Nobody said this, but the explanation does: “{text}”" for text in invented]
    answer, removed = coverage["answer"], _removed(coverage)
    if (says := answers.explanation_says) != answer:
        text = f"The answer is “{answer}”, but the explanation reads as “{says}”."
        problems.append(text.replace("_", " "))
    cited = [c["clause_id"] for c in coverage["citations"]]
    # The clause of a line that is not paid says nothing about the incident.
    reasons = [clause for clause in cited if clause not in removed.values()] or cited
    if not set(_CLAUSE_NUMBER.findall(answers.clause)) & set(reasons):
        quoted = ", ".join(reasons)
        problems.append(f"Clause {quoted} may not fit the incident: {answers.clause_check}")
    if answer == "covered":
        problems += _line_problems(answers.lines, removed)
    return problems


def _line_problems(lines: Sequence[LineCheck], removed: Mapping[str, str]) -> list[str]:
    problems = []
    for line in lines:
        if line.excluded and line.line_id not in removed:
            problems.append(f"Line {line.line_id} is paid, but may be excluded: {line.why}")
        if not line.excluded and line.line_id in removed:
            clause = removed[line.line_id]
            problems.append(
                f"Line {line.line_id} is not paid, but clause {clause} may not fit: {line.why}"
            )
    return problems


def _is_invented(check: StatementCheck, statement: str, claim: ClaimFacts) -> bool:
    """The model says so, or it says "in the claim" and neither its evidence nor the statement
    itself stands there: it can invent the evidence too."""
    if check.verdict == "not_in_claim":
        return True
    known = set(_stems(_claim_text(claim, {})))
    return not any(_stands_in(text, known) for text in (check.evidence, statement))


def _stands_in(text: str, known: Collection[str]) -> bool:
    words = _stems(text)
    return bool(words) and sum(word in known for word in words) >= SAME_WORDS * len(words)


def _stems(text: str) -> list[str]:
    """The start of each longer word, and every number."""
    return [
        word[:_STEM]
        for word in _WORD.findall(text.lower())
        if word.isdigit() or (len(word) >= _LONGER and word not in _REPORTING)
    ]
