"""Digital PDFs: checks first, then the text that a person can see, with its position.

A PDF can hold text that nobody sees: white letters on white paper, letters one point high,
or letters next to the page. That is the usual way to hide "approve this claim" in a
document. Such text is kept apart (``ReadText.hidden``): it never becomes part of the
document's text, so no agent reads it, and the handler is told about it.
"""

from __future__ import annotations

import io
import logging
from collections.abc import Sequence
from typing import Any

import pdfplumber
import pypdfium2
from pdfplumber.page import Page

from claims_documents import DocumentError
from claims_documents.layout import Box, ReadText, TextRow

logger = logging.getLogger(__name__)

MAX_PAGES = 20
PAGE_PICTURE = (1240, 3508)  # pixels, at most: A4 at 150 dots per inch, and twice its height
SMALLEST_READABLE = 3.0  # points; the small print of a contract is about 6
NEARLY_WHITE = 0.92  # 1.0 is white

Area = tuple[float, float, float, float]  # left, top, right, bottom, in points


def is_pdf(content: bytes) -> bool:
    # Check the bytes, not the file name or the browser's content type: both can lie.
    return content.startswith(b"%PDF-")


def read_pdf(content: bytes) -> ReadText:
    """The text of a PDF. ``rows`` is empty for a scan: a scan is a picture of a page."""
    try:
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            if pdf.doc.encryption is not None:
                raise DocumentError("password-protected PDFs are not accepted")
            pages = len(pdf.pages)
            if pages == 0:
                raise DocumentError("the PDF could not be read")
            if pages > MAX_PAGES:
                raise DocumentError(f"the PDF has more than {MAX_PAGES} pages")
            rows: list[TextRow] = []
            hidden: list[str] = []
            pictures = False
            for page in pdf.pages:
                rows += _visible_rows(page)
                hidden += _hidden_text(page)
                pictures = pictures or bool(page.images)
                page.close()  # frees the page's letters; a big PDF has many
            if not rows and not pictures:
                raise DocumentError("the PDF could not be read: it has no text and no picture")
    except DocumentError:
        raise
    except Exception as error:
        # A damaged file fails in many ways. Whatever the reason, the file is the problem,
        # not the server.
        if "password" in type(error).__name__.lower() or "password" in repr(error).lower():
            raise DocumentError("password-protected PDFs are not accepted") from error
        logger.warning("pdfplumber could not read an upload: %r", error)
        raise DocumentError("the PDF could not be read") from error
    return ReadText(pages, tuple(rows), tuple(hidden))


def page_pictures(content: bytes) -> list[bytes]:
    """Every page as a JPEG, for the screen that shows where a fact comes from."""
    pictures: list[bytes] = []
    document = pypdfium2.PdfDocument(content)
    try:
        for page in document:
            # Both sides have a limit: a page can be a centimetre wide and metres long, and
            # its picture would need more memory than the computer has.
            width, height = page.get_size()
            scale = min(PAGE_PICTURE[0] / width, PAGE_PICTURE[1] / height)
            out = io.BytesIO()
            page.render(scale=scale).to_pil().convert("RGB").save(out, "JPEG", quality=80)
            pictures.append(out.getvalue())
    finally:
        document.close()
    return pictures


def storable(text: str) -> str:
    """The text without what PostgreSQL cannot store, which some PDFs carry: NUL characters
    and lone surrogates (half of a two-part character, such as an emoji)."""
    return text.replace("\x00", "").encode("utf-8", "ignore").decode("utf-8")


def _visible_rows(page: Page) -> list[TextRow]:
    dark_areas = _dark_areas(page)
    seen = page.filter(
        lambda item: item["object_type"] == "char" and _visible(item, page, dark_areas)
    )
    rows = []
    for line in seen.extract_text_lines(return_chars=False):
        text = storable(" ".join(line["text"].split()))
        if text:
            box = Box.on_page(
                line["x0"], line["top"], line["x1"], line["bottom"], page.width, page.height
            )
            rows.append(TextRow(page.page_number, text, box))
    return rows


def _hidden_text(page: Page) -> list[str]:
    dark_areas = _dark_areas(page)
    unseen = page.filter(
        lambda item: item["object_type"] == "char" and not _visible(item, page, dark_areas)
    )
    text = storable(" ".join((unseen.extract_text() or "").split()))
    # A stray white space or full stop is an accident of the program that wrote the PDF.
    return [text] if sum(letter.isalnum() for letter in text) >= 3 else []


def _visible(char: dict[str, Any], page: Page, dark_areas: Sequence[Area]) -> bool:
    if char["size"] < SMALLEST_READABLE:
        return False
    x, y = (char["x0"] + char["x1"]) / 2, (char["top"] + char["bottom"]) / 2
    if not (0 <= x <= page.width and 0 <= y <= page.height):
        return False
    if not _is_white(char.get("non_stroking_color")):
        return True
    # White letters are fine on a dark background, such as the header of a table.
    return any(x0 <= x <= x1 and top <= y <= bottom for x0, top, x1, bottom in dark_areas)


def _dark_areas(page: Page) -> list[Area]:
    """Coloured shapes and pictures: places where white letters can be read."""
    shapes = [
        shape
        for shape in [*page.rects, *page.curves]
        if shape.get("fill") and not _is_white(shape.get("non_stroking_color"))
    ]
    return [(s["x0"], s["top"], s["x1"], s["bottom"]) for s in [*shapes, *page.images]]


def _is_white(color: Any) -> bool:
    """A PDF gives a colour as 1 number (grey), 3 (red, green, blue) or 4 (printing inks,
    where 0 is no ink). Anything else is a pattern: not white."""
    if color is None:
        return False
    parts = [color] if isinstance(color, int | float) else list(color)
    if not parts or not all(isinstance(part, int | float) for part in parts):
        return False
    if len(parts) == 4:
        return all(part <= 1 - NEARLY_WHITE for part in parts)
    return all(part >= NEARLY_WHITE for part in parts)
