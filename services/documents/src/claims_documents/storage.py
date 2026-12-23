"""The folder that holds the uploaded files: a Docker volume that the API and the worker share.

A file's place is ``<claim id>/<SHA-256 of its contents>.<type>``. The database keeps that
path. The name the customer gave the file is never part of a path, so a name such as
``../../etc/passwd`` can do nothing.

The pictures of a document's pages lie next to it, as ``<SHA-256>-page-1.jpg``.
"""

from __future__ import annotations

import os
import shutil
import uuid
from pathlib import Path

SUFFIXES = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png"}


class FileStore:
    def __init__(self, folder: str | Path) -> None:
        self.folder = Path(folder)

    def save(
        self, claim_id: uuid.UUID | str, sha256: str, content_type: str, content: bytes
    ) -> str:
        """Write the file and return its path, for the database."""
        path = f"{uuid.UUID(str(claim_id))}/{sha256}.{SUFFIXES[content_type]}"
        self._write(path, content)
        return path

    def read(self, path: str) -> bytes:
        return self._inside(path).read_bytes()

    def save_page(self, path: str, page: int, picture: bytes) -> None:
        self._write(self._page(path, page), picture)

    def read_page(self, path: str, page: int) -> bytes | None:
        """The picture of one page, or None when the worker has not made it."""
        try:
            return self._inside(self._page(path, page)).read_bytes()
        except FileNotFoundError:
            return None

    def delete(self, path: str) -> None:
        self._inside(path).unlink(missing_ok=True)

    def delete_claim(self, claim_id: uuid.UUID | str) -> None:
        shutil.rmtree(self.folder / str(uuid.UUID(str(claim_id))), ignore_errors=True)

    @staticmethod
    def _page(path: str, page: int) -> str:
        return f"{path.rsplit('.', 1)[0]}-page-{int(page)}.jpg"

    def _write(self, path: str, content: bytes) -> None:
        target = self._inside(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        # First under another name, so that a stop in the middle never leaves half a file.
        unfinished = target.with_name(f"{target.name}.{uuid.uuid4().hex}.part")
        unfinished.write_bytes(content)
        os.replace(unfinished, target)

    def _inside(self, path: str) -> Path:
        full = (self.folder / path).resolve()
        if not full.is_relative_to(self.folder.resolve()):
            raise ValueError("the path leaves the folder of uploaded files")
        return full
