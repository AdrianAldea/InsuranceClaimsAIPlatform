"""The steps of the claim workflow. Each step reads the state and returns what it changed.

Rules every step follows (from the plan, "Rules that prevent common bugs"):

* A step that pauses with ``interrupt()`` starts again from its first line when the claim
  resumes. So pausing steps do nothing before ``interrupt()`` that must not happen twice:
  no emails, no inserts. Writing the audit log and the claim status is the runner's job,
  after each step has finished.
* Every loop has a limit: two customer questions, one coverage recheck.
* Money is calculated only by ``rules.payout``.
"""

from __future__ import annotations

import logging
from datetime import date
from decimal import Decimal
from typing import Any

from langchain_core.language_models import BaseChatModel
from langgraph.graph import END
from langgraph.runtime import Runtime
from langgraph.types import interrupt

from claims_worker.agents.coverage import ClaimFacts, CoverageAssessment
from claims_worker.agents.intake import extract_facts, missing_items
from claims_worker.agents.review import review_assessment
from claims_worker.documents.guard import without_orders
from claims_worker.documents.read_files import read_claim_files
from claims_worker.llm import describe_failure
from claims_worker.rules.cover_types import PayoutTerms, payout_terms
from claims_worker.rules.documents import unseen_problems
from claims_worker.rules.fraud import (
    SPECIALIST_THRESHOLD,
    FraudFacts,
    FraudScore,
    score_claim,
)
from claims_worker.rules.notice import late_notice
from claims_worker.rules.payout import EstimateLine, PayoutResult, calculate_payout
from claims_worker.rules.territory import in_territory, named_country
from claims_worker.workflow.cascade import answer_coverage
from claims_worker.workflow.context import WorkflowContext
from claims_worker.workflow.letters import approval_letter, rejection_letter
from claims_worker.workflow.state import ClaimState

log = logging.getLogger(__name__)
MAX_QUESTIONS = 2
MAX_RECHECKS = 1
TEAM_LEAD_ABOVE = Decimal("5000.00")
NOT_REVIEWED = "Not reviewed by the model"

Update = dict[str, Any]
Ctx = Runtime[WorkflowContext]


# --- helpers ---------------------------------------------------------------------


def estimate_lines(state: ClaimState) -> tuple[EstimateLine, ...]:
    return tuple(
        EstimateLine(
            id=line["id"],
            description=line["description"],
            net=Decimal(line["net"]),
            vat=Decimal(line["vat"]),
            betterment=Decimal(line["betterment"]),
        )
        for line in state.get("estimate", [])
    )


def customer_words(state: ClaimState) -> tuple[str, list[str]]:
    """The description and the later answers, as the agents get them. Staff see the full text."""
    answers = [without_orders(answer) for answer in state.get("answers", [])]
    return without_orders(state["description"]), answers


def country_of(state: ClaimState) -> str | None:
    """The country that the intake agent read, when the customer really names one. The state
    keeps what the model said."""
    facts = state["facts"]
    words = " ".join([state["description"], *state.get("answers", [])])
    return named_country(facts.get("country"), facts.get("place", ""), words)


def claim_facts(state: ClaimState) -> ClaimFacts:
    description, answers = customer_words(state)
    return ClaimFacts(
        description=description + "".join(f"\n\nLater answer: {a}" for a in answers),
        incident_date=date.fromisoformat(state["incident_date"]),
        wording_version=state["policy"]["wordingVersion"],
        lines=estimate_lines(state),
        documents=tuple(state.get("documents", [])),
        reported_on=date.fromisoformat(state["reported_on"]),
        country=country_of(state),
        incident_type=state["facts"]["incident_type"],
        document_facts=tuple(state.get("document_facts", [])),
    )


def document_problems(state: ClaimState) -> list[dict[str, str]]:
    """What does not fit in the photos and documents, for the person who decides."""
    checks = state.get("document_checks", {})
    not_paid = (state.get("payout") or {}).get("removed_line_ids", [])
    unseen = unseen_problems(checks.get("not_in_photos", {}), not_paid)
    return [*checks.get("problems", []), *unseen]


def payout_without(
    removed: list[str], cover_type: str | None, state: ClaimState, ctx: WorkflowContext
) -> tuple[PayoutResult, PayoutTerms]:
    """The amount when ``removed`` lines are not paid, and the limit and excess it used."""
    limits = ctx.policy.get_limits(
        state["policy_number"], date.fromisoformat(state["incident_date"])
    )
    terms = payout_terms(cover_type, state["policy"].get("wordingVersion"), limits)
    result = calculate_payout(
        estimate_lines(state), removed, limit=terms.limit, excess=terms.excess, covered=True
    )
    return result, terms


