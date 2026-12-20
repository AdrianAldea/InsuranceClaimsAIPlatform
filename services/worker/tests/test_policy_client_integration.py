"""End-to-end test: Python calls the running .NET policy service over MCP.

Needs the policy service running (docker compose up, or dotnet run). It runs in CI, and
locally only when you ask for it:

    RUN_INTEGRATION=1 uv run pytest services/worker/tests/test_policy_client_integration.py -v
"""

import asyncio
import os
from datetime import date
from decimal import Decimal

import pytest

from claims_worker import policy_client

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
