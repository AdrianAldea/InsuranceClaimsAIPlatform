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
from dataclasses import dataclass

import psycopg
from langchain_core.embeddings import Embeddings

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
    found_by: str  # "meaning #1, words #3" or "linked from 4.2": shown to handlers


def hybrid_search(
    conn: psycopg.Connection,
    embeddings: Embeddings,
    embedding_model: str,
    wording_version: str,
    query: str,
    max_results: int = MAX_RESULTS,
) -> list[SearchHit]:
    vector = embeddings.embed_query(query)
    by_meaning = [
        row[0]
        for row in conn.execute(
            """
            SELECT clause_no FROM policy_clause
            WHERE wording_version = %s AND embedding_model = %s
            ORDER BY embedding <=> %s::vector  -- cosine distance
            LIMIT %s
            """,
            (wording_version, embedding_model, vector, CANDIDATES),
        )
    ]
    words = _any_word_query(query)
    by_words: list[str] = []
    if words:  # a query of only stop words or symbols has nothing to match
        by_words = [
            row[0]
            for row in conn.execute(
                """
                SELECT clause_no FROM policy_clause, to_tsquery('english', %s) AS q
                WHERE wording_version = %s AND words @@ q
                ORDER BY ts_rank_cd(words, q) DESC, clause_no
                LIMIT %s
                """,
                (words, wording_version, CANDIDATES),
            )
        ]

    scores: dict[str, float] = {}
    reasons: dict[str, list[str]] = {}
    for name, ranked in (("meaning", by_meaning), ("words", by_words)):
        for rank, clause_no in enumerate(ranked, start=1):
            scores[clause_no] = scores.get(clause_no, 0.0) + 1 / (RRF_K + rank)
            reasons.setdefault(clause_no, []).append(f"{name} #{rank}")
    fused = sorted(scores, key=lambda c: (-scores[c], c))

    clauses = {
        row[0]: row[1:]
        for row in conn.execute(
            """
            SELECT clause_no, title, kind, body, refers_to FROM policy_clause
            WHERE wording_version = %s
            """,
            (wording_version,),
        )
    }

    # Keep the best few, then add the clauses they point to ("see 8.3"): a cover clause
    # is often only correct together with the condition or exclusion it names.
    chosen = fused[: min(TOP, max_results)]
    found_by = {c: ", ".join(reasons[c]) for c in chosen}
    for clause_no in list(chosen):
        for linked in clauses[clause_no][3]:
            if linked not in found_by and len(chosen) < max_results:
                chosen.append(linked)
                found_by[linked] = f"linked from {clause_no}"
    for clause_no in fused[TOP:]:
        if len(chosen) >= max_results:
            break
        if clause_no not in found_by:
            chosen.append(clause_no)
            found_by[clause_no] = ", ".join(reasons[clause_no])
    for clause_no in sorted(clauses):
        if clauses[clause_no][1] == "cover" and clause_no not in found_by:
            chosen.append(clause_no)
            found_by[clause_no] = "always included (cover clause)"

    return [
        SearchHit(
            clause_no=c,
            title=clauses[c][0],
            kind=clauses[c][1],
            body=clauses[c][2],
            score=round(scores.get(c, 0.0), 5),
            found_by=found_by[c],
        )
        for c in chosen
    ]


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
    import sys

    from claims_worker.llm import embedding_model_id, get_embeddings
    from claims_worker.settings import get_settings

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
