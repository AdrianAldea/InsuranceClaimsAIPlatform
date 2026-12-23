"""Photos and the folder that holds the files."""

from __future__ import annotations

import io
import uuid
from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from claims_documents import DocumentError
from claims_documents.images import EXIF_IFD, distance, read_photo, smaller_copy
from claims_documents.storage import FileStore

TAKEN = datetime(2026, 11, 15, 8, 30)  # noqa: DTZ001  a camera writes no time zone


def picture(shift: int = 0, size: tuple[int, int] = (900, 600)) -> Image.Image:
    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((100 + shift, 100, 400 + shift, 400), fill="navy")
    draw.ellipse((500, 250 - shift // 2, 800, 550), fill="darkred")
    return image


def saved(image: Image.Image, kind: str = "JPEG", quality: int = 90, taken: bool = False) -> bytes:
    out = io.BytesIO()
    exif = Image.Exif()
    if taken:
        exif.get_ifd(EXIF_IFD)[0x9003] = TAKEN.strftime("%Y:%m:%d %H:%M:%S")
        exif[0x010F] = "SecretPhone"
    image.save(out, kind, quality=quality, exif=exif)
    return out.getvalue()


def test_a_photo_gives_its_type_and_the_date_of_the_camera() -> None:
    photo = read_photo(saved(picture(), taken=True))
    assert (photo.content_type, photo.taken_at) == ("image/jpeg", TAKEN)
    assert read_photo(saved(picture(), "PNG")).taken_at is None


def test_the_fingerprint_survives_a_smaller_copy_but_not_another_picture() -> None:
    first = read_photo(saved(picture())).fingerprint
    again = read_photo(saved(picture().resize((450, 300)), quality=50)).fingerprint
    other = read_photo(saved(picture(shift=350))).fingerprint
    assert distance(first, again) <= 4
    assert distance(first, other) > 10


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (b"GIF89a....", "only JPEG and PNG"),
        (b"\xff\xd8\xff not really a photo", "could not be read"),
        (saved(Image.new("RGB", (50, 50))), "smaller than"),
        (saved(Image.new("1", (10_000, 7_000)), "PNG"), "at most 60 megapixels"),
    ],
    ids=["other type", "damaged", "too small", "unpacks to a huge picture"],
)
def test_a_bad_photo_is_refused_with_a_reason(content: bytes, reason: str) -> None:
    with pytest.raises(DocumentError, match=reason):
        read_photo(content)


def test_the_copy_for_the_model_is_small_and_says_nothing_about_the_phone() -> None:
    copy = smaller_copy(saved(picture(), taken=True), longest_side=300)
    assert Image.open(io.BytesIO(copy)).size == (300, 200)
    assert b"SecretPhone" not in copy


def test_files_are_stored_per_claim_and_deleted_with_it(tmp_path: Path) -> None:
    store = FileStore(tmp_path)
    claim = uuid.uuid4()
    path = store.save(claim, "ab" * 32, "application/pdf", b"%PDF-")
    assert store.read(path) == b"%PDF-"
    assert store.read_page(path, 1) is None
    store.save_page(path, 1, b"picture")
    assert store.read_page(path, 1) == b"picture"
    store.delete_claim(claim)
    assert list(tmp_path.iterdir()) == []


def test_no_path_leaves_the_folder(tmp_path: Path) -> None:
    (tmp_path / "secret.txt").write_text("x")
    with pytest.raises(ValueError, match="leaves the folder"):
        FileStore(tmp_path / "files").read("../secret.txt")
