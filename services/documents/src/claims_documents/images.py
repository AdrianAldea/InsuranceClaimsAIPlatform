"""Photos: checks, the date the camera wrote in the file, a fingerprint, smaller copies."""

from __future__ import annotations

import io
import logging
from dataclasses import dataclass
from datetime import datetime

from PIL import Image, ImageOps

from claims_documents import DocumentError

logger = logging.getLogger(__name__)

# What a photo can be, by the first bytes of the file. The value is Pillow's name for it.
KINDS = {b"\xff\xd8\xff": "JPEG", b"\x89PNG\r\n\x1a\n": "PNG"}
CONTENT_TYPES = {"JPEG": "image/jpeg", "PNG": "image/png"}
# A small file can unpack to a huge picture and fill the memory. 60 million pixels is more
# than the camera of a phone normally saves. A PNG gets less, because it can only be unpacked
# whole; a photo from a camera is a JPEG, and a PNG of 5 MB that shows one has about 4 million.
MAX_MEGAPIXELS = {"JPEG": 60, "PNG": 25}
SMALLEST_SIDE = 200

EXIF_IFD = 0x8769  # the part of the EXIF data with the camera's settings
DATE_TAKEN = 0x9003  # DateTimeOriginal


@dataclass(frozen=True, slots=True)
class Photo:
    content_type: str
    taken_at: datetime | None  # the camera's clock, which has no time zone
    fingerprint: str  # 16 hex digits; see ``fingerprint``


def is_photo(content: bytes) -> bool:
    return _format(content) is not None


def _format(content: bytes) -> str | None:
    return next((name for start, name in KINDS.items() if content.startswith(start)), None)


def read_photo(content: bytes) -> Photo:
    """Check a photo and read what the platform needs from it, or say why not."""
    name = _format(content)
    if name is None:
        raise DocumentError("only JPEG and PNG photos are accepted")
    try:
        # Only the decoder for this type, so a file cannot choose a rarer one.
        with Image.open(io.BytesIO(content), formats=[name]) as image:
            most = MAX_MEGAPIXELS[name]
            if image.width * image.height > most * 1_000_000:
                raise DocumentError(f"the photo is too large: at most {most} megapixels")
            if min(image.size) < SMALLEST_SIDE:
                raise DocumentError(f"the photo is smaller than {SMALLEST_SIDE} pixels")
            taken_at = _taken_at(image)
            image.draft("L", (400, 400))  # a JPEG can be unpacked at a smaller size
            image.load()
            return Photo(CONTENT_TYPES[name], taken_at, fingerprint(image))
    except DocumentError:
        raise
    except Exception as error:
        logger.warning("Pillow could not read an upload: %r", error)
        raise DocumentError("the photo could not be read") from error


def fingerprint(image: Image.Image) -> str:
    """A "difference hash": 64 bits, one for each pair of neighbours in a 9 x 8 grey copy of
    the picture (is the left one brighter?). It stays nearly the same after resizing or
    saving again, unlike SHA-256, so it finds a photo that was used before."""
    small = ImageOps.exif_transpose(image).convert("L").resize((9, 8), Image.Resampling.BOX)
    grey = small.tobytes()
    bits = 0
    for row in range(8):
        for column in range(8):
            at = row * 9 + column
            bits = bits << 1 | (grey[at] > grey[at + 1])
    return f"{bits:016x}"


def distance(one: str, other: str) -> int:
    """How many of the 64 bits differ. 0 is the same picture; two different photos differ
    in about 32."""
    return (int(one, 16) ^ int(other, 16)).bit_count()


def smaller_copy(content: bytes, longest_side: int) -> bytes:
    """A JPEG for a model or for a page of the screen. It is turned the right way up, and
    everything the camera wrote in the file (place, phone, owner) is left behind."""
    with Image.open(io.BytesIO(content), formats=list(CONTENT_TYPES)) as image:
        image.draft("RGB", (longest_side, longest_side))
        picture = ImageOps.exif_transpose(image).convert("RGB")
        picture.thumbnail((longest_side, longest_side))
        out = io.BytesIO()
        picture.save(out, "JPEG", quality=85)
    return out.getvalue()


def _taken_at(image: Image.Image) -> datetime | None:
    written = image.getexif().get_ifd(EXIF_IFD).get(DATE_TAKEN)
    try:
        return datetime.strptime(str(written), "%Y:%m:%d %H:%M:%S")  # noqa: DTZ007
    except ValueError:
        return None  # no date, or a date such as "0000:00:00 00:00:00"
