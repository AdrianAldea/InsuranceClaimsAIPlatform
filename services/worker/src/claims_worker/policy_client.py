"""Client for the .NET policy service, over MCP.

The worker's agents use these functions as tools. Each function opens a short MCP
connection, calls one tool and returns its structured result. The current MCP
specification (2026-07-28) is stateless, so there is no session to keep open between calls.

Try it with the services running (docker compose up):

    uv run python -m claims_worker.policy_client POL-2026-0042 2026-11-14
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import date
from typing import Any

from mcp import Client

from claims_worker.settings import get_settings


class PolicyServiceError(RuntimeError):
    """The policy service answered with an error instead of a result."""


async def call_policy_tool(
    name: str, arguments: dict[str, Any], url: str | None = None
) -> dict[str, Any]:
    """Call one read-only tool on the policy service and return its structured result.

    Without ``url`` it uses ``POLICY_SERVICE_URL`` from the settings.
    """
    async with Client(url or get_settings().policy_service_url) as client:
        result = await client.call_tool(name, arguments)
    answer: dict[str, Any] | None = result.structured_content
    if result.is_error or answer is None:
        raise PolicyServiceError(f"{name} failed: {result.content}")
    return answer


async def get_policy(policy_number: str, on_date: date, url: str | None = None) -> dict[str, Any]:
    """Product, wording version and status of the policy term on ``on_date``."""
    args = {"policyNumber": policy_number, "onDate": on_date.isoformat()}
    return await call_policy_tool("get_policy", args, url)


async def get_limits(policy_number: str, on_date: date, url: str | None = None) -> dict[str, Any]:
    """Cover limit and excess amounts for the term on ``on_date``."""
    args = {"policyNumber": policy_number, "onDate": on_date.isoformat()}
    return await call_policy_tool("get_limits", args, url)


async def get_claim_history(policy_number: str, url: str | None = None) -> dict[str, Any]:
    """Earlier claims for the same customer or car."""
    return await call_policy_tool("get_claim_history", {"policyNumber": policy_number}, url)


async def check_vehicle(
    policy_number: str, registration: str, url: str | None = None
) -> dict[str, Any]:
    """Whether a registration matches the insured car."""
    args = {"policyNumber": policy_number, "registration": registration}
    return await call_policy_tool("check_vehicle", args, url)


async def _demo(policy_number: str, on_date: date) -> None:
    async with Client(get_settings().policy_service_url) as client:
        tools = await client.list_tools()
        print("Tools offered:", ", ".join(tool.name for tool in tools.tools))
    print("get_policy:", json.dumps(await get_policy(policy_number, on_date), indent=2))
    print("get_limits:", json.dumps(await get_limits(policy_number, on_date), indent=2))


if __name__ == "__main__":
    number = sys.argv[1] if len(sys.argv) > 1 else "POL-2026-0042"
    when = date.fromisoformat(sys.argv[2]) if len(sys.argv) > 2 else date(2026, 11, 14)
    asyncio.run(_demo(number, when))
