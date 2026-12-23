"""A paragraph of a scan becomes lines, so that a fact is marked where it stands."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from claims_documents import Box, ReadText, TextRow
from claims_documents.pdf import page_pictures
from claims_documents.scan_lines import split_into_lines

SCAN = Path(__file__).resolve().parents[3] / "data" / "samples" / "ana-police-report-scan.pdf"
REPORT = [  # the text of the sample scan, see data/samples/make_samples.py
    "Police report no. 4471/2026 - Bucharest, Sector 3",
    "Invented for a portfolio project.",
    "Date of report: 2026-11-15",
    "Reported by: Ana Marin",
    "Vehicle B 123 ANA was damaged while parked overnight on 2026-11-14.",
    "The other driver left the scene without giving their details.",
]
WHOLE = Box(0.05, 0.05, 0.7, 0.2)  # around all of it, as Docling answers


@pytest.fixture(scope="module")
def report() -> ReadText:
    paragraph = TextRow(1, " ".join(REPORT), WHOLE)
    return split_into_lines(ReadText(1, (paragraph,)), page_pictures(SCAN.read_bytes()))


def test_the_sample_scan_gets_its_lines_back(report: ReadText) -> None:
    assert len(report.rows) == len(REPORT)
    assert " ".join(row.text for row in report.rows) == " ".join(REPORT)  # no word is lost
    heights = [row.box.y1 - row.box.y0 for row in report.rows]
    assert max(heights) < 0.025  # one line; the paragraph was 0.15


@pytest.mark.parametrize("line", REPORT)
def test_the_mark_is_around_the_line_that_says_it(report: ReadText, line: str) -> None:
    source = report.find(line)
    assert source is not None
    middle = [0.063, 0.101, 0.122, 0.142, 0.162, 0.183][REPORT.index(line)]  # seen on the page
    assert source.box.y0 < middle < source.box.y1
    assert source.box.y1 - source.box.y0 < 0.045  # two lines at most


def page(*lines: str) -> bytes:
    image = Image.new("L", (800, 400), 255)
    draw = ImageDraw.Draw(image)
    for number, line in enumerate(lines):
        draw.text((40, 40 + 50 * number), line, font=ImageFont.load_default(24), fill=0)
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


@pytest.mark.parametrize(
    ("picture", "text"),
    [
        (page("One line only"), "One line only"),
        (page(), "An empty page"),
        (page("Two lines", "in the picture"), "one-word"),
    ],
    ids=["one line", "no ink", "fewer words than lines"],
)
def test_the_paragraph_is_kept_when_there_is_nothing_to_split(picture: bytes, text: str) -> None:
    read = ReadText(1, (TextRow(1, text, Box(0, 0, 1, 1)),))
    assert split_into_lines(read, [picture]) == read


def test_a_row_without_a_picture_or_a_size_is_kept() -> None:
    read = ReadText(2, (TextRow(2, "a b", WHOLE), TextRow(1, "a b", Box(0.5, 0.5, 0.5, 0.5))))
    assert split_into_lines(read, [page("a", "b")]) == read
