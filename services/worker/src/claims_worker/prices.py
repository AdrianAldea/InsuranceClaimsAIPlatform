"""What a model call costs, for the "Model calls" table.

A cloud model is paid per token: set the two prices of your model in the settings. A model on
your own PC has no price per token. It uses electricity while it works, so it can have a price
per hour: a graphics card that draws 300 watts at 0.30 a kilowatt-hour costs about 0.09.

Without a price the cost is unknown (``None``), never zero: an unknown price must not look
like "free".
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal

from claims_worker.settings import WorkerSettings
from claims_worker.tracing import ModelCall

MILLION = Decimal(1_000_000)
MS_PER_HOUR = Decimal(3_600_000)
SMALLEST = Decimal("0.000001")  # agent_run.cost_usd has six decimals

Price = Callable[[ModelCall], Decimal | None]


def unknown_price(call: ModelCall) -> Decimal | None:
    return None


def price_of(settings: WorkerSettings) -> Price:
    """The function that gives a call its cost, for these settings."""
    if settings.llm_provider == "ollama":
        return lambda call: _rounded(call.duration_ms * settings.ollama_usd_per_hour / MS_PER_HOUR)
    per_input = settings.llm_usd_per_million_input_tokens
    per_output = settings.llm_usd_per_million_output_tokens
    if per_input is None or per_output is None:
        return unknown_price

    def by_tokens(call: ModelCall) -> Decimal | None:
        if call.input_tokens is None or call.output_tokens is None:
            return None  # a failed call: the provider did not say what it used
        used = call.input_tokens * per_input + call.output_tokens * per_output
        return _rounded(used / MILLION)

    return by_tokens


def _rounded(amount: Decimal) -> Decimal:
    return amount.quantize(SMALLEST)
