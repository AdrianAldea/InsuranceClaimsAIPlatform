"""Stands in for Docling in the end-to-end tests, which would need 5 GB of disk.

It speaks the one call that the worker makes (``POST /v1/convert/file``) and answers with the
text of the two sample scans, in Docling's format and at the places where
``data/samples/scans.py`` draws it. A file it does not know gets the estimate.

The real Docling is checked by ``claims_worker.eval_documents``.
"""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

SAMPLES = Path("/srv/samples")
REPORT = (SAMPLES / "ana-police-report-scan.pdf").read_bytes()
WIDTH, HEIGHT = 1240.0, 1754.0  # A4 at 150 dots per inch
LEFT, TABLE_TOP, ROW = 90, 292, 46

REPORT_LINES = [
    "Police report no. 4471/2026 - Bucharest, Sector 3",
    "Invented for a portfolio project.",
    "Date of report: 2026-11-15",
    "Reported by: Ana Marin",
    "Vehicle B 123 ANA was damaged while parked overnight on 2026-11-14.",
    "The other driver left the scene without giving their details.",
]
ESTIMATE_TABLE = [
    ("Line", "Description", "Net", "VAT"),
    ("L1", "Replace rear bumper", "661.16", "138.84"),
    ("L2", "Paint rear bumper", "495.87", "104.13"),
    ("L3", "Labour for bumper replacement", "165.29", "34.71"),
    ("L4", "Polish front left door", "198.35", "41.65"),
]


def box(left: float, top: float, right: float, bottom: float) -> dict[str, Any]:
    return {"l": left, "t": top, "r": right, "b": bottom, "coord_origin": "TOPLEFT"}


def text(line: str, top: float) -> dict[str, Any]:
    return {"text": line, "prov": [{"page_no": 1, "bbox": box(LEFT, top, 1000, top + 30)}]}


def report() -> dict[str, Any]:
    tops = [90, *(160 + 36 * number for number in range(len(REPORT_LINES) - 1))]
    lines = zip(REPORT_LINES, tops, strict=True)
    return {"texts": [text(line, top) for line, top in lines], "tables": []}


def estimate() -> dict[str, Any]:
    columns = [LEFT, 170, 830, 990, 1150]
    cells = [
        {
            "text": cell,
            "bbox": box(
                columns[column],
                TABLE_TOP + row * ROW,
                columns[column + 1],
                TABLE_TOP + (row + 1) * ROW,
            ),
            "start_row_offset_idx": row,
            "start_col_offset_idx": column,
        }
        for row, line in enumerate(ESTIMATE_TABLE)
        for column, cell in enumerate(line)
    ]
    bottom = TABLE_TOP + len(ESTIMATE_TABLE) * ROW
    place = {"page_no": 1, "bbox": box(LEFT, TABLE_TOP, 1150, bottom)}
    return {
        "texts": [
            text("Garage Auto Expert SRL - Repair estimate", 90),
            text("Vehicle: B 123 ANA", 196),
            text("Total 1520.67 319.33 1840.00", bottom + 30),
        ],
        "tables": [{"prov": [place], "data": {"table_cells": cells}}],
    }


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers["Content-Length"]))
        document = report() if REPORT in body else estimate()
        document["pages"] = {"1": {"page_no": 1, "size": {"width": WIDTH, "height": HEIGHT}}}
        answer = json.dumps({"status": "success", "document": {"json_content": document}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(answer)))
        self.end_headers()
        self.wfile.write(answer)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 5001), Handler).serve_forever()  # noqa: S104  in a container
