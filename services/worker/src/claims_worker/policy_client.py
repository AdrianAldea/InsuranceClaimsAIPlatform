"""Client for the .NET policy service, over MCP.

The worker's agents use these functions as tools. Each function opens a short MCP
connection, calls one tool and returns its structured result. The current MCP
specification (2026-07-28) is stateless, so there is no session to keep open between calls.

Every call says two things about itself, and the policy service checks both:

* who is asking: the worker's own token from Keycloak (``service_token.py``);
* for whom: the customer whose claim this is. It travels in ``_meta``, the part of an MCP
  request that is not a tool argument, so a model that fills in arguments can never choose
  it. The service answers only about this customer's own policies.

Try it with the services running (docker compose up):

    uv run python -m claims_worker.policy_client CUS-001 POL-2026-0042 2026-11-14
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import date
from typing import Any

from mcp import Client
from mcp.types import RequestParamsMeta

from claims_worker.service_token import get_service_token
from claims_worker.settings import get_settings

CUSTOMER_META_KEY = "claims-ai.example/customer-id"  # the same text is in CustomerCheck.cs


class PolicyServiceError(RuntimeError):
    """The policy service answered with an error instead of a result."""


async def call_policy_tool(
    name: str, arguments: dict[str, Any], customer_id: str, url: str | None = None
) -> dict[str, Any]:
    """Call one read-only tool on the policy service and return its structured result.

    Without ``url`` it uses ``POLICY_SERVICE_URL`` from the settings.
    """
    address = url or get_settings().policy_service_url
    async with Client(address, auth=get_service_token()) as client:
        meta: RequestParamsMeta = {CUSTOMER_META_KEY: customer_id}  # type: ignore[misc]
        result = await client.call_tool(name, arguments, meta=meta)
    answer: dict[str, Any] | None = result.structured_content
    if result.is_error or answer is None:
        reason = " ".join(part.text for part in result.content if part.type == "text")
        raise PolicyServiceError(f"{name} failed: {reason}")
    return answer


async def get_policy(
    policy_number: str, on_date: date, customer_id: str, url: str | None = None
) -> dict[str, Any]:
    """Product, wording version and status of the policy term on ``on_date``."""
    args = {"policyNumber": policy_number, "onDate": on_date.isoformat()}
    return await call_policy_tool("get_policy", args, customer_id, url)


async def get_limits(
    policy_number: str, on_date: date, customer_id: str, url: str | None = None
) -> dict[str, Any]:
    """Cover limit and excess amounts for the term on ``on_date``."""
    args = {"policyNumber": policy_number, "onDate": on_date.isoformat()}
    return await call_policy_tool("get_limits", args, customer_id, url)


async def get_claim_history(
    policy_number: str, customer_id: str, url: str | None = None
) -> dict[str, Any]:
    """Earlier claims for the same customer or car."""
    args = {"policyNumber": policy_number}
    return await call_policy_tool("get_claim_history", args, customer_id, url)


async def check_vehicle(
    policy_number: str, registration: str, customer_id: str, url: str | None = None
) -> dict[str, Any]:
    """Whether a registration matches the insured car."""
    args = {"policyNumber": policy_number, "registration": registration}
    return await call_policy_tool("check_vehicle", args, customer_id, url)


async def _demo(customer_id: str, policy_number: str, on_date: date) -> None:
    async with Client(get_settings().policy_service_url, auth=get_service_token()) as client:
        tools = await client.list_tools()
        print("Tools offered:", ", ".join(tool.name for tool in tools.tools))
    policy = await get_policy(policy_number, on_date, customer_id)
    print("get_policy:", json.dumps(policy, indent=2))
    limits = await get_limits(policy_number, on_date, customer_id)
    print("get_limits:", json.dumps(limits, indent=2))


if __name__ == "__main__":
    customer = sys.argv[1] if len(sys.argv) > 1 else "CUS-001"
    number = sys.argv[2] if len(sys.argv) > 2 else "POL-2026-0042"
    when = date.fromisoformat(sys.argv[3]) if len(sys.argv) > 3 else date(2026, 11, 14)
    try:
        asyncio.run(_demo(customer, number, when))
    except* PolicyServiceError as errors:
        sys.exit("\n".join(str(error) for error in errors.exceptions))
