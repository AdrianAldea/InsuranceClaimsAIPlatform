"""Fraud score, first release: a few plain rules with reasons.

The plan replaces this with a trained model in a later phase; until then these rules give
a score between 0 and 1 and say why. The score can send a claim to a fraud specialist,
never reject it (requirement F9).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

SPECIALIST_THRESHOLD = 0.5


@dataclass(frozen=True)
class FraudScore:
    score: float
    reasons: tuple[str, ...]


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
