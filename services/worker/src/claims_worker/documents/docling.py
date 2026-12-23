"""Reads scans with Docling: text recognition, and tables with their cells.

Docling runs in its own container (service ``docling`` in compose.yaml), started only with
``docker compose --profile scans up``: it needs about 5 GB of disk. It has no access to the
internet or to the database, which is a good place for a file from a stranger.

Its answer is a ``DoclingDocument``: texts and tables, each with a rectangle on a page. This
module turns that into the same rows that pdfplumber gives for a digital PDF.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from typing import Any, Protocol

import httpx2 as httpx

from claims_documents import Box, DocumentError, ReadText, TextRow
from claims_documents.storage import SUFFIXES
from claims_worker.settings import WorkerSettings

log = logging.getLogger(__name__)

# Only what we need: recognised text and tables as JSON, no pictures.
OPTIONS = {
    "to_formats": "json",
    "do_ocr": "true",
    "force_ocr": "true",
    "do_table_structure": "true",
    "table_mode": "accurate",
    "include_images": "false",
    "image_export_mode": "placeholder",
}


class ScanReaderUnavailable(RuntimeError):
    """Docling is not running. The job is tried again, then a person can run it again."""


class ScanReader(Protocol):
    """Like an ``IScanReader`` in .NET: tests pass one that returns prepared text."""

    def read(self, content: bytes, content_type: str) -> ReadText: ...


class DoclingReader:
    def __init__(self, url: str, timeout_seconds: float) -> None:
        self.url = url.rstrip("/")
        self.timeout = timeout_seconds

    def read(self, content: bytes, content_type: str) -> ReadText:
        # A neutral name: the customer's file name is nobody else's business.
        file = (f"document.{SUFFIXES[content_type]}", content, content_type)
        try:
            response = httpx.post(
                f"{self.url}/v1/convert/file",
                files={"files": file},
                data=OPTIONS,
                timeout=self.timeout,
            )
            response.raise_for_status()
        except (httpx.ConnectError, httpx.ConnectTimeout) as error:
            raise ScanReaderUnavailable(
                "the scan reader (Docling) is not running. "
                "Start it with: docker compose --profile scans up -d"
            ) from error
        except httpx.HTTPError as error:  # it runs, but not with this file
            log.warning("Docling could not read a file: %r", error)
            raise DocumentError("the scan could not be read") from error
        answer = response.json()
        document = (answer.get("document") or {}).get("json_content")
        if answer.get("status") not in ("success", "partial_success") or not document:
            raise DocumentError("the scan could not be read")
        return as_read_text(document)


def get_scan_reader(settings: WorkerSettings) -> DoclingReader | None:
    """None when ``DOCLING_URL`` is empty: then scans are not read."""
    if not settings.docling_url:
        return None
    return DoclingReader(settings.docling_url, settings.docling_timeout_seconds)


def as_read_text(document: dict[str, Any]) -> ReadText:
    """The rows of a DoclingDocument, from top to bottom."""
    pages = {int(number): page["size"] for number, page in document.get("pages", {}).items()}
    rows = [*_text_rows(document, pages), *_table_rows(document, pages)]
    rows.sort(key=lambda row: (row.page, row.box.y0, row.box.x0))
    return ReadText(pages=max(pages, default=1), rows=tuple(rows))


def _text_rows(document: dict[str, Any], pages: dict[int, Any]) -> Iterator[TextRow]:
    for item in document.get("texts", []):
        text = " ".join(str(item.get("text", "")).split())
        if text and item.get("prov"):
            place = item["prov"][0]
            yield TextRow(place["page_no"], text, _box(place["bbox"], pages[place["page_no"]]))


def _table_rows(document: dict[str, Any], pages: dict[int, Any]) -> Iterator[TextRow]:
    """One row of text per row of the table: ``L1 Replace rear bumper 661.16 138.84``."""
    for table in document.get("tables", []):
        if not table.get("prov"):
            continue
        place = table["prov"][0]
        size = pages[place["page_no"]]
        cells: dict[int, list[dict[str, Any]]] = {}
        for cell in table["data"]["table_cells"]:
            if cell["text"].strip():
                cells.setdefault(cell["start_row_offset_idx"], []).append(cell)
        for _, row in sorted(cells.items()):
            row.sort(key=lambda cell: cell["start_col_offset_idx"])
            boxes = [_box(cell["bbox"], size) for cell in row if cell.get("bbox")]
            box = Box.around(boxes) if boxes else _box(place["bbox"], size)
            yield TextRow(place["page_no"], " ".join(cell["text"].strip() for cell in row), box)


def _box(bbox: dict[str, Any], size: dict[str, float]) -> Box:
    """Docling counts from the bottom of the page for some items and from the top for others."""
    top, bottom = bbox["t"], bbox["b"]
    if bbox.get("coord_origin") == "BOTTOMLEFT":
        top, bottom = size["height"] - top, size["height"] - bottom
    return Box.on_page(bbox["l"], top, bbox["r"], bottom, size["width"], size["height"])
