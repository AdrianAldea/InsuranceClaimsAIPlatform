"""Invented claims, about 8% of them fraud: 5,000 to learn from and 5,000 to judge with.

Everything a model can learn from these claims was put in by the numbers below, so a good
result proves that the pipeline works, not that it would catch real fraud.

The claims are made hard on purpose:

* 30% of the fraud claims look exactly like honest ones, so no model can find them all.
* 2% of the honest claims look like fraud: people do have accidents in their first week.

``random.Random`` from the standard library gives the same claims for the same seed on every
computer and Python version, which numpy does not promise.
"""

from __future__ import annotations

import hashlib
import math
import random
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from claims_worker.rules.fraud import FraudFacts

SEED = 20261223  # the claims to learn from; the next seed makes the ones to judge with
COUNT = 5000
FRAUD_RATE = 0.08
FRAUD_THAT_LOOKS_HONEST = 0.30
HONEST_THAT_LOOKS_LIKE_FRAUD = 0.02
CLAIMS_WITH_PHOTOS = 0.6
YEARS = 3  # how long a policy has run at most; most have been renewed at least once

# incident type -> (share of claims, middle repair cost in EUR)
INCIDENTS = {
    "collision": (0.42, 1900),
    "parked_damage": (0.28, 1100),
    "hail_storm_flood": (0.10, 2200),
    "glass": (0.12, 420),
    "theft": (0.08, 1500),
}


@dataclass(frozen=True)
class LabelledClaim:
    facts: FraudFacts
    fraud: bool


def make_claims(count: int = COUNT, seed: int = SEED) -> list[LabelledClaim]:
    rng = random.Random(seed)
    return [_claim(rng) for _ in range(count)]


def fingerprint(claims: list[LabelledClaim]) -> str:
    """Changes when any claim changes. Stored with the model and in MLflow, so a result can
    be tied to the exact data behind it."""
    return hashlib.sha256("\n".join(map(repr, claims)).encode()).hexdigest()[:12]


def _claim(rng: random.Random) -> LabelledClaim:
    fraud = rng.random() < FRAUD_RATE
    looks_like_fraud = rng.random() < (
        1 - FRAUD_THAT_LOOKS_HONEST if fraud else HONEST_THAT_LOOKS_LIKE_FRAUD
    )
    policy_start = date(2023, 1, 1) + timedelta(days=rng.randrange(400))
    kinds = list(INCIDENTS)
    kind = rng.choices(kinds, weights=[INCIDENTS[k][0] for k in kinds])[0]
    middle = INCIDENTS[kind][1]

    if looks_like_fraud:
        early = rng.random() < 0.55
        since_start = int(rng.expovariate(1 / 20)) if early else rng.randrange(YEARS * 365)
        earlier = _poisson(rng, 1.3)
        to_report = int(rng.expovariate(1 / (35 if rng.random() < 0.3 else 8)))
        inflated = rng.random() < 0.5
        ratio = 1 + (rng.expovariate(1 / 0.35) if inflated else 0)
        cost = middle * math.exp(rng.gauss(0.4, 0.5))
        before, reused, mismatch = 0.12, 0.12, 0.25
    else:
        since_start = rng.randrange(YEARS * 365)
        earlier = _poisson(rng, 0.7)
        to_report = int(rng.expovariate(1 / (25 if rng.random() < 0.06 else 4)))
        ratio = 1 + (abs(rng.gauss(0, 0.06)) if rng.random() < 0.2 else 0)
        cost = middle * math.exp(rng.gauss(0, 0.5))
        # Wrong camera clocks, and photos that the vision model misreads.
        before, reused, mismatch = 0.005, 0.002, 0.05

    photos = rng.random() < CLAIMS_WITH_PHOTOS
    incident = policy_start + timedelta(days=since_start)
    estimate = Decimal(round(cost * 100)) / 100
    return LabelledClaim(
        FraudFacts(
            incident_date=incident,
            reported_on=incident + timedelta(days=to_report),
            amount_claimed=(estimate * Decimal(repr(ratio))).quantize(Decimal("0.01")),
            estimate_total=estimate,
            earlier_claims=earlier,
            policy_start=policy_start,
            incident_type=kind,
            photo_before_incident=rng.random() < before if photos else None,
            photo_reused=rng.random() < reused if photos else None,
            photo_mismatch=rng.random() < mismatch if photos else None,
        ),
        fraud,
    )


def _poisson(rng: random.Random, mean: float) -> int:
    """How many events happen when ``mean`` are expected (Knuth's method)."""
    limit, product, count = math.exp(-mean), rng.random(), 0
    while product > limit:
        product *= rng.random()
        count += 1
    return count
