"""Hybrid search over policy clauses: meaning + exact words, merged with RRF.

Why two searches:

* Vector search (pgvector) finds clauses with the same *meaning*: "someone hit my parked
  car and drove off" finds "Collision while parked" with no word in common.
* Full-text search (PostgreSQL tsvector) finds exact *words*: "VAT", "windscreen", a
  clause number. Embeddings are weak at rare words and codes.

Reciprocal Rank Fusion (RRF) merges the two ranked lists without comparing their scores,
which are on different scales: each clause gets ``sum(1 / (60 + rank))`` over the lists
it appears in. 60 is the constant from the original RRF paper; it stops the first place
of one list from outweighing everything else.

Every cover clause (Part 4: what the policy pays for) is always added to the results,
above the limit: a wording has only four, and without the right one the coverage agent can
only answer "unclear". The review found that the offline hashing embedder ranked 4.1
"Accidental damage" low for ordinary collisions; ranking cannot be trusted with the one
clause that grants cover.

Every query is filtered to one wording version, the one the policy service names for the
incident date, so a 2026 claim can never be answered from the 2025 wording.
"""

from __future__ import annotations

import re
import sys
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import psycopg
from langchain_core.embeddings import Embeddings
from psycopg.rows import class_row

from claims_worker.llm import embedding_model_id, get_embeddings
from claims_worker.settings import get_settings

RRF_K = 60
CANDIDATES = 20  # taken from each list before fusing
TOP = 6  # best fused results kept before adding linked clauses
MAX_RESULTS = 8

_WORD = re.compile(r"[a-z0-9]+")


@dataclass(frozen=True)
class SearchHit:
    clause_no: str
    title: str
    kind: str
    body: str
    score: float
    found_by: str  # "meaning #1, words #3" or "linked from 4.2": saved with the answer


@dataclass(frozen=True)
class _Clause:
    clause_no: str
    title: str
    kind: str
    body: str
    refers_to: list[str]


def hybrid_search(
    conn: psycopg.Connection,
    embeddings: Embeddings,
    embedding_model: str,
    wording_version: str,
    query: str,
    max_results: int = MAX_RESULTS,
    required: Sequence[str] = (),
) -> list[SearchHit]:
    """The clauses of one wording that fit ``query``, best first, then the clauses that are
    always needed: ``required`` ones (code knows that the claim depends on them) and the cover
    clauses."""
    vector = embeddings.embed_query(query)
    ranked = {
        "meaning": _by_meaning(conn, wording_version, embedding_model, vector),
        "words": _by_words(conn, wording_version, query),
    }
    scores = _fuse(ranked.values())
    best_first = sorted(scores, key=lambda c: (-scores[c], c))
    clauses = _load_clauses(conn, wording_version)
    return [
        SearchHit(
            clause_no=clause_no,
            title=clauses[clause_no].title,
            kind=clauses[clause_no].kind,
            body=clauses[clause_no].body,
            score=round(scores.get(clause_no, 0.0), 5),
            found_by=found_by or _ranks(ranked, clause_no),
        )
        for clause_no, found_by in _choose(best_first, clauses, max_results, required).items()
    ]


def _by_meaning(
    conn: psycopg.Connection, wording_version: str, embedding_model: str, vector: list[float]
) -> list[str]:
    rows = conn.execute(
        """
        SELECT clause_no FROM policy_clause
        WHERE wording_version = %s AND embedding_model = %s
        ORDER BY embedding <=> %s::vector  -- cosine distance
        LIMIT %s
        """,
        (wording_version, embedding_model, vector, CANDIDATES),
    )
    return [row[0] for row in rows]


def _by_words(conn: psycopg.Connection, wording_version: str, query: str) -> list[str]:
    words = _any_word_query(query)
    if not words:  # a query of only symbols has nothing to match
        return []
    rows = conn.execute(
        """
        SELECT clause_no FROM policy_clause, to_tsquery('english', %s) AS q
        WHERE wording_version = %s AND words @@ q
        ORDER BY ts_rank_cd(words, q) DESC, clause_no
        LIMIT %s
        """,
        (words, wording_version, CANDIDATES),
    )
    return [row[0] for row in rows]


def _fuse(ranked_lists: Iterable[list[str]]) -> dict[str, float]:
    """Reciprocal Rank Fusion: the score of every clause that is in at least one list."""
    scores: dict[str, float] = defaultdict(float)
    for ranked in ranked_lists:
        for rank, clause_no in enumerate(ranked, start=1):
            scores[clause_no] += 1 / (RRF_K + rank)
    return dict(scores)


def _load_clauses(conn: psycopg.Connection, wording_version: str) -> dict[str, _Clause]:
    with conn.cursor(row_factory=class_row(_Clause)) as cursor:
        rows = cursor.execute(
            """
            SELECT clause_no, title, kind, body, refers_to FROM policy_clause
            WHERE wording_version = %s
            """,
            (wording_version,),
        )
        return {clause.clause_no: clause for clause in rows}


def _choose(
    best_first: list[str],
    clauses: dict[str, _Clause],
    max_results: int,
    required: Sequence[str] = (),
) -> dict[str, str | None]:
    """The clauses to return, in order, each with why it was added. None: it ranked well.

    Keeps the best few, then adds the clauses they point to ("see 8.3"): a cover clause is
    often only correct together with the condition or exclusion it names. ``setdefault``
    leaves a clause that is already in where it is (like ``TryAdd`` on a C# dictionary).
    """
    chosen: dict[str, str | None] = dict.fromkeys(best_first[: min(TOP, max_results)])
    for clause_no in list(chosen):
        for linked in clauses[clause_no].refers_to:
            if len(chosen) < max_results:
                chosen.setdefault(linked, f"linked from {clause_no}")
    for clause_no in best_first[TOP:]:
        if len(chosen) < max_results:
            chosen.setdefault(clause_no, None)
    for clause_no in required:
        if clause_no in clauses:
            chosen.setdefault(clause_no, "always included (the facts need it)")
    for clause_no in sorted(clauses):
        if clauses[clause_no].kind == "cover":
            chosen.setdefault(clause_no, "always included (cover clause)")
    return chosen


def _ranks(ranked: dict[str, list[str]], clause_no: str) -> str:
    """For example ``meaning #1, words #3``."""
    return ", ".join(
        f"{name} #{found.index(clause_no) + 1}"
        for name, found in ranked.items()
        if clause_no in found
    )


def _any_word_query(text: str) -> str:
    """Turn free text into a tsquery that matches clauses with ANY of its words.

    plainto_tsquery would need ALL words in one clause, which a long claim description
    never matches. Only letters and digits are kept, so user text cannot inject tsquery
    syntax (like ! or &). PostgreSQL removes stop words and stems the rest.
    """
    return " | ".join(dict.fromkeys(_WORD.findall(text.lower())))


def main() -> None:
    """Try a search from the command line::

    uv run python -m claims_worker.retrieval.search COMP-2026 "someone hit my parked car"
    """
    version, query = sys.argv[1], " ".join(sys.argv[2:])
    settings = get_settings()
    with psycopg.connect(settings.psycopg_url) as conn:
        hits = hybrid_search(
            conn, get_embeddings(settings), embedding_model_id(settings), version, query
        )
    for hit in hits:
        print(f"{hit.clause_no:5} {hit.score:.4f}  {hit.title}  ({hit.found_by})")


if __name__ == "__main__":
    main()
