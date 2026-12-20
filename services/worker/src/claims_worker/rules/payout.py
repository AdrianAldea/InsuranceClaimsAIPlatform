"""Payout calculation for one cover type.

The formula, from the project plan:

    payout = max(min(sum over eligible lines of (net - betterment + VAT), limit) - excess, 0)

Rules this module follows:

* Money is always ``Decimal``, never ``float``. ``Decimal("0.1") + Decimal("0.2")`` is exactly
  ``0.3``; with floats it is ``0.30000000000000004``. Create Decimals from strings, not floats.
  (.NET developers: this is the same idea as C# ``decimal``.)
* Rounding happens once, at the end, to one cent, with ROUND_HALF_UP (0.005 becomes 0.01).
* The limit is applied before the excess. The invented policy wording states this order,
  and a test covers it, because real policies differ.
* A language model may propose which estimate lines to remove, but it never supplies an
  amount. This function reads every amount from the estimate lines themselves.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")
ZERO = Decimal("0")


@dataclass(frozen=True, slots=True)
class EstimateLine:
    """One line of a repair estimate.

    ``frozen=True`` makes instances immutable, like a C# ``record``.

    Attributes:
        id: Stable identifier of the line, for example ``"L7"``. Removals point to this.
        description: Text from the estimate, for example ``"Polish front door"``.
        net: Amount before VAT.
        vat: VAT on this line. Private customers cannot reclaim VAT, so it is paid.
        betterment: Part of the cost that makes the car better than before the incident
            (new-for-old parts). Not paid. Zero in the first release.
    """

    id: str
    description: str
    net: Decimal
    vat: Decimal = ZERO
    betterment: Decimal = ZERO

    def __post_init__(self) -> None:
        for name in ("net", "vat", "betterment"):
            value = getattr(self, name)
            if not isinstance(value, Decimal):
                raise TypeError(f"{name} must be a Decimal, got {type(value).__name__}")
            if value < ZERO:
                raise ValueError(f"{name} cannot be negative on line {self.id}")
        if self.betterment > self.net:
            raise ValueError(f"betterment cannot exceed the net amount on line {self.id}")

    @property
    def payable(self) -> Decimal:
        """What this line contributes before the limit and the excess."""
        return self.net - self.betterment + self.vat


@dataclass(frozen=True, slots=True)
class PayoutResult:
    """The amount and every step that produced it, so a handler can see each euro."""

    amount: Decimal
    eligible_total: Decimal
    removed_total: Decimal
    capped_at_limit: bool
    excess_applied: Decimal
    removed_line_ids: tuple[str, ...] = field(default_factory=tuple)


def calculate_payout(
    lines: Iterable[EstimateLine],
    removed_line_ids: Iterable[str],
    limit: Decimal,
    excess: Decimal,
    covered: bool,
) -> PayoutResult:
    """Calculate the payout for one cover type.

    Args:
        lines: All lines of the repair estimate.
        removed_line_ids: Lines excluded by the coverage decision, each backed by a clause.
        limit: Cover limit for this cover type, from the policy service.
        excess: Excess (deductible) for this cover type, from the policy service.
        covered: Whether the claim is covered at all.

    Returns:
        A ``PayoutResult``. The same input always gives the same result.

    Raises:
        ValueError: If a removed line does not exist, a line ID repeats, or the limit or
            excess is negative. A wrong input must stop the claim, not produce a number.
    """
    if limit < ZERO or excess < ZERO:
        raise ValueError("limit and excess cannot be negative")

    all_lines = list(lines)
    ids = [line.id for line in all_lines]
    if len(ids) != len(set(ids)):
        raise ValueError("estimate line IDs must be unique")

    removed = tuple(dict.fromkeys(removed_line_ids))  # keeps order, drops repeats
    unknown = set(removed) - set(ids)
    if unknown:
        raise ValueError(f"removed lines not on the estimate: {sorted(unknown)}")

    eligible = [line for line in all_lines if line.id not in removed]
    eligible_total = sum((line.payable for line in eligible), ZERO)
    removed_total = sum((line.payable for line in all_lines if line.id in removed), ZERO)

    if not covered:
        return PayoutResult(
            amount=Decimal("0.00"),
            eligible_total=_cents(eligible_total),
            removed_total=_cents(removed_total),
            capped_at_limit=False,
            excess_applied=Decimal("0.00"),
            removed_line_ids=removed,
        )

    capped = min(eligible_total, limit)
    amount = max(capped - excess, ZERO)
    return PayoutResult(
        amount=_cents(amount),
        eligible_total=_cents(eligible_total),
        removed_total=_cents(removed_total),
        capped_at_limit=eligible_total > limit,
        excess_applied=_cents(min(excess, capped)),
        removed_line_ids=removed,
    )


def _cents(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)
