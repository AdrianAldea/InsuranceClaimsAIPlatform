"""The review agent: a second model reads the coverage assessment before a person does.

Code checks come first (quotes found in the clause text, amounts add up; see
``workflow.nodes.review``). The model then looks for what code cannot see: an
explanation that contradicts the clause it quotes, a line removed without a reason, an
answer that does not match its own text. Only its "coverage" problems send the claim
back to the coverage agent (once); "other" problems are shown to the handler.

In .NET terms this is a validator that is itself an LLM call: it may add warnings, it
never changes the data.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any, Literal

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from claims_worker.agents.coverage import PROMPT_FILE, prompt_version

REVIEW_PROMPT = PROMPT_FILE.parent / "review.md"


class ReviewProblem(BaseModel):
    source: Literal["coverage", "other"]
    text: str = Field(max_length=300)


class ReviewResult(BaseModel):
    problems: list[ReviewProblem] = Field(default_factory=list, max_length=5)


def review_assessment(
    model: BaseChatModel,
    description: str,
    estimate: Sequence[Mapping[str, object]],
    coverage: dict[str, Any],
) -> tuple[ReviewResult, str]:
    """Return the reviewer's problems and the version of the prompt that produced them."""
    system = REVIEW_PROMPT.read_text(encoding="utf-8")
    assessment = {
        key: coverage.get(key)
        for key in ("answer", "explanation", "citations", "removed_items", "missing_information")
    }
    lines = [{k: line[k] for k in ("id", "description", "net", "vat")} for line in estimate]
    message = (
        f"Customer's description:\n<<<\n{description}\n>>>\n\n"
        f"Estimate lines:\n<<<\n{json.dumps(lines, indent=1)}\n>>>\n\n"
        f"Assessment:\n<<<\n{json.dumps(assessment, indent=1)}\n>>>"
    )
    raw = model.with_structured_output(ReviewResult).invoke(
        [SystemMessage(system), HumanMessage(message)]
    )
    result = raw if isinstance(raw, ReviewResult) else ReviewResult.model_validate(raw)
    return result, prompt_version(system)