def coverage_record(assessment: CoverageAssessment) -> dict[str, Any]:
    return {
        **assessment.result.model_dump(),
        "passed_checks": assessment.passed_checks,
        "problems": list(assessment.problems),
        "dropped_exclusions": list(assessment.dropped_exclusions),
        "attempts": assessment.attempts,
        "prompt_version": assessment.prompt_version,
        "clauses": [
            {"clause_no": c.clause_no, "title": c.title, "kind": c.kind, "found_by": c.found_by}
            for c in assessment.clauses
        ],
    }


def run_coverage(state: ClaimState, ctx: WorkflowContext, feedback: list[str]) -> dict[str, Any]:
    policy = state["policy"]
    if policy.get("status") != "active":
        # No cover on that date. Code decides this; there is nothing for a model to read.
        return {
            "answer": "not_covered",
            "cover_type": "none",
            "removed_items": [],
            "citations": [],
            "missing_information": [],
            "explanation": f"The policy was {policy.get('status')} on the incident date.",
            "passed_checks": True,
            "problems": [],
            "attempts": 0,
            "prompt_version": "",
            "clauses": [],
        }
    return coverage_record(answer_coverage(ctx, claim_facts(state), feedback))


# --- the review ------------------------------------------------------------------


def review_claim(
    state: ClaimState, reviewer: BaseChatModel | None
) -> tuple[list[dict[str, str]], str | None]:
    """Checks before a person sees the claim: first in code, then by the review agent.
    Each problem names its source, because only coverage problems are worth a recheck.

    Returns the problems, and the version of the prompt when a model was asked."""
    problems = check_assessment(state)
    cover = state["coverage"]
    if reviewer is None or cover.get("attempts", 0) == 0:
        return problems, None  # no reviewer, or no model wrote the answer
    if cover["answer"] == "unclear":
        return problems, None  # nothing is paid or refused yet: a person decides in any case
    try:
        found, version = review_assessment(reviewer, claim_facts(state), state["coverage"])
    except Exception as error:  # the review is advice; never block a claim
        log.warning("review agent failed", exc_info=error)
        note = (
            f"{NOT_REVIEWED}: {describe_failure(error)}. "
            "Check the coverage answer and the lines not paid yourself."
        )
        return [*problems, {"source": "open_point", "text": note}], None
    return [*problems, *({"source": "coverage", "text": text} for text in found)], version


def check_assessment(state: ClaimState) -> list[dict[str, str]]:
    """The part of the review that code can do."""
    problems: list[dict[str, str]] = []
    cover = state["coverage"]
    if not cover["passed_checks"]:
        problems += [{"source": "coverage", "text": p} for p in cover["problems"]]
    if cover["answer"] == "unclear":
        missing = "; ".join(cover["missing_information"]) or "no reason given"
        problems.append({"source": "open_point", "text": f"Coverage unclear: {missing}"})
    if paid := state.get("payout"):
        problems += [{"source": "payout", "text": text} for text in check_payout(state, paid)]
    facts = claim_facts(state)
    for clause in cover.get("dropped_exclusions", []):
        text = f"The model first quoted the exclusion {clause}, then left it out. Read that clause."
        problems.append({"source": "open_point", "text": text})
    if late := late_notice(facts.incident_date, facts.reported_on):
        problems.append({"source": "open_point", "text": late})
    guess = state["facts"].get("country")
    if facts.country is None and in_territory(guess) is False:
        text = (
            f"The model read {guess} as the country, which the policy does not cover, but the "
            "customer's words do not name it. Ask where it happened."
        )
        problems.append({"source": "open_point", "text": text})
    if state["fraud"]["score"] is None:
        problems.append({"source": "fraud", "text": "No fraud score"})
    if state.get("status_note"):
        problems.append({"source": "open_point", "text": state["status_note"]})
    return problems + document_problems(state)


def check_payout(state: ClaimState, paid: dict[str, Any]) -> list[str]:
    """Work the amount out again from the kept lines, apart from ``rules.payout``."""
    problems = []
    kept = [line for line in estimate_lines(state) if line.id not in paid["removed_line_ids"]]
    eligible = Decimal(paid["eligible_total"])
    if sum((line.payable for line in kept), Decimal(0)) != eligible:
        problems.append("Kept lines do not add up")
    expected = max(min(eligible, Decimal(paid["limit"])) - Decimal(paid["excess"]), Decimal(0))
    if Decimal(paid["amount"]) != expected:
        problems.append("The amount is not the total after the limit and the excess")
    if Decimal(paid["amount"]) > Decimal(state["amount_claimed"]):
        problems.append("Payout is above the amount claimed")
    return problems


