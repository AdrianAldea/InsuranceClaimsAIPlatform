"""Which way of searching the policy finds the clauses a claim needs?

    uv run --group ml python -m ml.retrieval.compare [--rerank]

Runs every test claim (60 main, 15 hidden) through several search methods and compares their
rankings. The database must hold the policy wordings (``claims_worker.retrieval.loader``).
No language model is needed.

``--rerank`` adds a cross-encoder that reads the question together with each clause. Its first
use downloads 2.3 GB, and it needs a few seconds for each claim on a normal CPU.

The four cover clauses are left out of the ranking numbers. The worker always sends them to
the agent, whatever the search says, so finding them proves nothing.

* **Recall@8**: how many of the needed clauses are among the first 8.
* **MRR** (mean reciprocal rank): 1 when the first needed clause is on place 1, 0.5 on place
  2, 0.33 on place 3. The average over the claims.
* **nDCG@8**: like recall, but a clause counts more the higher it stands. 1 is perfect.
* **To the agent**: how many of all needed clauses, cover clauses included, the coverage
  agent really receives after the worker has added linked and required clauses.
"""

from __future__ import annotations

import argparse
import math
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache

import psycopg
from langchain_core.embeddings import Embeddings

from claims_worker.evals import CLAIMS_DIR, EvalClaim, load_claims
from claims_worker.evals_gate import HIDDEN_DIR, POLICIES
from claims_worker.llm import HashingEmbeddings
from claims_worker.pipeline import search_query
from claims_worker.retrieval import search
from claims_worker.retrieval.wordings import parse_wording
from claims_worker.settings import get_settings
from ml.retrieval.models import MiniLmEmbeddings, Reranker

Ranking = Callable[[EvalClaim], list[str]]
TOP = 8


@dataclass(frozen=True)
class Scores:
    recall: float
    mrr: float
    ndcg: float


def score(ranked: list[str], needed: set[str]) -> Scores:
    """The three numbers for one claim. ``needed`` is not empty."""
    places = [ranked.index(clause) + 1 for clause in needed if clause in ranked]
    gain = sum(1 / math.log2(place + 1) for place in places if place <= TOP)
    best = sum(1 / math.log2(place + 1) for place in range(1, min(len(needed), TOP) + 1))
    return Scores(
        recall=sum(place <= TOP for place in places) / len(needed),
        mrr=1 / min(places) if places else 0.0,
        ndcg=gain / best,
    )


class Methods:
    """Every search method, as a function from a claim to clause numbers, best first."""

    def __init__(self, conn: psycopg.Connection, claims: list[EvalClaim], rerank: bool) -> None:
        self.conn = conn
        self.claims = {claim.id: claim for claim in claims}
        wordings = [parse_wording(path) for path in sorted(POLICIES.glob("c*.md"))]
        self.texts = {
            w.version: {c.clause_no: c.embedding_text for c in w.clauses} for w in wordings
        }
        self.kinds = {w.version: {c.clause_no: c.kind for c in w.clauses} for w in wordings}
        hashing = self.meaning(HashingEmbeddings())
        minilm = self.meaning(MiniLmEmbeddings())
        self.all: dict[str, Ranking] = {
            "words": self.words,
            "meaning: hashing": hashing,
            "meaning: MiniLM": minilm,
            "hybrid: words + hashing (today)": self.hybrid(hashing),
            "hybrid: words + MiniLM": self.hybrid(minilm),
        }
        if rerank:
            self.all["hybrid, then reranked"] = self.reranked(self.hybrid(hashing), Reranker())

    def words(self, claim: EvalClaim) -> list[str]:
        return search._by_words(self.conn, claim.facts.wording_version, search_query(claim.facts))

    def meaning(self, embeddings: Embeddings) -> Ranking:
        vectors = {
            version: dict(zip(texts, embeddings.embed_documents(list(texts.values())), strict=True))
            for version, texts in self.texts.items()
        }

        def rank(claim: EvalClaim) -> list[str]:
            query = embeddings.embed_query(search_query(claim.facts))
            clauses = vectors[claim.facts.wording_version]
            near = {
                no: sum(a * b for a, b in zip(query, v, strict=True)) for no, v in clauses.items()
            }
            return sorted(near, key=lambda no: (-near[no], no))[: search.CANDIDATES]

        return rank

    def hybrid(self, meaning: Ranking) -> Ranking:
        def rank(claim: EvalClaim) -> list[str]:
            fused = search._fuse([meaning(claim), self.words(claim)])
            return sorted(fused, key=lambda no: (-fused[no], no))

        return rank

    def reranked(self, first: Ranking, model: Reranker) -> Ranking:
        """The first search gives 20 candidates. Our wordings have 19 clauses, so the reranker
        sees them all, and it does not matter which embedding model found them."""

        @cache  # asked twice for each claim, and slow
        def by_claim(claim_id: str) -> list[str]:
            claim = self.claims[claim_id]
            found = first(claim)[: search.CANDIDATES]
            texts = self.texts[claim.facts.wording_version]
            scores = model.scores(search_query(claim.facts), [texts[no] for no in found])
            return [
                no for _, no in sorted(zip(scores, found, strict=True), key=lambda p: (-p[0], p[1]))
            ]

        return lambda claim: by_claim(claim.id)


def needed(claim: EvalClaim, kinds: dict[str, str]) -> set[str]:
    return {no for no in claim.expected["must_cite"] if kinds[no] != "cover"}


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare search methods on the test claims")
    parser.add_argument("--rerank", action="store_true", help="also try a cross-encoder")
    args = parser.parse_args()
    claims = [c for folder in (CLAIMS_DIR, HIDDEN_DIR) for c in load_claims(folder)[0]]
    with psycopg.connect(get_settings().psycopg_url) as conn:
        methods = Methods(conn, claims, args.rerank)
        wanted = {c.id: needed(c, methods.kinds[c.facts.wording_version]) for c in claims}
        asked = [c for c in claims if wanted[c.id]]
        print(f"{len(asked)} of {len(claims)} claims need a clause that is not a cover clause.\n")
        print(
            f"{'method':34}{'Recall@8':>9}{'MRR':>7}{'nDCG@8':>8}{'to the agent':>14}{'clauses':>9}"
        )
        for name, rank in methods.all.items():
            rows = [score(rank(claim), wanted[claim.id]) for claim in asked]
            found, sent = to_the_agent(conn, claims, rank)
            print(
                f"{name:34}{_mean([r.recall for r in rows]):9.1%}"
                f"{_mean([r.mrr for r in rows]):7.2f}{_mean([r.ndcg for r in rows]):8.2f}"
                f"{found:14.1%}{sent:9.1f}"
            )


def to_the_agent(
    conn: psycopg.Connection, claims: list[EvalClaim], rank: Ranking
) -> tuple[float, float]:
    """The share of needed clauses the agent receives, and how many clauses it must read."""
    found, sent = [], []
    for claim in claims:
        clauses = search._load_clauses(conn, claim.facts.wording_version)
        chosen = search._choose(
            rank(claim), clauses, search.MAX_RESULTS, claim.facts.required_clauses
        )
        found += [no in chosen for no in claim.expected["must_cite"]]
        sent.append(len(chosen))
    return _mean(found), _mean(sent)


def _mean(values: list[float] | list[bool] | list[int]) -> float:
    return sum(values) / len(values)


if __name__ == "__main__":
    main()
