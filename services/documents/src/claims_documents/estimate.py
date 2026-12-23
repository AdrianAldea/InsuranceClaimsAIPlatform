"""The lines of a repair estimate, from rows of text.

The format is the invented garage's (see data/samples/): one line per row,
``L1  Replace rear bumper  661.16  138.84``, then ``Total  <net>  <vat>  <gross>``. The
total is checked against the lines, so a misread amount cannot slip through quietly: that
matters most for a scan, where a 6 can be read as an 8. The lines then follow the same
rules as lines typed in on the screen (``EstimateLineIn``).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated

from pydantic import AfterValidator, BaseModel, Field, TypeAdapter, ValidationError, model_validator

from claims_documents import DocumentError
from claims_documents.layout import Source, TextRow

MAX_TOTAL = Decimal("9999999999.99")  # the most that numeric(12, 2) can hold

Amount = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]


def no_nul(value: str) -> str:
    """PostgreSQL text cannot hold the NUL character; refuse it with a 422, not a 500."""
    if "\x00" in value:
        raise ValueError("text must not contain NUL characters")
    return value


class EstimateLineIn(BaseModel):
    """One line of a repair estimate, typed in or read from a file."""

    line_id: str = Field(pattern=r"^L[0-9]{1,3}$", examples=["L1"])
    description: Annotated[str, AfterValidator(no_nul)] = Field(min_length=2, max_length=500)
    net: Amount
    vat: Amount = Decimal("0")
    betterment: Amount = Decimal("0")

    @model_validator(mode="after")
    def betterment_within_net(self) -> EstimateLineIn:
        # Betterment is the part of the net amount the customer pays; it cannot exceed it.
        if self.betterment > self.net:
            raise ValueError("betterment cannot be more than the net amount")
        return self


def _unique_line_ids(value: list[EstimateLineIn]) -> list[EstimateLineIn]:
    ids = [line.line_id for line in value]
    if len(ids) != len(set(ids)):
        raise ValueError("estimate line ids must be unique")
    return value


EstimateIn = Annotated[
    list[EstimateLineIn],
    Field(default_factory=list, max_length=200),
    AfterValidator(_unique_line_ids),
]


@dataclass(frozen=True, slots=True)
class EstimateLineRead:
    """A line and the row of the file it was read from."""

    line: EstimateLineIn
    source: Source


@dataclass(frozen=True, slots=True)
class Fact:
    """Something a document says, with the words it says it in."""

    name: str
    value: str
    quote: str
    source: Source


_ESTIMATE: TypeAdapter[list[EstimateLineIn]] = TypeAdapter(EstimateIn)
_AMOUNT = r"\d+\.\d{2}"
_LINE = re.compile(
    rf"^(?P<line_id>L\d{{1,3}})\s+(?P<description>.+?)\s+(?P<net>{_AMOUNT})\s+(?P<vat>{_AMOUNT})$"
)
_TOTAL = re.compile(rf"^Total\s+({_AMOUNT})\s+({_AMOUNT})\s+({_AMOUNT})$")
_LOOKS_LIKE_LINE = re.compile(r"^L\d{1,3}\s")
_FACTS = {
    "vehicle_registration": re.compile(r"\bVehicle:\s*([A-Z]{1,2} ?\d{2,3} ?[A-Z]{3})\b"),
    "estimate_date": re.compile(r"\bDate:\s*(\d{4}-\d{2}-\d{2})\b"),
}


def parse_estimate(rows: Sequence[TextRow]) -> list[EstimateLineRead]:
    """The estimate's lines, or a ``DocumentError`` that says what is wrong with them."""
    found: list[tuple[dict[str, str], Source]] = []
    unreadable: list[str] = []
    total: tuple[Decimal, Decimal, Decimal] | None = None
    for row in rows:
        text = " ".join(row.text.split())  # PDF text often has odd spacing
        if match := _LINE.match(text):
            found.append((match.groupdict(), Source(row.page, row.box)))
        elif match := _TOTAL.match(text):
            total = (Decimal(match[1]), Decimal(match[2]), Decimal(match[3]))
        elif _LOOKS_LIKE_LINE.match(text):
            unreadable.append(text[:60])  # starts like a line, but the amounts don't parse
    if unreadable:
        # Never skip a line silently: a skipped line is money the customer doesn't get.
        raise DocumentError(f"these lines could not be read: {'; '.join(unreadable[:3])}")
    if not found:
        raise DocumentError("no estimate lines found (expected rows like 'L1 ... 100.00 21.00')")
    if total is None:
        raise DocumentError("no 'Total net vat gross' line found, so the lines cannot be checked")
    fields = [line for line, _ in found]
    ids = [line["line_id"] for line in fields]
    if len(ids) != len(set(ids)):
        raise DocumentError("an estimate line number appears twice")
    lines = _check_rules(fields)
    net = sum((line.net for line in lines), Decimal(0))
    vat = sum((line.vat for line in lines), Decimal(0))
    if (net, vat, net + vat) != total:
        raise DocumentError(
            f"the lines add up to {net} + {vat} = {net + vat}, "
            f"but the estimate's total says {total[2]}"
        )
    if total[2] > MAX_TOTAL:
        raise DocumentError(f"the estimate's total is too high: {total[2]}")
    return [EstimateLineRead(line, source) for line, (_, source) in zip(lines, found, strict=True)]


def estimate_facts(rows: Sequence[TextRow]) -> list[Fact]:
    """The car and the date at the top of an estimate. Fixed labels, so no model is needed."""
    facts = []
    for name, pattern in _FACTS.items():
        for row in rows:
            if match := pattern.search(row.text):
                facts.append(Fact(name, match[1], match[0], Source(row.page, row.box)))
                break
    return facts


def _check_rules(fields: list[dict[str, str]]) -> list[EstimateLineIn]:
    """The rows as estimate lines, or the first rule that they break."""
    try:
        return _ESTIMATE.validate_python(fields)
    except ValidationError as error:
        first = error.errors()[0]
        where = "the estimate"
        if first["loc"]:  # (row number, field), or empty when the whole list is the problem
            row, *field = first["loc"]
            where = ", ".join([f"line {fields[int(row)]['line_id']}", *map(str, field)])
        raise DocumentError(f"{where}: {first['msg']}") from error
