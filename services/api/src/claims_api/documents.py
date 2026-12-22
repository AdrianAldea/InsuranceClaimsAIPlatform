"""Reading uploaded PDFs: checks first, then text with pypdf, then estimate lines.

First release: *digital* PDFs only (text you can select). A scanned PDF has no text layer;
it is refused with a clear message. Docling reads scans later (Phase 3).

The repair estimate format is the invented garage's (see data/samples/): one line per row,
``L1  Replace rear bumper  661.16  138.84``, then ``Total  <net>  <vat>  <gross>``. The
total is checked against the lines, so a misread amount cannot slip through quietly.
"""

from __future__ import annotations

import hashlib
import io
import logging
import re
from dataclasses import dataclass
from decimal import Decimal

from pypdf import PdfReader

logger = logging.getLogger(__name__)

MAX_BYTES = 5 * 1024 * 1024
MAX_PAGES = 20
_LINE = re.compile(r"^(L\d{1,3})\s+(.+?)\s+(\d+\.\d{2})\s+(\d+\.\d{2})$")
_TOTAL = re.compile(r"^Total\s+(\d+\.\d{2})\s+(\d+\.\d{2})\s+(\d+\.\d{2})$")
_LOOKS_LIKE_LINE = re.compile(r"^L\d{1,3}\s")


class DocumentError(ValueError):
    """The file is not something we can read. The message is shown to the customer."""


@dataclass(frozen=True)
class PdfText:
    pages: int
    text: str
    sha256: str


@dataclass(frozen=True)
class ParsedLine:
    line_id: str
    description: str
    net: Decimal
    vat: Decimal


def read_pdf(content: bytes) -> PdfText:
    if len(content) > MAX_BYTES:
        raise DocumentError("the file is larger than 5 MB")
    # Check the bytes, not the file name or the browser's content type: both can lie.
    if not content.startswith(b"%PDF-"):
        raise DocumentError("only PDF files are accepted")
    try:
        pages, text = _extract_text(content)
    except DocumentError:
        raise
    except Exception as error:
        # A damaged file makes pypdf fail in many ways (PdfReadError, but also TypeError or
        # AssertionError). Whatever the reason, the file is the problem, not the server.
        logger.warning("pypdf could not read an upload: %r", error)
        raise DocumentError("the PDF could not be read") from error
    if not text.strip():
        raise DocumentError("no text found: scanned PDFs are not supported yet")
    return PdfText(pages, text, hashlib.sha256(content).hexdigest())


def _extract_text(content: bytes) -> tuple[int, str]:
    """The number of pages and the text of all of them."""
    reader = PdfReader(io.BytesIO(content))
    if reader.is_encrypted:
        raise DocumentError("password-protected PDFs are not accepted")
    pages = len(reader.pages)
    if pages > MAX_PAGES:
        raise DocumentError(f"the PDF has more than {MAX_PAGES} pages")
    text = "\n".join(page.extract_text() for page in reader.pages)
    # Some PDFs carry NUL characters; PostgreSQL text cannot store them.
    return pages, text.replace("\x00", "")


def parse_estimate(text: str) -> list[ParsedLine]:
    lines: list[ParsedLine] = []
    unreadable: list[str] = []
    total: tuple[Decimal, Decimal, Decimal] | None = None
    for raw in text.splitlines():
        row = " ".join(raw.split())  # PDF text often has odd spacing
        if match := _LINE.match(row):
            lines.append(ParsedLine(match[1], match[2], Decimal(match[3]), Decimal(match[4])))
        elif match := _TOTAL.match(row):
            total = (Decimal(match[1]), Decimal(match[2]), Decimal(match[3]))
        elif _LOOKS_LIKE_LINE.match(row):
            unreadable.append(row[:60])  # starts like a line, but the amounts don't parse
    if unreadable:
        # Never skip a line silently: a skipped line is money the customer doesn't get.
        raise DocumentError(f"these lines could not be read: {'; '.join(unreadable[:3])}")
    if not lines:
        raise DocumentError("no estimate lines found (expected rows like 'L1 ... 100.00 21.00')")
    if total is None:
        raise DocumentError("no 'Total net vat gross' line found, so the lines cannot be checked")
    ids = [line.line_id for line in lines]
    if len(ids) != len(set(ids)):
        raise DocumentError("an estimate line number appears twice")
    net = sum((line.net for line in lines), Decimal(0))
    vat = sum((line.vat for line in lines), Decimal(0))
    if (net, vat, net + vat) != total:
        raise DocumentError(
            f"the lines add up to {net} + {vat} = {net + vat}, "
            f"but the estimate's total says {total[2]}"
        )
    return lines
