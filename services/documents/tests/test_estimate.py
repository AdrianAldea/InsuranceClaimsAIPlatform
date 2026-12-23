"""Estimate lines from rows of text: what is accepted, and where each line stands."""

from __future__ import annotations

import pytest

from claims_documents import Box, DocumentError, TextRow
from claims_documents.estimate import estimate_facts, parse_estimate

PAGE = Box(0, 0, 1, 1)


def rows(*texts: str) -> list[TextRow]:
    return [TextRow(1, text, Box(0.1, i / 10, 0.9, i / 10 + 0.05)) for i, text in enumerate(texts)]


def test_each_line_knows_its_row() -> None:
    lines = parse_estimate(
        rows("Garage", "L1  Replace  bumper 100.00 21.00", "L2 Paint 50.00 10.50",
             "Total 150.00 31.50 181.50")
    )  # fmt: skip
    assert [(r.line.line_id, r.line.description) for r in lines] == [
        ("L1", "Replace bumper"),
        ("L2", "Paint"),
    ]
    assert [r.source.box.y0 for r in lines] == [0.1, 0.2]


@pytest.mark.parametrize(
    ("line", "reason"),
    [
        # What a scan reader gets wrong: the total then no longer fits.
        ("L1 Replace bumper 180.00 21.00", "the estimate's total says 121.00"),
        ("L1 Replace bumper 1OO.00 21.00", "could not be read: L1 Replace bumper"),
        (f"L1 {'x' * 501} 100.00 21.00", "line L1, description"),
    ],
    ids=["wrong digit", "letter in an amount", "long text"],
)
def test_a_misread_line_is_never_accepted(line: str, reason: str) -> None:
    with pytest.raises(DocumentError, match=reason):
        parse_estimate(rows(line, "Total 100.00 21.00 121.00"))


def test_the_car_and_the_date_are_facts_with_a_quote() -> None:
    facts = estimate_facts(rows("Garage", "Vehicle: B 123 ANA   Date: 2026-11-16"))
    assert [(f.name, f.value, f.quote) for f in facts] == [
        ("vehicle_registration", "B 123 ANA", "Vehicle: B 123 ANA"),
        ("estimate_date", "2026-11-16", "Date: 2026-11-16"),
    ]