# --- steps -----------------------------------------------------------------------


def read_files(state: ClaimState, runtime: Ctx) -> Update:
    """Read the uploaded files that are new; see ``documents/read_files.py``."""
    ctx = runtime.context
    return read_claim_files(state, ctx, ctx.documents) if ctx.documents else {}


def intake(state: ClaimState, runtime: Ctx) -> Update:
    ctx = runtime.context
    incident = date.fromisoformat(state["incident_date"])
    policy = ctx.policy.get_policy(state["policy_number"], incident)
    facts, version = extract_facts(ctx.model, *customer_words(state))
    missing = missing_items(
        facts, policy.get("wordingVersion"), state.get("documents", []), len(state["estimate"])
    )
    return {
        "policy": policy,
        "facts": facts.model_dump(),
        "missing": missing,
        "prompt_versions": {**state.get("prompt_versions", {}), "intake": version},
    }


def after_intake(state: ClaimState) -> str | list[str]:
    if state["policy"].get("status") != "active" or not state["missing"]:
        return ["coverage", "fraud"]  # both run at the same time
    if state.get("questions", 0) < MAX_QUESTIONS:
        return "ask_customer"
    return "incomplete"


def ask_customer(state: ClaimState) -> Update:
    # Pauses here. The claim waits, for days if needed; the worker is free meanwhile.
    answer: dict[str, Any] = interrupt({"type": "question", "missing": state["missing"]})
    update: Update = {
        "answers": [*state.get("answers", []), answer.get("text", "")],
        "documents": sorted({*state.get("documents", []), *answer.get("documents", [])}),
        "questions": state.get("questions", 0) + 1,
    }
    if answer.get("estimate"):
        update["estimate"] = answer["estimate"]
    return update


def incomplete(state: ClaimState, runtime: Ctx) -> Update:
    """Documents still missing after the questions: no coverage assessment, but the fraud
    score is still worked out (it can send the claim to the specialist), and the note
    reaches the person deciding through the review problems."""
    note = f"Still missing after {MAX_QUESTIONS} questions: {', '.join(state['missing'])}"
    return {
        **fraud(state, runtime),
        "status_note": note,
        "review": {"problems": [{"source": "open_point", "text": note}, *document_problems(state)]},
    }


def coverage(state: ClaimState, runtime: Ctx) -> Update:
    return {"coverage": run_coverage(state, runtime.context, feedback=[])}


def fraud(state: ClaimState, runtime: Ctx) -> Update:
    try:
        result = fraud_score(state, runtime.context)
    except Exception:
        # The claim goes on without a score; the technical error is for the log only.
        log.exception("fraud check failed for claim %s", state["claim_id"])
        reason = "The fraud check did not run, so there is no score."
        return {"fraud": {"score": None, "reasons": [reason]}}
    return {
        "fraud": {
            "score": result.score,
            "reasons": list(result.reasons),
            "threshold": result.threshold,
            "model_version": result.model_version,
        }
    }


def fraud_score(state: ClaimState, ctx: WorkflowContext) -> FraudScore:
    """The trained model's score, or the rules' when the context has no model."""
    policy = state["policy"]
    history = ctx.policy.get_claim_history(state["policy_number"])
    incident_date = date.fromisoformat(state["incident_date"])
    reported_on = date.fromisoformat(state["reported_on"])
    amount_claimed = Decimal(state["amount_claimed"])
    estimate_total = sum((line.payable for line in estimate_lines(state)), Decimal(0))
    if ctx.fraud_model is None:
        return score_claim(
            incident_date, reported_on, amount_claimed, estimate_total, policy, history
        )
    start = policy.get("policyStart")
    photos = state.get("document_checks", {}).get("signals", {})
    return ctx.fraud_model.score(
        FraudFacts(
            incident_date=incident_date,
            reported_on=reported_on,
            amount_claimed=amount_claimed,
            estimate_total=estimate_total,
            earlier_claims=history.get("claimsInLast24Months", 0),
            policy_start=date.fromisoformat(start) if start else None,
            incident_type=state.get("facts", {}).get("incident_type"),
            photo_before_incident=photos.get("photo_before_incident"),
            photo_reused=photos.get("photo_reused"),
            photo_mismatch=photos.get("photo_mismatch"),
        )
    )


