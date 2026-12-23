"""Cuts the paragraphs of a scan into lines, so that a fact is marked on its own line.

Docling returns a paragraph as one text with one rectangle. For the sample police report that
is the whole page, and a mark around the whole page shows the handler nothing. The lines can
be seen in the picture of the page: rows of pixels with ink, and white rows between them.

Which words stand on which line follows from the size of the lines: how many letters fit in a
line is its length divided by the height of its letters. That can be wrong by a word at the end
of a line. ``ReadText.find`` then marks both lines, so the right one is still in the mark.
"""

from __future__ import annotations

import io
import statistics
from collections.abc import Sequence
from dataclasses import replace

from PIL import Image, ImageOps

from claims_documents.layout import Box, ReadText, TextRow

DARKER = 0.5  # ink: darker than half way between the paper and the darkest letters
INK_IN_ROW = 0.01  # a row of pixels belongs to a line when 1% of it is ink
MARGIN = 3  # pixels around a line
PIECE = 60  # pixels: two or three letters

Rows = tuple[int, int]  # first and last row of pixels


def split_into_lines(read: ReadText, pictures: Sequence[bytes]) -> ReadText:
    """The same text with a row per line. ``pictures`` are the pages, the first one first."""
    pages = [ImageOps.autocontrast(Image.open(io.BytesIO(p)).convert("L")) for p in pictures]
    rows: list[TextRow] = []
    for row in read.rows:
        rows += _lines(row, pages[row.page - 1]) if row.page <= len(pages) else [row]
    return replace(read, rows=tuple(rows))


def _lines(row: TextRow, page: Image.Image) -> list[TextRow]:
    left, top = int(row.box.x0 * page.width), int(row.box.y0 * page.height)
    right, bottom = round(row.box.x1 * page.width), round(row.box.y1 * page.height)
    if right - left < 2 or bottom - top < 2:
        return [row]
    ink = page.crop((left, top, right, bottom)).point(lambda p: 255 if p < 255 * DARKER else 0)
    bands = _bands(ink)
    lines = [ink.crop((0, first, ink.width, last)) for first, last in bands]
    places = [
        (ends[0] + left, first + top, ends[2] + left, last + top)
        for line, (first, last) in zip(lines, bands, strict=True)
        if (ends := line.getbbox())
    ]
    texts = _share_out(row.text, [_letters_that_fit(line) for line in lines])
    if len(places) < 2 or not all(texts):
        return [row]  # one line, or a picture that we do not understand: keep the paragraph
    return [
        TextRow(
            row.page,
            text,
            Box.on_page(
                x0 - MARGIN, y0 - MARGIN, x1 + MARGIN, y1 + MARGIN, page.width, page.height
            ),
        )
        for text, (x0, y0, x1, y1) in zip(texts, places, strict=True)
    ]


def _bands(ink: Image.Image) -> list[Rows]:
    """The groups of rows with ink. Specks and the dots of an "i" are too low to be a line."""
    # Every row of pixels becomes one pixel: the share of ink in it.
    shares = ink.resize((1, ink.height), Image.Resampling.BOX).tobytes()
    bands: list[Rows] = []
    start = None
    for number, share in enumerate([*shares, 0]):
        has_ink = share > 255 * INK_IN_ROW
        if has_ink and start is None:
            start = number
        elif not has_ink and start is not None:
            bands.append((start, number))
            start = None
    highest = max((last - first for first, last in bands), default=0)
    return [(first, last) for first, last in bands if last - first >= highest / 2]


def _letters_that_fit(line: Image.Image) -> float:
    """The length of a line in letter heights. A page in a scanner is always a little turned,
    which makes a long line higher, so the height is measured in short pieces."""
    left, _, right, _ = line.getbbox() or (0, 0, 0, 0)
    pieces = [
        line.crop((x, 0, min(x + PIECE, right), line.height)).getbbox()
        for x in range(left, right, PIECE)
    ]
    heights = [box[3] - box[1] for box in pieces if box]
    return (right - left) / statistics.median(heights) if heights else 0


def _share_out(text: str, sizes: Sequence[float]) -> list[str]:
    """Cut the text at the spaces nearest to where each line should end."""
    spaces = [place for place, letter in enumerate(text) if letter == " "]
    parts, start, size_so_far = [], 0, 0.0
    for size in sizes[:-1]:
        size_so_far += size
        wanted = len(text) * size_so_far / sum(sizes)
        end = min((s for s in spaces if s > start), key=lambda s: abs(s - wanted), default=start)
        parts.append(text[start:end].strip())
        start = end
    return [*parts, text[start:].strip()]
