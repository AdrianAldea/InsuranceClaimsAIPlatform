"""Which limit and which excess a payout uses. It depends on what happened to the car.

A claim is one incident, so it has one cover type, one limit and one excess:

=================  ======  ==========================================  ======================
Cover type         Clause  Limit                                       Excess
=================  ======  ==========================================  ======================
collision          4.1     cover limit in the schedule                 excess in the schedule
parked             4.2     cover limit                                 excess
weather            4.3     cover limit                                 excess
theft_of_parts     4.4     3,000 euro, or the cover limit if lower     excess
glass_repair       5.3     cover limit                                 none (2025: excess)
glass_replacement  5.3     cover limit                                 glass excess (2025: excess)
=================  ======  ==========================================  ======================

Every number comes from the policy service. The coverage agent only names the cover type, and
the person who decides can correct it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal, get_args

CoverType = Literal[
    "collision", "parked", "weather", "theft_of_parts", "glass_repair", "glass_replacement"
]
COVER_TYPES: tuple[CoverType, ...] = get_args(CoverType)

# The clause that grants each cover. The numbers are the same in both wordings.
COVER_CLAUSE: dict[CoverType, str] = {
    "collision": "4.1",
    "parked": "4.2",
    "weather": "4.3",
    "theft_of_parts": "4.4",
    "glass_repair": "5.3",
    "glass_replacement": "5.3",
}

# The cover types that fit what the intake agent read. It does not see the policy and does not
# decide about money, so it is a second, independent reading of what happened. "other", for
# example a breakdown, fits no cover.
COVER_FOR_INCIDENT: dict[str, frozenset[CoverType]] = {
    "collision": frozenset({"collision"}),
    "parked_damage": frozenset({"parked"}),
    "hail_storm_flood": frozenset({"weather"}),
    "theft": frozenset({"theft_of_parts"}),
    "glass": frozenset({"glass_repair", "glass_replacement"}),
    "other": frozenset(),
}

# "The excess applies to every glass claim" (5.3). Later wordings have the two glass rules.
ONE_EXCESS_FOR_GLASS = frozenset({"COMP-2025"})


@dataclass(frozen=True, slots=True)
class PayoutTerms:
    limit: Decimal
    excess: Decimal


def payout_terms(
    cover_type: str | None, wording_version: str | None, limits: Mapping[str, Any]
) -> PayoutTerms:
    """The limit and the excess for one claim.

    ``limits`` is the answer of the policy service's ``get_limits``. Without a cover type (an
    assessment saved before cover types existed) the normal limit and excess apply.
    """
    limit, excess = Decimal(limits["coverLimit"]), Decimal(limits["excess"])
    if cover_type == "theft_of_parts":
        limit = min(limit, Decimal(limits["theftOfPartsLimit"]))
    elif wording_version not in ONE_EXCESS_FOR_GLASS:
        if cover_type == "glass_repair":
            excess = Decimal("0.00")
        elif cover_type == "glass_replacement":
            excess = Decimal(limits["glassReplacementExcess"])
    return PayoutTerms(limit, excess)
