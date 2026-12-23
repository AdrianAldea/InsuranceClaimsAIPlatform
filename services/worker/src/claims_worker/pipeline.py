"""Assess one claim from start to finish: policy, search, coverage agent, payout.

This is the straight-line version of the workflow, used by ``evals.py`` to measure a model.
The platform itself runs ``workflow/graph.py``: the same steps, with routing to people,
retries and saved state. The steps in order:

1. ``get_policy`` / ``get_limits`` over MCP: which wording applies on the incident date,
   and the limits and excesses. Code, not the model, decides this.
2. The intake agent reads the facts. If a document is missing, the customer is asked and the
   assessment ends here.
3. Hybrid search in that wording version only.
4. The coverage agent proposes an answer with citations; code checks the quotes.
5. ``calculate_payout`` turns the kept lines into an amount, with the limit and excess of
   the cover type. Only when the answer is "covered" and the checks passed; otherwise a
   handler decides.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import psycopg
from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel

from claims_worker import policy_client
from claims_worker.agents.coverage import (
    ClaimFacts,
    CoverageAssessment,
    CoverageResult,
    assess_coverage,
)
from claims_worker.agents.intake import IntakeFacts, extract_facts, missing_items
from claims_worker.retrieval.search import MAX_RESULTS, SearchHit, hybrid_search
from claims_worker.rules.cover_types import payout_terms
from claims_worker.rules.payout import PayoutResult, calculate_payout
from claims_worker.rules.territory import named_country


@dataclass(frozen=True)
class ClaimAssessment:
    wording_version: str | None
    policy_status: str
    coverage: CoverageAssessment | None  # None: no model was asked
    payout: PayoutResult | None  # None: no amount until a handler decides
    facts: IntakeFacts | None = None
    missing: tuple[str, ...] = ()  # documents the customer is asked for


def search_query(claim: ClaimFacts) -> str:
    """The text searched for: the customer's words plus the estimate line descriptions."""
    return "\n".join([claim.description, *(line.description for line in claim.lines)])


def find_clauses(
    conn: psycopg.Connection,
    embeddings: Embeddings,
    embedding_model: str,
    claim: ClaimFacts,
    max_results: int = MAX_RESULTS,
    query: str | None = None,
) -> list[SearchHit]:
    """``query`` replaces the text searched for (a rewritten query, see workflow/cascade.py)."""
    return hybrid_search(
        conn,
        embeddings,
        embedding_model,
        claim.wording_version,
        query or search_query(claim),
        max_results,
        required=claim.required_clauses,
    )


async def assess_claim(
    conn: psycopg.Connection,
    model: BaseChatModel,
    embeddings: Embeddings,
    embedding_model: str,
    policy_number: str,
    customer_id: str,
    claim: ClaimFacts,
    policy_service_url: str | None = None,
) -> ClaimAssessment:
    """``claim.wording_version`` is ignored and replaced by what the policy service says."""
    policy = await policy_client.get_policy(
        policy_number, claim.incident_date, customer_id, policy_service_url
    )
    if policy["status"] != "active":
        # No cover on that date: nothing for the model to decide.
        return ClaimAssessment(policy.get("wordingVersion"), policy["status"], None, None)

    facts, _ = extract_facts(model, claim.description)
    missing = missing_items(facts, policy["wordingVersion"], claim.documents, len(claim.lines))
    if missing:
        return ClaimAssessment(
            policy["wordingVersion"], "active", None, None, facts, tuple(missing)
        )

    claim = replace(
        claim,
        wording_version=policy["wordingVersion"],
        country=named_country(facts.country, facts.place, claim.description),
        incident_type=facts.incident_type,
    )
    clauses = find_clauses(conn, embeddings, embedding_model, claim)
    coverage = assess_coverage(model, claim, clauses)
    payout = await _payout(
        policy_number,
        customer_id,
        claim,
        coverage.result,
        coverage.passed_checks,
        policy_service_url,
    )
    return ClaimAssessment(claim.wording_version, "active", coverage, payout, facts)


async def _payout(
    policy_number: str,
    customer_id: str,
    claim: ClaimFacts,
    result: CoverageResult,
    passed_checks: bool,
    url: str | None,
) -> PayoutResult | None:
    if not passed_checks or result.answer == "unclear":
        return None
    limits = await policy_client.get_limits(policy_number, claim.incident_date, customer_id, url)
    terms = payout_terms(result.cover_type, claim.wording_version, limits)
    return calculate_payout(
        claim.lines,
        [item.line_id for item in result.removed_items],
        limit=terms.limit,
        excess=terms.excess,
        covered=result.answer == "covered",
    )
