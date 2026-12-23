"""The coverage question, cheapest way first.

Most claims are simple, and the small model answers them in seconds. Only when its answer
cannot be used does the claim get more work::

    search -> small model -> usable answer?  yes: done
                               | no
                               v
              rewrite the query once, search again, small model    (QUERY_REWRITE=true)
                               | still no
                               v
              the stronger model reads the same clauses            (STRONG_CHAT_MODEL=...)
                               | still no
                               v
              "unclear": a person decides

This is a *model cascade*: like a help desk, the second line sees only what the first line
could not solve. A recheck after the review goes to the stronger model at once, because the
small one has already been wrong about that claim.

Both extra steps are off by default. Each is kept only if the test claims get better with it
(``evals_gate.py``, docs/decisions/0007-search-and-cascade.md).
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import replace

import psycopg

from claims_worker.agents.coverage import ClaimFacts, CoverageAssessment, assess_coverage
from claims_worker.agents.query import rewrite_query
from claims_worker.pipeline import find_clauses
from claims_worker.retrieval.search import SearchHit
from claims_worker.workflow.context import WorkflowContext

log = logging.getLogger(__name__)


def answer_coverage(
    ctx: WorkflowContext, claim: ClaimFacts, feedback: Sequence[str] = ()
) -> CoverageAssessment:
    """The first usable answer, or the last one. ``feedback``: problems the review found."""
    clauses = _search(ctx, claim)
    if feedback and ctx.strong_model is not None:
        stronger = _ask_stronger(ctx, claim, clauses, feedback)
        if stronger is not None:
            return stronger

    answer = assess_coverage(ctx.model, claim, clauses, feedback)
    if usable(answer):
        return answer
    if ctx.query_rewrite:
        answer = _search_again(ctx, claim, answer, feedback)
        if usable(answer):
            return answer
    if ctx.strong_model is not None and not feedback:
        stronger = _ask_stronger(ctx, claim, list(answer.clauses), feedback)
        if stronger is not None:
            return replace(stronger, attempts=answer.attempts + stronger.attempts)
    return answer


def usable(answer: CoverageAssessment) -> bool:
    return answer.passed_checks and answer.result.answer != "unclear"


def _search(ctx: WorkflowContext, claim: ClaimFacts, query: str | None = None) -> list[SearchHit]:
    with psycopg.connect(ctx.database_url) as conn:
        return find_clauses(
            conn, ctx.embeddings, ctx.embedding_model, claim, ctx.max_clauses, query
        )


def _search_again(
    ctx: WorkflowContext, claim: ClaimFacts, first: CoverageAssessment, feedback: Sequence[str]
) -> CoverageAssessment:
    """Ask again with the clauses of a rewritten query added, if it finds any new ones."""
    try:
        query = rewrite_query(ctx.model, claim, first)
    except Exception as error:  # an extra: without it the first answer still counts
        log.warning("query rewrite failed", exc_info=error)
        return first
    known = {clause.clause_no for clause in first.clauses}
    new = [hit for hit in _search(ctx, claim, query) if hit.clause_no not in known]
    if not new:
        return first
    new = [replace(hit, found_by=f"second search: {hit.found_by}") for hit in new]
    second = assess_coverage(ctx.model, claim, [*first.clauses, *new], feedback)
    return replace(second, attempts=first.attempts + second.attempts)


def _ask_stronger(
    ctx: WorkflowContext, claim: ClaimFacts, clauses: list[SearchHit], feedback: Sequence[str]
) -> CoverageAssessment | None:
    """None when the stronger model gives no answer, for example because it is not installed:
    then the small model's answer counts, as it would without a cascade."""
    assert ctx.strong_model is not None
    try:
        return assess_coverage(ctx.strong_model, claim, clauses, feedback)
    except Exception as error:
        log.warning("the stronger model gave no answer", exc_info=error)
        return None
