"""Run the test claims in evals/claims and compare with the expected results.

Two modes::

    # Search only. Offline with the hashing embedder; CI runs this on every push.
    uv run python -m claims_worker.evals retrieval

    # The whole assessment: policy service, search, a real model, payout.
    # Needs docker compose up and LLM_PROVIDER=azure or ollama.
    uv run python -m claims_worker.evals full

Claims with ``status: todo`` are skipped until their expected result is written.
The exit code is 1 when a gate fails, so CI stops the merge (the plan's release gate).
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg
import yaml

from claims_worker.agents.coverage import ClaimFacts
from claims_worker.llm import embedding_model_id, get_chat_model, get_embeddings
from claims_worker.pipeline import ClaimAssessment, assess_claim, find_clauses
from claims_worker.policy_service import InMemoryPolicyService
from claims_worker.rules.payout import EstimateLine
from claims_worker.settings import get_settings

CLAIMS_DIR = Path(__file__).resolve().parents[4] / "evals" / "claims"
# Share of the expected clauses that search must return, over all ready claims. 1.0 means
# every one; the plan's gate for the first release.
RETRIEVAL_GATE = 1.0


@dataclass(frozen=True)
class EvalClaim:
    id: str
    title: str
    policy_number: str
    facts: ClaimFacts
    expected: dict[str, Any]


def load_claims(directory: Path = CLAIMS_DIR) -> tuple[list[EvalClaim], list[str]]:
    """Return the ready claims and the ids of the skipped (todo) ones."""
    ready: list[EvalClaim] = []
    todo: list[str] = []
    for path in sorted(directory.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if data["status"] != "ready":
            todo.append(data["id"])
            continue
        source = data["input"]
        lines = tuple(
            EstimateLine(
                id=line["id"],
                description=line["description"],
                net=Decimal(line["net"]),
                vat=Decimal(line.get("vat", "0")),
            )
            for line in source["estimate"]
        )
        incident: date = source["incident_date"]
        facts = ClaimFacts(
            description=source["description"].strip(),
            incident_date=incident,
            wording_version=data["expected"]["wording_version"],
            lines=lines,
            documents=tuple(source.get("documents", [])),
        )
        ready.append(
            EvalClaim(data["id"], data["title"], source["policy_number"], facts, data["expected"])
        )
    return ready, todo


def run_retrieval(claims: list[EvalClaim]) -> bool:
    settings = get_settings()
    embeddings = get_embeddings(settings)
    model_id = embedding_model_id(settings)
    found_total = expected_total = 0
    print(f"Embedding model: {model_id}\n")
    print(f"{'claim':6} {'found':>6}  missing   top results")
    with psycopg.connect(settings.psycopg_url) as conn:
        for claim in claims:
            hits = find_clauses(conn, embeddings, model_id, claim.facts)
            numbers = [h.clause_no for h in hits]
            expected = set(claim.expected["must_cite"])
            missing = sorted(expected - set(numbers))
            found_total += len(expected) - len(missing)
            expected_total += len(expected)
            score = f"{len(expected) - len(missing)}/{len(expected)}"
            print(f"{claim.id:6} {score:>6}  {','.join(missing) or '-':9} {' '.join(numbers)}")
    recall = found_total / expected_total if expected_total else 1.0
    print(f"\nRecall: {recall:.0%} of expected clauses found (gate {RETRIEVAL_GATE:.0%})")
    return recall >= RETRIEVAL_GATE


async def run_full(claims: list[EvalClaim]) -> bool:
    settings = get_settings()
    model = get_chat_model(settings)
    embeddings = get_embeddings(settings)
    model_id = embedding_model_id(settings)
    policies = InMemoryPolicyService()
    passed = 0
    with psycopg.connect(settings.psycopg_url) as conn:
        for claim in claims:
            assessment = await assess_claim(
                conn,
                model,
                embeddings,
                model_id,
                claim.policy_number,
                policies.holder(claim.policy_number),  # as if they had reported it themselves
                claim.facts,
                settings.policy_service_url,
            )
            problems = compare(claim.expected, assessment)
            passed += not problems
            print(f"{claim.id} {'PASS' if not problems else 'FAIL'}  {claim.title}")
            for problem in problems:
                print(f"       {problem}")
    print(f"\n{passed}/{len(claims)} claims match the expected result")
    return passed == len(claims)


def compare(expected: dict[str, Any], assessment: ClaimAssessment) -> list[str]:
    """Every difference between the expected result and the real one; empty means a pass."""
    problems: list[str] = []
    wording = assessment.wording_version
    if wording != expected["wording_version"]:
        problems.append(f"wording {wording}, expected {expected['wording_version']}")
    coverage = assessment.coverage
    if coverage is None:
        return [*problems, f"policy status {assessment.policy_status}"]
    result = coverage.result
    if not coverage.passed_checks:
        problems.append(f"checks failed: {'; '.join(coverage.problems)}")
    if result.answer != expected["answer"]:
        problems.append(f"answer {result.answer}, expected {expected['answer']}")
    cited = {c.clause_id for c in result.citations}
    if missing := set(expected["must_cite"]) - cited:
        problems.append(f"did not cite {sorted(missing)}")
    removed = sorted(i.line_id for i in result.removed_items)
    if removed != sorted(expected["removed_lines"]):
        problems.append(f"removed {removed}, expected {sorted(expected['removed_lines'])}")
    amount = assessment.payout.amount if assessment.payout else None
    want = Decimal(expected["payout"]) if expected["payout"] is not None else None
    if amount != want:
        problems.append(f"payout {amount}, expected {want}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("mode", choices=["retrieval", "full"])
    parser.add_argument("--claims", type=Path, default=CLAIMS_DIR)
    args = parser.parse_args(argv)

    claims, todo = load_claims(args.claims)
    print(f"{len(claims)} ready claims, {len(todo)} skipped (todo: {', '.join(todo) or '-'})\n")
    ok = run_retrieval(claims) if args.mode == "retrieval" else asyncio.run(run_full(claims))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
