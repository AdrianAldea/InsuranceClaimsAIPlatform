"""End-to-end test: Python calls the running .NET policy service over MCP.

Needs the policy service running (docker compose up, or dotnet run). It runs in CI, and
locally only when you ask for it:

    RUN_INTEGRATION=1 uv run pytest services/worker/tests/test_policy_client_integration.py -v
"""

import asyncio
import os
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest

from claims_worker import policy_client
from claims_worker.policy_service import InMemoryPolicyService, McpPolicyService
from claims_worker.settings import get_settings

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_INTEGRATION") != "1",
    reason="set RUN_INTEGRATION=1 with the policy service running",
)


def test_get_policy_picks_the_wording_of_the_term() -> None:
    result = asyncio.run(policy_client.get_policy("POL-2025-0117", date(2026, 2, 10)))
    assert result["status"] == "active"
    assert result["wordingVersion"] == "COMP-2025"


def test_limits_arrive_as_text_and_become_exact_decimals() -> None:
    result = asyncio.run(policy_client.get_limits("POL-2026-0042", date(2026, 11, 14)))
    assert Decimal(result["excess"]) == Decimal("200.00")
    assert Decimal(result["coverLimit"]) == Decimal("15000.00")


def test_vehicle_check() -> None:
    result = asyncio.run(policy_client.check_vehicle("POL-2026-0042", "b123ana"))
    assert result["matches"] is True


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
        for day in days:
            at = f"{number} on {day}"
            policy, limits = real.get_policy(number, day), real.get_limits(number, day)
            assert known(policy) == known(stand_in.get_policy(number, day)), at
            assert known(limits) == known(stand_in.get_limits(number, day)), at
        assert real.get_claim_history(number) == stand_in.get_claim_history(number), number
