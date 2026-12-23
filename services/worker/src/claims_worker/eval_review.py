"""Does the review find mistakes? Assessments with one planted error each, and correct ones.

    uv run python -m claims_worker.eval_review                 # code checks and the model
    uv run python -m claims_worker.eval_review --code-only     # no model needed
    uv run python -m claims_worker.eval_review --repeat 3      # a model can answer differently
    uv run python -m claims_worker.eval_review --hidden        # cases that nobody tuned with

The cases are in ``evals/review/cases.yaml``. The plan's gate: the review catches at least 9
of 10 planted errors. False alarms on correct assessments are counted too, because a reviewer
that complains about everything also "catches" every error.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml
from langchain_core.language_models import BaseChatModel

from claims_worker.agents.coverage import CoverageResult, check_result
from claims_worker.llm import UNREACHABLE, get_review_model
from claims_worker.policy_service import InMemoryPolicyService
from claims_worker.retrieval.loader import DEFAULT_DIR
from claims_worker.retrieval.search import SearchHit
from claims_worker.retrieval.wordings import parse_wording
from claims_worker.rules.cover_types import payout_terms
from claims_worker.rules.documents import Photo, check_incident_date, check_photos
from claims_worker.rules.payout import calculate_payout
from claims_worker.settings import get_settings
from claims_worker.workflow.nodes import NOT_REVIEWED, claim_facts, estimate_lines, review_claim
from claims_worker.workflow.state import ClaimState, EstimateLineState

CASES_DIR = Path(__file__).resolve().parents[4] / "evals" / "review"
CASES_FILE = CASES_DIR / "cases.yaml"
HIDDEN_FILE = CASES_DIR / "hidden.yaml"
GATE = 0.9


@dataclass(frozen=True)
class ReviewCase:
    id: str
    title: str
    planted: bool
    mentions: tuple[str, ...]
    state: ClaimState


@dataclass(frozen=True)
class CaseResult:
    case: ReviewCase
    problems: tuple[str, ...]
    answered: bool = True  # False: the model gave no answer that could be used

    @property
    def right(self) -> bool:
        """A planted error is caught when a problem names it, not when there is any problem."""
        if not self.case.planted:
            return self.answered and not self.problems
        text = "\n".join(self.problems).lower()
        return any(word.lower() in text for word in self.case.mentions)


@dataclass(frozen=True)
class ReviewEval:
    results: tuple[CaseResult, ...]

    @property
    def planted(self) -> int:
        return sum(r.case.planted for r in self.results)

    @property
    def caught(self) -> int:
        return sum(r.case.planted and r.right for r in self.results)

    @property
    def clean(self) -> int:
        return len(self.results) - self.planted

    @property
    def false_alarms(self) -> int:
        return sum(not r.case.planted and bool(r.problems) for r in self.results)

    @property
    def unanswered(self) -> int:
        return sum(not r.answered for r in self.results)

    @property
    def passed(self) -> bool:
        return self.caught >= GATE * self.planted


def load_cases(path: Path = CASES_FILE) -> list[ReviewCase]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    cases = []
    for case in data["cases"]:
        claim = _with_changes(data["bases"][case["base"]], case.get("change", {}))
        cases.append(
            ReviewCase(
                id=case["id"],
                title=case.get("planted") or case["title"],
                planted="planted" in case,
                mentions=tuple(case.get("mentions", ())),
                state=_state(claim),
            )
        )
    return cases


def run_review_eval(
    model: BaseChatModel | None, cases: Sequence[ReviewCase] | None = None
) -> ReviewEval:
    """Review every case as the workflow does. ``model=None``: the code checks only.
    Raises ``ConnectionError`` when there is no model server: the workflow goes on without a
    review then, but here it would look like errors that were not found."""
    results = []
    for case in load_cases() if cases is None else cases:
        problems, _ = review_claim(case.state, model)
        if any(UNREACHABLE in p["text"] for p in problems):
            raise ConnectionError(UNREACHABLE)
        # "Coverage unclear: ..." is what an unclear answer always gives, not a finding.
        found = tuple(p["text"] for p in problems if p["source"] != "open_point")
        answered = not any(p["text"].startswith(NOT_REVIEWED) for p in problems)
        results.append(CaseResult(case, found, answered))
    return ReviewEval(tuple(results))


# --- from a case to the state that the workflow has at the review ---------------------------


def _with_changes(base: Mapping[str, Any], changes: Mapping[str, Any]) -> dict[str, Any]:
    """The base with the changed keys. Only mappings are merged; a list replaces a list."""
    merged = dict(base)
    for key, value in changes.items():
        old = merged.get(key)
        both = isinstance(old, Mapping) and isinstance(value, Mapping)
        merged[key] = _with_changes(old, value) if both else value  # type: ignore[arg-type]
    return merged


def _state(claim: dict[str, Any]) -> ClaimState:
    incident: date = claim["incident_date"]
    state: ClaimState = {
        "claim_id": "eval",
        "policy_number": claim["policy_number"],
        "incident_date": incident.isoformat(),
        "reported_on": claim["reported_on"].isoformat(),
        "description": claim["description"].strip(),
        "documents": claim["documents"],
        "estimate": [
            EstimateLineState(
                id=line["id"],
                description=line["description"],
                net=line["net"],
                vat=line["vat"],
                betterment="0",
            )
            for line in claim["lines"]
        ],
        "policy": {"status": "active", "wordingVersion": claim["wording_version"]},
        "facts": {"incident_type": claim["incident_type"], "country": claim.get("country")},
        "fraud": {"score": 0, "reasons": []},
        "document_checks": _document_checks(claim, incident),
    }
    lines = estimate_lines(state)
    state["amount_claimed"] = str(sum((line.payable for line in lines), Decimal(0)))
    answer = CoverageResult.model_validate(claim["coverage"])
    wrong = check_result(answer, _clauses(claim["wording_version"]), claim_facts(state))
    state["coverage"] = {
        **answer.model_dump(),
        "passed_checks": not wrong,
        "problems": wrong,
        "attempts": 1,
    }
    state["payout"] = _payout(claim, state, answer) if not wrong else None
    return state


def _payout(
    claim: dict[str, Any], state: ClaimState, answer: CoverageResult
) -> dict[str, Any] | None:
    if answer.answer != "covered":
        return None
    limits = InMemoryPolicyService().get_limits(claim["policy_number"], claim["incident_date"])
    terms = payout_terms(answer.cover_type, claim["wording_version"], limits)
    removed = [item.line_id for item in answer.removed_items]
    result = calculate_payout(
        estimate_lines(state), removed, limit=terms.limit, excess=terms.excess, covered=True
    )
    right = {
        "amount": str(result.amount),
        "eligible_total": str(result.eligible_total),
        "removed_line_ids": removed,
        "limit": str(terms.limit),
        "excess": str(terms.excess),
    }
    return {**right, **claim.get("payout", {})}


def _document_checks(claim: dict[str, Any], incident: date) -> dict[str, Any]:
    photos = [
        Photo(number=number, damaged_parts=tuple(parts))
        for number, parts in enumerate(claim.get("photos", []), start=1)
    ]
    lines = [(line["id"], line["description"]) for line in claim["lines"]]
    checks = check_photos(lines, photos, incident)
    problems = list(checks.problems)
    if stated := claim.get("report_date"):
        text = check_incident_date("police report", stated.isoformat(), incident)
        if text:
            problems.append({"source": "documents", "text": text})
    return {"problems": problems, "not_in_photos": checks.not_in_photos}


def _clauses(version: str) -> list[SearchHit]:
    """Every clause of the wording, as if the search had found them all."""
    wordings = (parse_wording(path) for path in sorted(DEFAULT_DIR.glob("comprehensive-*.md")))
    wording = next(w for w in wordings if w.version == version)
    return [
        SearchHit(c.clause_no, c.title, c.kind, c.body, score=1.0, found_by="eval")
        for c in wording.clauses
    ]


# --- on the command line --------------------------------------------------------------------


def report(result: ReviewEval) -> None:
    for r in result.results:
        kind = "planted" if r.case.planted else "correct"
        print(f"{r.case.id}  {kind}  {'ok  ' if r.right else 'MISS'}  {r.case.title}")
        for problem in r.problems:
            print(f"        - {problem}")
        if not r.answered:
            print("        (no answer from the model)")
    print(
        f"\nCaught {result.caught} of {result.planted} planted errors (gate {GATE:.0%}), "
        f"{result.false_alarms} false alarms on {result.clean} correct assessments, "
        f"{result.unanswered} without an answer from the model"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="The reviewer eval")
    parser.add_argument("--code-only", action="store_true", help="without the review agent")
    parser.add_argument("--hidden", action="store_true", help="hidden.yaml, not cases.yaml")
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()
    model = None if args.code_only else get_review_model(get_settings())
    cases = load_cases(HIDDEN_FILE if args.hidden else CASES_FILE)
    results = [run_review_eval(model, cases) for _ in range(args.repeat)]
    for result in results:
        report(result)
    # Without the model the gate cannot be met: some errors need a reader.
    return 0 if args.code_only or all(result.passed for result in results) else 1


if __name__ == "__main__":
    sys.exit(main())
