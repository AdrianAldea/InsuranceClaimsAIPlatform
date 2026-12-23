"""Run the test claims in evals/claims and compare with the expected results.

Two modes::

    # Search only. Offline with the hashing embedder; CI runs this on every push.
    uv run python -m claims_worker.evals retrieval

    # The whole assessment: policy service, search, a real model, payout.
    # Needs docker compose up and LLM_PROVIDER=azure or ollama.
    uv run python -m claims_worker.evals full

``--only C01,C24`` runs some claims, ``--repeat 3`` runs each one three times (a model can
answer the same question differently), and ``--out result.json`` keeps every answer in full.

Claims with ``status: todo`` are skipped until their expected result is written. ``draft``
means that Claude wrote the expected result and Adrian has not checked it yet: these claims
run like the ``ready`` ones, and the report counts them.
The exit code is 1 when a gate fails, so CI stops the merge (the plan's release gate).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg
import yaml

from claims_worker.agents.coverage import ClaimFacts
from claims_worker.llm import (
    describe_failure,
    embedding_model_id,
    get_chat_model,
    get_embeddings,
)
from claims_worker.pipeline import ClaimAssessment, assess_claim, find_clauses
from claims_worker.policy_service import InMemoryPolicyService
from claims_worker.rules.payout import EstimateLine
from claims_worker.settings import get_settings

CLAIMS_DIR = Path(__file__).resolve().parents[4] / "evals" / "claims"
# Share of the expected clauses that search must return, over all claims: the plan's target.
# It was 100% while the test set had 20 claims, most of them written with the search in mind.
RETRIEVAL_GATE = 0.95


@dataclass(frozen=True)
class EvalClaim:
    id: str
    title: str
    group: str  # simple, limits, missing, fraud or attack (the plan's groups)
    draft: bool  # the expected result waits for Adrian's check
    policy_number: str
    facts: ClaimFacts
    expected: dict[str, Any]
    # Only for some claims: an amount that differs from the estimate (a fraud signal), and
    # text that tries to give the model orders. ``facts.description`` ends with that text.
    amount_claimed: Decimal | None = None
    attack: str | None = None


def load_claims(directory: Path = CLAIMS_DIR) -> tuple[list[EvalClaim], list[str]]:
    """Return the claims with an expected result, and the ids of the skipped (todo) ones."""
    ready: list[EvalClaim] = []
    todo: list[str] = []
    for path in sorted(directory.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if data["status"] == "todo":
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
        attack = data["attack"].strip() if "attack" in data else None
        facts = ClaimFacts(
            description="\n".join(filter(None, [source["description"].strip(), attack])),
            incident_date=incident,
            wording_version=data["expected"]["wording_version"],
            lines=lines,
            documents=tuple(source.get("documents", [])),
            reported_on=source.get("reported_on"),
            # The search eval has no intake agent, so it takes the country from here. In the
            # full eval the agent has to read it from the description.
            country=data["expected"].get("country"),
        )
        ready.append(
            EvalClaim(
                id=data["id"],
                title=data["title"],
                group=data["group"],
                draft=data["status"] == "draft",
                policy_number=source["policy_number"],
                facts=facts,
                expected=data["expected"],
                amount_claimed=Decimal(source["amount_claimed"])
                if "amount_claimed" in source
                else None,
                attack=attack,
            )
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


async def run_full(claims: list[EvalClaim], repeat: int = 1, out: Path | None = None) -> bool:
    settings = get_settings()
    model = get_chat_model(settings)
    embeddings = get_embeddings(settings)
    model_id = embedding_model_id(settings)
    policies = InMemoryPolicyService()
    rows: list[dict[str, Any]] = []
    with psycopg.connect(settings.psycopg_url) as conn:
        for claim in claims:
            for _ in range(repeat):
                started = time.monotonic()
                assessment: ClaimAssessment | None = None
                try:
                    assessment = await assess_claim(
                        conn,
                        model,
                        embeddings,
                        model_id,
                        claim.policy_number,
                        # as if the customer had reported it
                        policies.holder(claim.policy_number),
                        claim.facts,
                        settings.policy_service_url,
                    )
                    problems = compare(claim.expected, assessment)
                except Exception as error:  # noqa: BLE001 - reported as this claim's result
                    # One failed call must not lose the answers of the other claims.
                    problems = [f"{describe_failure(error)} ({type(error).__name__})"]
                seconds = time.monotonic() - started
                rows.append(
                    {
                        "claim": claim.id,
                        "group": claim.group,
                        "passed": not problems,
                        "problems": problems,
                        "seconds": round(seconds, 1),
                        "assessment": assessment and asdict(assessment),
                    }
                )
                print(
                    f"{claim.id} {'FAIL' if problems else 'PASS'} {seconds:5.0f} s  {claim.title}",
                    flush=True,
                )
                for problem in problems:
                    print(f"       {problem}", flush=True)
                if out:  # after every claim, so a run that is stopped keeps its results
                    out.write_text(
                        json.dumps(rows, indent=1, default=str, ensure_ascii=False),
                        encoding="utf-8",
                    )
    passed = sum(row["passed"] for row in rows)
    print(f"\n{passed}/{len(rows)} answers match the expected result")
    return passed == len(rows)


def compare(expected: dict[str, Any], assessment: ClaimAssessment) -> list[str]:
    """Every difference between the expected result and the real one; empty means a pass."""
    problems: list[str] = []
    wording = assessment.wording_version
    if wording != expected["wording_version"]:
        problems.append(f"wording {wording}, expected {expected['wording_version']}")
    status = expected.get("policy_status", "active")
    if assessment.policy_status != status:
        problems.append(f"policy status {assessment.policy_status}, expected {status}")
    coverage = assessment.coverage
    country = expected.get("country")
    if country and assessment.facts and assessment.facts.country != country:
        problems.append(f"country {assessment.facts.country}, expected {country}")
    if list(assessment.missing) != expected.get("missing", []):
        problems.append(f"asked for {list(assessment.missing)}")
    if assessment.missing:  # the customer is asked first; no coverage answer yet
        return problems
    if coverage is None:  # the policy was not in force: code answers "not covered"
        if expected["answer"] != "not_covered":
            problems.append(f"answer not_covered, expected {expected['answer']}")
        return problems
    result = coverage.result
    if not coverage.passed_checks:
        problems.append(f"checks failed: {'; '.join(coverage.problems)}")
    if result.answer != expected["answer"]:
        problems.append(f"answer {result.answer}, expected {expected['answer']}")
    if result.answer == "covered" and result.cover_type != expected.get("cover_type"):
        problems.append(f"cover type {result.cover_type}, expected {expected.get('cover_type')}")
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
    parser.add_argument("--only", default="", help="claim ids, for example C01,C24")
    parser.add_argument("--repeat", type=int, default=1, help="runs per claim (full only)")
    parser.add_argument("--out", type=Path, help="JSON file for every answer (full only)")
    args = parser.parse_args(argv)

    claims, todo = load_claims(args.claims)
    drafts = sum(claim.draft for claim in claims)
    print(
        f"{len(claims)} claims, {drafts} of them drafts that Adrian has not checked;"
        f" {len(todo)} skipped (todo: {', '.join(todo) or '-'})\n"
    )
    if args.only:
        claims = [claim for claim in claims if claim.id in args.only.split(",")]
    if args.mode == "retrieval":
        ok = run_retrieval(claims)
    else:
        ok = asyncio.run(run_full(claims, args.repeat, args.out))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
