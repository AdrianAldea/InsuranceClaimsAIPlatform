"""Files read in a process of their own: the same answers, and an end to the ones that ask for
too much."""

from __future__ import annotations

import io
import sys
import zlib
from pathlib import Path

import pytest
from PIL import Image
from simple_pdf import make_pdf

from claims_documents import DocumentError, apart
from claims_documents.images import DATE_TAKEN, EXIF_IFD, read_photo
from claims_documents.pdf import read_pdf

SAMPLES = Path(__file__).resolve().parents[3] / "data" / "samples"


def photo() -> bytes:
    exif = Image.Exif()
    exif.get_ifd(EXIF_IFD)[DATE_TAKEN] = "2026:11:15 08:30:00"
    out = io.BytesIO()
    Image.radial_gradient("L").resize((640, 480)).save(out, "JPEG", exif=exif)
    return out.getvalue()


def packed_pdf(megabytes: int) -> bytes:
    """A page whose drawing commands are nothing but spaces: a small file, a lot of memory."""
    packer = zlib.compressobj(1)
    million = b" " * 1024 * 1024
    packed = b"".join(packer.compress(million) for _ in range(megabytes)) + packer.flush()
    pdf = make_pdf([["x"]])
    start = pdf.index(b"stream\n") + len(b"stream\n")
    end = pdf.index(b"\nendstream")
    length = b"/Filter /FlateDecode /Length %d" % len(packed)
    return pdf[:start].replace(b"/Length %d" % (end - start), length) + packed + pdf[end:]


@pytest.mark.parametrize("name", ["ana-police-report.pdf", "ana-repair-estimate-scan.pdf"])
def test_a_pdf_gives_the_same_answer_as_in_this_process(name: str) -> None:
    content = (SAMPLES / name).read_bytes()
    assert apart.read_pdf_apart(content) == read_pdf(content)


def test_a_photo_gives_the_same_answer_as_in_this_process() -> None:
    read = apart.read_photo_apart(photo())
    assert read == read_photo(photo()) and read.taken_at is not None


def test_the_reason_for_a_refusal_comes_back() -> None:
    with pytest.raises(DocumentError, match="no text and no picture"):
        apart.read_pdf_apart(make_pdf([[]]))
    with pytest.raises(DocumentError, match="the photo could not be read"):
        apart.read_photo_apart(b"\xff\xd8\xff not really a photo")


def test_a_file_that_takes_too_long_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(apart, "SECONDS", 0.01)  # even starting the helper takes longer
    with pytest.raises(DocumentError, match="too complicated"):
        apart.read_pdf_apart(make_pdf([["One"]]))


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no memory limit for a process")
def test_a_file_that_needs_too_much_memory_is_refused() -> None:
    small, big = packed_pdf(20), packed_pdf(apart.MEGABYTES + 50)
    assert len(big) < 5 * 1024 * 1024
    with pytest.raises(DocumentError, match="no text and no picture"):
        apart.read_pdf_apart(small)  # it fits: read to the end
    with pytest.raises(DocumentError, match="could not be read$|too complicated"):
        apart.read_pdf_apart(big)