def payout(state: ClaimState, runtime: Ctx) -> Update:
    cover = state["coverage"]
    if cover["answer"] != "covered" or not cover["passed_checks"]:
        return {"payout": None}  # a person decides; no amount is proposed
    removed = [item["line_id"] for item in cover["removed_items"]]
    cover_type = cover.get("cover_type")
    result, terms = payout_without(removed, cover_type, state, runtime.context)
    return {
        "payout": {
            "cover_type": cover_type,
            "amount": str(result.amount),
            "eligible_total": str(result.eligible_total),
            "removed_total": str(result.removed_total),
            "capped_at_limit": result.capped_at_limit,
            "excess_applied": str(result.excess_applied),
            "removed_line_ids": list(result.removed_line_ids),
            "limit": str(terms.limit),
            "excess": str(terms.excess),
        }
    }


def review(state: ClaimState, runtime: Ctx) -> Update:
    problems, version = review_claim(state, runtime.context.review_model)
    update: Update = {"review": {"problems": problems}}
    if version:
        update["prompt_versions"] = {**state.get("prompt_versions", {}), "review": version}
    return update


def after_review(state: ClaimState) -> str:
    coverage_problems = [p for p in state["review"]["problems"] if p["source"] == "coverage"]
    if coverage_problems and state.get("rechecks", 0) < MAX_RECHECKS:
        return "coverage_recheck"
    return "route_decision"


def coverage_recheck(state: ClaimState, runtime: Ctx) -> Update:
    feedback = [p["text"] for p in state["review"]["problems"] if p["source"] == "coverage"]
    return {
        "coverage": run_coverage(state, runtime.context, feedback),
        "rechecks": state.get("rechecks", 0) + 1,
    }


def route_decision(state: ClaimState) -> Update:
    paid = state.get("payout")
    amount = Decimal(paid["amount"]) if paid else Decimal(0)
    return {"decided_by_role": "team_lead" if amount > TEAM_LEAD_ABOVE else "handler"}


def who_decides(state: ClaimState) -> str:
    fraud = state.get("fraud", {})
    score = fraud.get("score") or 0
    # Claims scored before the trained model have no threshold of their own.
    refer = score >= fraud.get("threshold", SPECIALIST_THRESHOLD)
    return "specialist_review" if refer else "decision"


def specialist_review(state: ClaimState) -> Update:
    finding: dict[str, Any] = interrupt({"type": "fraud_review", "score": state["fraud"]["score"]})
    return {"specialist": finding}


def after_finalize(state: ClaimState) -> str:
    return "decision" if state["outcome"]["status"] == "needs_team_lead" else END


def decision(state: ClaimState) -> Update:
    choice: dict[str, Any] = interrupt(
        {"type": "approval", "role": state.get("decided_by_role", "handler")}
    )
    return {"decision": choice}


def finalize(state: ClaimState, runtime: Ctx) -> Update:
    """Turn the person's decision into the outcome and the letter. Runs once, after the
    last pause, so the letter is produced exactly once."""
    choice = state["decision"]
    common = {
        "reference": state.get("reference", ""),
        "incident_date": state["incident_date"],
        "policy_number": state["policy_number"],
    }
    if choice["action"] == "reject":
        letter = rejection_letter(**common, reason=choice.get("reason", ""))
        return {"outcome": {"status": "rejected", "amount": "0.00", "letter": letter}}

    # Approve or change: code recalculates the amount from the lines the person kept, with the
    # limit and excess of the cover type (the agents' one, unless the person corrected it).
    cover = state.get("coverage", {})
    cover_type = choice.get("cover_type") or cover.get("cover_type")
    if choice["action"] == "change":
        removed = list(choice.get("removed_line_ids", []))
    else:
        removed = [item["line_id"] for item in cover.get("removed_items", [])]
    result, terms = payout_without(removed, cover_type, state, runtime.context)
    if result.amount > TEAM_LEAD_ABOVE and choice.get("role") != "team_lead":
        # The person kept lines the agents removed and the payout is now above the
        # handler's limit: a team lead decides instead. Checked on the FINAL amount.
        note = (
            f"{choice.get('user', 'The handler')} chose to pay {result.amount} EUR, above "
            f"{TEAM_LEAD_ABOVE} EUR: a team lead decides."
        )
        if cover_type != cover.get("cover_type"):
            # The proposal on the screen is still the agents' one, so say what was corrected.
            note += f" The handler changed the cover type to {cover_type}."
        problems = [*state.get("review", {}).get("problems", [])]
        return {
            "decided_by_role": "team_lead",
            "review": {"problems": [*problems, {"source": "open_point", "text": note}]},
            "outcome": {"status": "needs_team_lead"},
        }
    letter = approval_letter(
        **common,
        amount=str(result.amount),
        excess=str(terms.excess),
        limit=str(terms.limit) if result.capped_at_limit else None,
        removed=removed,
    )
    return {"outcome": {"status": "approved", "amount": str(result.amount), "letter": letter}}
