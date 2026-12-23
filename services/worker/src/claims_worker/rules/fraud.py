"""Fraud score: which claims a fraud specialist should look at first.

Two ways to score, both plain arithmetic with reasons, no language model:

* ``FraudModel``: a logistic regression trained on invented claims (see ``ml/fraud``). Its
  numbers are in ``fraud_model.json``, so the worker needs no machine learning package, and
  a new model is a readable change in a pull request. This is the normal way.
* ``score_claim``: a few hand-written rules, the first release's score. The workflow uses
  them when ``FRAUD_SCORE=rules``, and in tests that check something else.

The score can send a claim to a fraud specialist, never reject it (requirement F9). It uses
dates, amounts, the kind of damage and the number of earlier claims. It never uses a name,
an age, an address or the customer's own words.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

SPECIALIST_THRESHOLD = 0.5  # for the rules; a trained model brings its own
MODEL_FILE = Path(__file__).with_name("fraud_model.json")
MAX_REASONS = 3
MIN_CONTRIBUTION = 0.25  # in log-odds; a smaller push is not worth a handler's attention


@dataclass(frozen=True)
class FraudScore:
    score: float
    reasons: tuple[str, ...]
    threshold: float = SPECIALIST_THRESHOLD  # from here on a specialist looks first
    model_version: str = "rules"


# --- the trained model --------------------------------------------------------------------


@dataclass(frozen=True)
class FraudFacts:
    """Everything the model may know about a claim."""

    incident_date: date
    reported_on: date
    amount_claimed: Decimal
    estimate_total: Decimal
    earlier_claims: int  # in the 24 months before today
    policy_start: date | None  # first day of the first term; None: unknown policy
    incident_type: str | None  # from intake, such as "collision"
    # From the photo checks. None: there are no photos, or nobody looked at them.
    photo_before_incident: bool | None = None  # taken before the incident date
    photo_reused: bool | None = None  # the same picture is in another claim
    photo_mismatch: bool | None = None  # shows no damage on a part the estimate repairs


def features(facts: FraudFacts, typical_cost: Mapping[str, float]) -> dict[str, float | None]:
    """The model's inputs. Training and the workflow both call this function, so a claim is
    measured the same way in both. ``None`` means unknown, and then adds nothing.

    Days and costs go through a logarithm: the step from day 5 to day 10 says more than the
    step from day 205 to day 210.
    """
    estimate = float(facts.estimate_total)
    typical = typical_cost.get(facts.incident_type or "")
    since_start = (facts.incident_date - facts.policy_start).days if facts.policy_start else None
    to_report = max((facts.reported_on - facts.incident_date).days, 0)
    return {
        "days_since_start": None
        if since_start is None
        else math.log1p(min(max(since_start, 0), 365)),
        "earlier_claims": float(min(facts.earlier_claims, 5)),
        "days_to_report": math.log1p(min(to_report, 365)),
        "claimed_above_estimate": min(max(float(facts.amount_claimed) / estimate - 1, 0.0), 2.0)
        if estimate > 0
        else None,
        "cost_vs_typical": min(max(math.log(estimate / typical), -2.0), 2.0)
        if estimate > 0 and typical
        else None,
        "photo_before_incident": _yes_no(facts.photo_before_incident),
        "photo_reused": _yes_no(facts.photo_reused),
        "photo_mismatch": _yes_no(facts.photo_mismatch),
    }


def _yes_no(value: bool | None) -> float | None:
    return None if value is None else float(value)


@dataclass(frozen=True)
class FraudModel:
    """A logistic regression: a sum of ``weight * (value - average)`` turned into 0 to 1.

    Each part of that sum says how far one fact moves this claim away from an average claim.
    For a model like this, those parts are exactly the SHAP values, so the largest ones are
    the reasons.
    """

    version: str
    intercept: float
    threshold: float
    weights: dict[str, float]
    averages: dict[str, float]
    typical_cost: dict[str, float]

    @classmethod
    def load(cls, path: Path = MODEL_FILE) -> FraudModel:
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            version=data["version"],
            intercept=data["intercept"],
            threshold=data["threshold"],
            weights={name: f["weight"] for name, f in data["features"].items()},
            averages={name: f["average"] for name, f in data["features"].items()},
            typical_cost=data["typical_cost"],
        )

    def contributions(self, facts: FraudFacts) -> dict[str, float]:
        values = features(facts, self.typical_cost)
        return {
            name: 0.0 if (value := values[name]) is None else weight * (value - self.averages[name])
            for name, weight in self.weights.items()
        }

    def score(self, facts: FraudFacts) -> FraudScore:
        """The probability of fraud, with the strongest reasons first."""
        parts = self.contributions(facts)
        probability = 1 / (1 + math.exp(-(self.intercept + sum(parts.values()))))
        strongest = sorted(parts, key=lambda name: -parts[name])[:MAX_REASONS]
        return FraudScore(
            score=round(probability, 2),
            reasons=tuple(
                _reason(name, facts, self.typical_cost)
                for name in strongest
                if parts[name] >= MIN_CONTRIBUTION
            ),
            threshold=self.threshold,
            model_version=self.version,
        )


def _reason(name: str, facts: FraudFacts, typical_cost: Mapping[str, float]) -> str:
    match name:
        case "days_since_start" if facts.policy_start:
            days = (facts.incident_date - facts.policy_start).days
            return f"incident {days} days after the policy started"
        case "earlier_claims":
            return f"{facts.earlier_claims} claims in the last 24 months"
        case "days_to_report":
            return (
                f"reported {(facts.reported_on - facts.incident_date).days} days after the incident"
            )
        case "claimed_above_estimate":
            above = facts.amount_claimed / facts.estimate_total - 1
            return f"amount claimed is {above:.0%} above the repair estimate"
        case "cost_vs_typical":
            times = float(facts.estimate_total) / typical_cost[facts.incident_type or ""]
            return f"repair estimate is {times:.1f} times the usual cost for this kind of damage"
        case "photo_before_incident":
            return "a photo was taken before the incident date"
        case "photo_reused":
            return "a photo was already used in another claim"
        case "photo_mismatch":
            return "the photos show no damage on a part that the estimate repairs"
        case _:
            raise ValueError(f"no text for {name}")


# --- the rules ----------------------------------------------------------------------------


def score_claim(
    incident_date: date,
    reported_on: date,
    amount_claimed: Decimal,
    estimate_total: Decimal,
    policy: dict[str, Any],
    history: dict[str, Any],
) -> FraudScore:
    points = 0.0
    reasons: list[str] = []

    earlier = history.get("claimsInLast24Months", 0)
    if earlier >= 2:
        points += 0.3
        reasons.append(f"{earlier} claims in the last 24 months")

    if policy.get("termStart"):
        days = (incident_date - date.fromisoformat(policy["termStart"])).days
        if 0 <= days <= 30:
            points += 0.25
            reasons.append(f"incident {days} days after the policy term started")

    late = (reported_on - incident_date).days
    if late > 30:
        points += 0.15
        reasons.append(f"reported {late} days after the incident")

    if estimate_total > 0 and amount_claimed > estimate_total * Decimal("1.2"):
        points += 0.2
        reasons.append("amount claimed is more than 20% above the repair estimate")

    return FraudScore(round(min(points, 1.0), 2), tuple(reasons))
