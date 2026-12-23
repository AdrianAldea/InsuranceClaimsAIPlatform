"""Draws a document as if it came from a scanner: a picture of a page, with no text in it.

The page is drawn with a real table (lines, columns, amounts to the right), then turned by
half a degree, given some paper noise and saved as JPEG inside a PDF. There is no text to read
in such a file, so the platform has to recognise it with Docling.
"""

from __future__ import annotations

import io
import random
from collections.abc import Sequence

from PIL import Image, ImageDraw, ImageFilter, ImageFont

DPI = 150
PAGE = (round(8.27 * DPI), round(11.69 * DPI))  # A4
LEFT, RIGHT = 90, PAGE[0] - 90
INK = 35

Row = Sequence[str]


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    return ImageFont.load_default(size)  # comes with Pillow, so no font file is needed


def draw_page(
    title: str, lines: Sequence[str], table: Sequence[Row] = (), after: Sequence[str] = ()
) -> Image.Image:
    """One A4 page. ``table`` starts with its header row; from the third column on, the
    cells are amounts and stand to the right."""
    page = Image.new("L", PAGE, 250)
    draw = ImageDraw.Draw(page)
    draw.text((LEFT, 90), title, font=_font(34), fill=INK)
    y = 160
    for line in lines:
        draw.text((LEFT, y), line, font=_font(22), fill=INK)
        y += 36
    if table:
        y = _draw_table(draw, y + 24, table) + 30
    for line in after:
        draw.text((LEFT, y), line, font=_font(22), fill=INK)
        y += 36
    return page


def _draw_table(draw: ImageDraw.ImageDraw, top: int, table: Sequence[Row]) -> int:
    columns = [LEFT, LEFT + 80, RIGHT - 320, RIGHT - 160, RIGHT]
    height = 46
    font = _font(21)
    for index, row in enumerate(table):
        y = top + index * height
        draw.line([(LEFT, y), (RIGHT, y)], fill=INK, width=2)
        for column, cell in enumerate(row):
            x, right = columns[column], columns[column + 1]
            width = draw.textlength(cell, font=font)
            at = right - width - 12 if column >= 2 else x + 12
            draw.text((at, y + 11), cell, font=font, fill=INK)
    bottom = top + len(table) * height
    draw.line([(LEFT, bottom), (RIGHT, bottom)], fill=INK, width=2)
    for x in columns:
        draw.line([(x, top), (x, bottom)], fill=INK, width=2)
    return bottom


def scanned(page: Image.Image, seed: int = 1) -> Image.Image:
    """The same page after a cheap scanner: a little turned, soft and grainy. The same seed
    gives the same picture."""
    turned = page.rotate(0.5, resample=Image.Resampling.BICUBIC, fillcolor=250)
    grain = Image.frombytes("L", (256, 256), random.Random(seed).randbytes(256 * 256))  # noqa: S311
    tile = Image.new("L", page.size)
    for x in range(0, page.width, 256):
        for y in range(0, page.height, 256):
            tile.paste(grain, (x, y))
    return Image.blend(turned.filter(ImageFilter.GaussianBlur(0.6)), tile, 0.06)


def as_jpeg(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, "JPEG", quality=70, dpi=(DPI, DPI))
    return out.getvalue()


def as_pdf(pages: Sequence[Image.Image]) -> bytes:
    """A PDF with one picture per page and no text layer, like the output of a scanner."""
    out = io.BytesIO()
    pages[0].save(out, "PDF", resolution=DPI, save_all=True, append_images=pages[1:], quality=70)
    return out.getvalue()
