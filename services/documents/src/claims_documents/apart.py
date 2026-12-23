"""Reads an uploaded file in a process of its own, with limited time and memory.

A file of a few kilobytes can ask for hours of work: a PDF whose drawings draw each other, or a
picture that unpacks to gigabytes. Inside the API that would stop the service for everybody.
Here it only stops one small helper process, and the customer gets a plain reason.

    from claims_documents.apart import read_pdf_apart, read_photo_apart

The helper gets the file on its standard input and answers with JSON. It costs about a quarter
of a second for each file, nearly all of it for starting Python. (In .NET terms: ``Process.Start``
with a time limit, because a thread that reads a file cannot be stopped from outside either.)
"""

from __future__ import annotations

import subprocess
import sys
from threading import BoundedSemaphore

from pydantic import TypeAdapter, dataclasses

from claims_documents import DocumentError, ReadText
from claims_documents.images import Photo, read_photo
from claims_documents.pdf import read_pdf

SECONDS = 15  # 20 pages full of text need about 3
MEGABYTES = 300  # Linux and macOS only; Windows has no such limit for a process
AT_ONCE = 2  # helpers, so the memory of the API's container has a known maximum
TOO_MUCH = "the file is too complicated to read"

_free = BoundedSemaphore(AT_ONCE)


@dataclasses.dataclass(frozen=True)
class Answer:
    """What the helper sends back: one of the three."""

    refused: str | None = None
    pdf: ReadText | None = None
    photo: Photo | None = None


_json = TypeAdapter(Answer)


def read_pdf_apart(content: bytes) -> ReadText:
    answer = _ask("pdf", content)
    if answer.pdf is None:
        raise DocumentError(answer.refused or TOO_MUCH)
    return answer.pdf


def read_photo_apart(content: bytes) -> Photo:
    answer = _ask("photo", content)
    if answer.photo is None:
        raise DocumentError(answer.refused or TOO_MUCH)
    return answer.photo


def _ask(kind: str, content: bytes) -> Answer:
    command = [sys.executable, "-m", __name__, kind]
    with _free:
        try:
            done = subprocess.run(  # noqa: S603  a fixed command; the file is only its input
                command, input=content, stdout=subprocess.PIPE, timeout=SECONDS, check=True
            )
        except (subprocess.TimeoutExpired, subprocess.CalledProcessError):
            # Too slow, or stopped because it asked for more memory than it may have.
            return Answer(refused=TOO_MUCH)
    return _json.validate_json(done.stdout)


def _limit_memory() -> None:
    if sys.platform != "win32":
        import resource

        most = MEGABYTES * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_DATA, (most, most))


def _answer(kind: str, content: bytes) -> Answer:
    try:
        if kind == "pdf":
            return Answer(pdf=read_pdf(content))
        return Answer(photo=read_photo(content))
    except DocumentError as error:
        return Answer(refused=str(error))


if __name__ == "__main__":
    _limit_memory()
    sys.stdout.buffer.write(_json.dump_json(_answer(sys.argv[1], sys.stdin.buffer.read())))
