"""End-to-end test: Python calls the running .NET policy service over MCP.

Needs the policy service and Keycloak running (docker compose up). It runs in CI, and
locally only when you ask for it:

    RUN_INTEGRATION=1 uv run pytest services/worker/tests/test_policy_client_integration.py -v
"""

import asyncio
import os
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import httpx2
import pytest

from claims_worker import policy_client
from claims_worker.policy_service import InMemoryPolicyService, McpPolicyService
from claims_worker.settings import get_settings

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_INTEGRATION") != "1",
    reason="set RUN_INTEGRATION=1 with the policy service and Keycloak running",
)


def test_get_policy_picks_the_wording_of_the_term() -> None:
    result = asyncio.run(policy_client.get_policy("POL-2025-0117", date(2026, 2, 10), "CUS-002"))
    assert result["status"] == "active"
    assert result["wordingVersion"] == "COMP-2025"


def test_limits_arrive_as_text_and_become_exact_decimals() -> None:
    result = asyncio.run(policy_client.get_limits("POL-2026-0042", date(2026, 11, 14), "CUS-001"))
    assert Decimal(result["excess"]) == Decimal("200.00")
    assert Decimal(result["coverLimit"]) == Decimal("15000.00")


def test_vehicle_check() -> None:
    result = asyncio.run(policy_client.check_vehicle("POL-2026-0042", "b123ana", "CUS-001"))
    assert result["matches"] is True


@pytest.mark.parametrize("customer_id", ["CUS-002", ""], ids=["another customer", "nobody"])
def test_a_policy_is_only_shown_for_its_own_customer(customer_id: str) -> None:
    call = policy_client.get_limits("POL-2026-0042", date(2026, 11, 14), customer_id)
    with pytest.raises(policy_client.PolicyServiceError, match="customer"):
        asyncio.run(call)


@pytest.mark.parametrize("header", [{}, {"Authorization": "Bearer dev-ana"}], ids=["none", "bad"])
def test_the_service_answers_nobody_without_a_keycloak_token(header: dict[str, str]) -> None:
    response = httpx2.post(get_settings().policy_service_url, json={}, headers=header)
    assert response.status_code == 401
    assert "resource_metadata" in response.headers["WWW-Authenticate"]  # where to sign in


def test_the_in_memory_stand_in_gives_the_same_answers_as_the_net_service() -> None:
    """Every other worker test uses InMemoryPolicyService. This keeps it honest: if a rule
    changes in PolicyTools.cs only, those tests would go on passing against an old rule."""
    real = McpPolicyService(get_settings().policy_service_url)
    stand_in = InMemoryPolicyService(today=datetime.now(UTC).date())

    def known(answer: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in answer.items() if value is not None}

    days = [date(2024, 1, 1), date(2026, 2, 28), date(2026, 3, 1), date(2026, 6, 29),
            date(2026, 6, 30), date(2026, 7, 15), date(2027, 6, 1)]  # fmt: skip
    for number in [*stand_in.policies, "POL-0000-0000"]:
        asked = real.for_customer(stand_in.holder(number) or "CUS-001")
        for day in days:
            at = f"{number} on {day}"
            policy, limits = asked.get_policy(number, day), asked.get_limits(number, day)
            assert known(policy) == known(stand_in.get_policy(number, day)), at
            assert known(limits) == known(stand_in.get_limits(number, day)), at
        assert asked.get_claim_history(number) == stand_in.get_claim_history(number), number
        for plate in ("B 123 ANA", "b-123-ana", "B 999 XYZ"):
            answer = asked.check_vehicle(number, plate)
            assert answer == stand_in.check_vehicle(number, plate), f"{number}, {plate}"
