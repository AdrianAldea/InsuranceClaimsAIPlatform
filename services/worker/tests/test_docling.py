"""The answer of Docling turned into rows, and what happens when it does not answer."""

from __future__ import annotations

from typing import Any

import httpx2 as httpx
import pytest

from claims_documents import DocumentError
from claims_documents.estimate import parse_estimate
from claims_worker.documents.docling import DoclingReader, ScanReaderUnavailable, as_read_text


def cell(row: int, column: int, text: str, left: float, top: float) -> dict[str, Any]:
    box = {"l": left, "t": top, "r": left + 90, "b": top + 20, "coord_origin": "TOPLEFT"}
    return {"text": text, "bbox": box, "start_row_offset_idx": row, "start_col_offset_idx": column}


# The parts of a DoclingDocument that we use, on a page of 1000 x 1000 points. Docling counts
# from the bottom of the page for texts and tables, and from the top for the cells.
DOCUMENT: dict[str, Any] = {
    "pages": {"1": {"page_no": 1, "size": {"width": 1000.0, "height": 1000.0}}},
    "texts": [
        {
            "text": "Total 661.16 138.84\n 800.00",
            "prov": [{"page_no": 1, "bbox": {"l": 100, "t": 500, "r": 400, "b": 480,
                                             "coord_origin": "BOTTOMLEFT"}}],
        },
        {
            "text": "Garage Auto Expert",
            "prov": [{"page_no": 1, "bbox": {"l": 100, "t": 950, "r": 400, "b": 930,
                                             "coord_origin": "BOTTOMLEFT"}}],
        },
        {"text": "no place on the page", "prov": []},
    ],
    "tables": [
        {
            "prov": [{"page_no": 1, "bbox": {"l": 100, "t": 800, "r": 900, "b": 700,
                                             "coord_origin": "BOTTOMLEFT"}}],
            "data": {
                "table_cells": [
                    cell(0, 0, "Line", 100, 200), cell(0, 1, "Description", 200, 200),
                    cell(1, 3, "138.84", 800, 230), cell(1, 0, "L1", 100, 230),
                    cell(1, 1, "Replace rear bumper", 200, 230), cell(1, 2, "661.16", 600, 230),
                    cell(1, 4, " ", 900, 230),
                ]
            },
        }
    ],
}  # fmt: skip


def test_texts_and_tables_become_rows_from_top_to_bottom() -> None:
    read = as_read_text(DOCUMENT)
    assert [row.text for row in read.rows] == [
        "Garage Auto Expert",
        "Line Description",
        "L1 Replace rear bumper 661.16 138.84",
        "Total 661.16 138.84 800.00",
    ]
    assert read.rows[0].box.as_list() == [0.1, 0.05, 0.4, 0.07]
    assert read.rows[2].box.as_list() == [0.1, 0.23, 0.89, 0.25]
    [line] = parse_estimate(read.rows)
    assert (line.line.description, line.source.page) == ("Replace rear bumper", 1)


def answering(monkeypatch: pytest.MonkeyPatch, answer: Any) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    def post(url: str, **kwargs: Any) -> httpx.Response:
        calls.append({"url": url, **kwargs})
        if isinstance(answer, Exception):
            raise answer
        code, body = answer
        return httpx.Response(code, json=body, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    return calls


def test_a_scan_is_sent_without_the_customers_file_name(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = answering(
        monkeypatch, (200, {"status": "success", "document": {"json_content": DOCUMENT}})
    )
    read = DoclingReader("http://docling:5001/", 300).read(b"%PDF", "application/pdf")
    assert len(read.rows) == 4
    assert calls[0]["url"] == "http://docling:5001/v1/convert/file"
    assert calls[0]["files"]["files"][0] == "document.pdf"
    assert calls[0]["data"]["to_formats"] == "json"


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (httpx.ConnectError("refused"), ScanReaderUnavailable),
        (httpx.ReadTimeout("slow"), DocumentError),
        ((500, {"detail": "crash"}), DocumentError),
        ((504, {"detail": "too long"}), DocumentError),
        ((200, {"status": "failure", "document": {}}), DocumentError),
    ],
    ids=["not running", "too slow", "crash", "its own time limit", "failure"],
)
def test_only_a_reader_that_does_not_run_is_worth_waiting_for(
    monkeypatch: pytest.MonkeyPatch, answer: Any, expected: type[Exception]
) -> None:
    answering(monkeypatch, answer)
    with pytest.raises(expected):
        DoclingReader("http://docling:5001", 300).read(b"%PDF", "application/pdf")
