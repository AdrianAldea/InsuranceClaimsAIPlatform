"""One rewritten search, for a claim that the first search left open.

The first search uses the customer's own words ("the engine just died"), which can miss a
clause that says it differently ("wear"). When the coverage agent answers
"unclear", a small model call puts the question in the words a policy uses, and the search
runs once more. This is called corrective RAG. Once, never in a loop: ``workflow/cascade.py``
calls it at most one time per answer.
"""

from __future__ import annotations

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from claims_worker.agents.coverage import ClaimFacts, CoverageAssessment
from claims_worker.agents.prompts import as_data, ask, load_prompt, one_line


class SearchQuery(BaseModel):
    query: str = Field(description="5 to 30 English words, as a policy would say it")


def rewrite_query(model: BaseChatModel, claim: ClaimFacts, answer: CoverageAssessment) -> str:
    """A new query from the claim and from what the coverage agent could not settle."""
    given = "\n".join(f"- {c.clause_no} {c.title}" for c in answer.clauses)
    lines = "\n".join(f"- {one_line(line.description)}" for line in claim.lines)
    open_points = "\n".join(
        f"- {text}" for text in (*answer.result.missing_information, answer.result.explanation)
    )
    message = (
        f"Clauses already given:\n{given}\n\n"
        f"Customer's description:\n{as_data(claim.description)}\n\n"
        f"Repair estimate lines:\n{as_data(lines)}\n\n"
        f"What the assistant could not settle:\n{as_data(open_points)}"
    )
    prompt = load_prompt("query")
    messages = [SystemMessage(prompt.text), HumanMessage(message)]
    return ask(model, SearchQuery, messages, prompt).query
