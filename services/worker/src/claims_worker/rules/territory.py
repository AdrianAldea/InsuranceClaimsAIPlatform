"""Where the policy pays: the countries of the European Union and the European Economic Area.

Clause 2.2 of both wordings names the area, not the countries. A small model got it wrong:
it called Switzerland part of the EEA. So the intake agent only reads *which* country a claim
is about, and this list decides whether the policy covers it.

The agent gives the country's English name, not its two-letter code: the same model wrote SR
(Suriname) for Serbia.
"""

from __future__ import annotations

import re

TERRITORY_CLAUSE = "2.2"

# On 23 December 2026: https://european-union.europa.eu/principles-countries-history
EU = frozenset(
    {
        "austria", "belgium", "bulgaria", "croatia", "cyprus", "czechia", "denmark", "estonia",
        "finland", "france", "germany", "greece", "hungary", "ireland", "italy", "latvia",
        "lithuania", "luxembourg", "malta", "netherlands", "poland", "portugal", "romania",
        "slovakia", "slovenia", "spain", "sweden",
    }
)  # fmt: skip
# In the European Economic Area, not in the European Union. Switzerland is in neither.
EEA_ONLY = frozenset({"iceland", "liechtenstein", "norway"})
OTHER_NAMES = {"czech republic": "czechia", "holland": "netherlands"}
# What a model writes when it should have left the field empty.
NOT_STATED = frozenset({"", "null", "none", "unknown", "n/a", "not stated"})


def named_country(country: str | None, place: str, words: str) -> str | None:
    """``country``, when the customer's ``words`` name it or a place in it; otherwise None.

    "The car was parked outside my block" names no place, and still the model once answered
    "United Kingdom". Ana's claim was then refused, because that is outside the territory.
    One of these must stand in the text: the country or a word like it ("Turkish"), or a name
    from ``place``. A name is a word that the customer wrote with a capital letter inside a
    sentence, or that the model wrote so after another word ("near Zurich").
    """
    if country is None or in_territory(country) is None:
        return None
    text = words.lower()
    name = country.strip().lower().removeprefix("the ")
    if name in text or re.search(rf"\b{re.escape(name[:4].capitalize())}", words):
        return country
    names = set(re.findall(r"(?<=[^.!?\s]\s)[^\W\d_a-z]\w{2,}", words))
    parts = re.findall(r"[^\W\d_]\w{2,}", place)
    for number, part in enumerate(parts):
        if part in names or (number > 0 and part[0].isupper() and part.lower() in text):
            return country
    return None


def in_territory(country: str | None) -> bool | None:
    """Whether the policy covers an incident in ``country`` (its English name).

    ``None``: the country is not known, for example because the customer did not name a
    place. Most customers don't, so an unknown country is not a problem in itself. A name
    that is not on the list counts as outside; the person who decides sees the name.
    """
    name = (country or "").strip().lower().removeprefix("the ")
    if name in NOT_STATED:
        return None
    return OTHER_NAMES.get(name, name) in EU | EEA_ONLY
