"""Text with its place on the page: what makes "show me where this comes from" possible.

pdfplumber (digital PDFs) and Docling (scans) both become a list of ``TextRow``. The rest
of the platform does not know which of the two read the file.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Box:
    """A rectangle on a page, as fractions of its width and height, from the top left.
    Fractions fit any size of the page's picture, so the screen needs no conversion."""

    x0: float
    y0: float
    x1: float
    y1: float

    @classmethod
    def on_page(
        cls, x0: float, y0: float, x1: float, y1: float, width: float, height: float
    ) -> Box:
        def part(value: float, whole: float) -> float:
            return round(min(max(value / whole, 0.0), 1.0), 4)

        return cls(part(x0, width), part(y0, height), part(x1, width), part(y1, height))

    @classmethod
    def around(cls, boxes: Iterable[Box]) -> Box:
        """The smallest box with all of ``boxes`` in it."""
        every = list(boxes)
        return cls(
            min(b.x0 for b in every),
            min(b.y0 for b in every),
            max(b.x1 for b in every),
            max(b.y1 for b in every),
        )

    def as_list(self) -> list[float]:
        return [self.x0, self.y0, self.x1, self.y1]


@dataclass(frozen=True, slots=True)
class TextRow:
    page: int  # the first page is 1
    text: str
    box: Box


@dataclass(frozen=True, slots=True)
class Source:
    """Where something was read: a page of the file and the place on it."""

    page: int
    box: Box


@dataclass(frozen=True, slots=True)
class ReadText:
    """What was read from one file."""

    pages: int
    rows: tuple[TextRow, ...]
    hidden: tuple[str, ...] = ()  # text that is in the file but that nobody can see

    @property
    def text(self) -> str:
        return "\n".join(row.text for row in self.rows)

    def find(self, quote: str) -> Source | None:
        """Where ``quote`` stands, or None when it is not in the text word for word. Capitals
        and spaces do not count, and a quote may run over several rows of one page."""
        wanted = _plain(quote)
        if not wanted:
            return None
        for page in range(1, self.pages + 1):
            rows = [row for row in self.rows if row.page == page]
            found = _rows_with(rows, wanted)
            if found:
                return Source(page, Box.around(row.box for row in found))
        return None


def _rows_with(rows: Sequence[TextRow], wanted: str) -> list[TextRow]:
    joined, ends = "", []
    for row in rows:
        joined += _plain(row.text) + " "
        ends.append(len(joined))
    start = joined.find(wanted)
    if start < 0:
        return []
    end = start + len(wanted)
    starts = [0, *ends[:-1]]
    return [
        row
        for row, first, last in zip(rows, starts, ends, strict=True)
        if first < end and start < last
    ]


def _plain(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()
