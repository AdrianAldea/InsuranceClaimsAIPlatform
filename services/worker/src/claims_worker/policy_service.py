"""The policy service as an interface, with two implementations.

Like ``IPolicyService`` in .NET with a real and an in-memory implementation: the workflow
only knows the ``PolicyService`` protocol. ``McpPolicyService`` calls the .NET service over
MCP; ``InMemoryPolicyService`` reads the same seed file in-process for tests, so workflow
tests need no running .NET service.

A ``Protocol`` is Python's structural interface: any class with these methods fits, without
declaring that it implements it (duck typing that the type checker understands).
"""

from __future__ import annotations

import asyncio
import copy
import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol

from claims_worker import policy_client

SEED_FILE = (
    Path(__file__).resolve().parents[3]
    / "policy-service"
    / "src"
    / "PolicyService"
    / "Data"
    / "seed.json"
)
THEFT_OF_PARTS_LIMIT = "3000.00"  # clause 4.4 of both wordings, as in the .NET service


class PolicyRefusedError(RuntimeError):
    """The question was about a policy that the claim's customer does not hold."""


class PolicyService(Protocol):
    def for_customer(self, customer_id: str) -> PolicyService:
        """The same service, for one customer's claim only. The runner calls this with the
        customer on the claim row, before the graph starts, so no step and no model chooses
        whose policies are read."""
        ...

    def get_policy(self, policy_number: str, on_date: date) -> dict[str, Any]: ...
    def get_limits(self, policy_number: str, on_date: date) -> dict[str, Any]: ...
    def get_claim_history(self, policy_number: str) -> dict[str, Any]: ...
    def check_vehicle(self, policy_number: str, registration: str) -> dict[str, Any]: ...


class McpPolicyService:
    """Calls the .NET policy service. The graph's steps are synchronous, so each call
    runs the async MCP client to completion (each step runs in its own thread)."""

    def __init__(self, url: str, customer_id: str = "") -> None:
        self.url = url
        self.customer_id = customer_id  # empty: the service refuses every question

    def for_customer(self, customer_id: str) -> McpPolicyService:
        return McpPolicyService(self.url, customer_id)

    def get_policy(self, policy_number: str, on_date: date) -> dict[str, Any]:
        call = policy_client.get_policy(policy_number, on_date, self.customer_id, self.url)
        return asyncio.run(call)

    def get_limits(self, policy_number: str, on_date: date) -> dict[str, Any]:
        call = policy_client.get_limits(policy_number, on_date, self.customer_id, self.url)
        return asyncio.run(call)

    def get_claim_history(self, policy_number: str) -> dict[str, Any]:
        call = policy_client.get_claim_history(policy_number, self.customer_id, self.url)
        return asyncio.run(call)

    def check_vehicle(self, policy_number: str, registration: str) -> dict[str, Any]:
        call = policy_client.check_vehicle(policy_number, registration, self.customer_id, self.url)
        return asyncio.run(call)


class InMemoryPolicyService:
    """Same answers as the .NET service, from the same seed.json. For tests and demos.
    Without ``for_customer`` it answers about every policy, for tests of one step."""

    customer_id: str | None = None

    def __init__(self, seed_file: Path = SEED_FILE, today: date | None = None) -> None:
        seed = json.loads(seed_file.read_text(encoding="utf-8"))
        self.policies = {p["number"]: p for p in seed["policies"]}
        self.claims = seed["past_claims"]
        self.today = today or date(2026, 12, 21)

    def for_customer(self, customer_id: str) -> InMemoryPolicyService:
        bound = copy.copy(self)
        bound.customer_id = customer_id
        return bound

    def holder(self, policy_number: str) -> str:
        """The customer who holds a policy, or an empty text for an unknown policy."""
        return str(self.policies.get(policy_number, {}).get("customer_id", ""))

    def _find(self, policy_number: str) -> dict[str, Any] | None:
        """As CustomerCheck.cs: an unknown policy is an answer, another customer's is not."""
        policy = self.policies.get(policy_number)
        if policy and self.customer_id not in (None, policy["customer_id"]):
            raise PolicyRefusedError("this policy does not belong to the claim's customer")
        return policy

    def _term(self, policy: dict[str, Any], on_date: date) -> dict[str, Any] | None:
        for term in policy["terms"]:
            if date.fromisoformat(term["start"]) <= on_date <= date.fromisoformat(term["end"]):
                return dict(term)
        return None

    def get_policy(self, policy_number: str, on_date: date) -> dict[str, Any]:
        policy = self._find(policy_number)
        if policy is None:
            return {"found": False, "policyNumber": policy_number, "status": "unknown_policy"}
        term = self._term(policy, on_date)
        cancelled = policy.get("cancelled_on")
        if cancelled and on_date >= date.fromisoformat(cancelled):
            status = "cancelled"
        else:
            status = "active" if term else "not_in_force"
        return {
            "found": True,
            "policyNumber": policy_number,
            "product": policy["product"],
            "wordingVersion": term["wording_version"] if term else None,
            "status": status,
            "termStart": term["start"] if term else None,
            "termEnd": term["end"] if term else None,
            "policyStart": min(t["start"] for t in policy["terms"]),
            "customerId": policy["customer_id"],
        }

    def get_limits(self, policy_number: str, on_date: date) -> dict[str, Any]:
        policy = self._find(policy_number)
        term = self._term(policy, on_date) if policy else None
        if term is None:
            return {"found": False, "policyNumber": policy_number, "currency": "EUR"}
        return {
            "found": True,
            "policyNumber": policy_number,
            "coverLimit": term["cover_limit"],
            "excess": term["excess"],
            "glassReplacementExcess": term["glass_replacement_excess"],
            "theftOfPartsLimit": THEFT_OF_PARTS_LIMIT,
            "currency": "EUR",
        }

    def get_claim_history(self, policy_number: str) -> dict[str, Any]:
        policy = self._find(policy_number)
        if policy is None:
            return {"policyNumber": policy_number, "claimsInLast24Months": 0, "claims": []}
        mine = [
            c
            for c in self.claims
            if c["customer_id"] == policy["customer_id"]
            or c["registration"] == policy["registration"]
        ]
        since = self.today.replace(year=self.today.year - 2)
        recent = [c for c in mine if date.fromisoformat(c["incident_date"]) >= since]
        views = [
            {
                "reference": c["reference"],
                "policyNumber": c["policy_number"],
                "incidentDate": c["incident_date"],
                "type": c["type"],
                "amountPaid": str(Decimal(c["amount_paid"])),
            }
            for c in sorted(mine, key=lambda c: c["incident_date"], reverse=True)
        ]
        return {
            "policyNumber": policy_number,
            "claimsInLast24Months": len(recent),
            "claims": views,
        }

    def check_vehicle(self, policy_number: str, registration: str) -> dict[str, Any]:
        policy = self._find(policy_number)
        matches = policy is not None and _plate(policy["registration"]) == _plate(registration)
        if policy is None:
            reason = "unknown policy"
        else:
            reason = f"registration {'matches' if matches else 'does not match'} the insured car"
        return {"policyNumber": policy_number, "matches": matches, "reason": reason}


def _plate(registration: str) -> str:
    return "".join(c for c in registration.upper() if c.isalnum())
