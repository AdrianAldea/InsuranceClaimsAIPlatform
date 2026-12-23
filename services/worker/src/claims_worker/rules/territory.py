"""Where the policy pays: the countries of the European Union and the European Economic Area.

Clause 2.2 of both wordings names the area, not the countries. A small model got it wrong:
it called Switzerland part of the EEA. So the intake agent only reads *which* country a claim
is about, and this list decides whether the policy covers it.
"""

from __future__ import annotations

TERRITORY_CLAUSE = "2.2"

# ISO 3166-1 codes, on 23 December 2026: https://european-union.europa.eu/principles-countries-history
EU = frozenset(
    "AT BE BG HR CY CZ DK EE FI FR DE GR HU IE IT LV LT LU MT NL PL PT RO SK SI ES SE".split()
)
# In the European Economic Area, not in the European Union. Switzerland is in neither.
EEA_ONLY = frozenset({"IS", "LI", "NO"})


def in_territory(country: str | None) -> bool | None:
    """Whether the policy covers an incident in ``country`` (a two-letter code).

    ``None``: the country is not known, for example because the customer did not name a
    place. Most customers don't, so an unknown country is not a problem in itself.
    """
    if country is None or len(country) != 2 or not country.isalpha():
        return None
    return country.upper() in EU | EEA_ONLY
