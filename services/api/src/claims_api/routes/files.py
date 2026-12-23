"""Uploading, listing and downloading a claim's documents and photos.

The upload only does what is quick and certain: check the file, and read a digital estimate
so that the customer sees its lines at once. Everything that needs a model or takes long
(scans, photos, facts from a report) is the worker's, after the claim is submitted.
``claims_documents`` reads the files, each in a process of its own (``apart.py``): a file from a
stranger can ask for more time or memory than the API has.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from functools import lru_cache
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from claims_api.auth import CurrentUser, Staff, User
from claims_api.claim_service import (
    find_claim,
    record,
    replace_estimate,
    require_customer,
    require_status,
)
from claims_api.config import get_settings
from claims_api.db import SessionDep
from claims_api.models import Claim, ClaimFact, ClaimFile, ClaimStatus
from claims_api.schemas import CustomerFileRead, DocumentType, FactRead, FileRead
from claims_documents import DocumentError
from claims_documents.apart import read_pdf_apart, read_photo_apart
from claims_documents.estimate import EstimateLineRead, parse_estimate
from claims_documents.images import is_photo
from claims_documents.pdf import is_pdf
from claims_documents.storage import FileStore

router = APIRouter(prefix="/claims", tags=["claims"])

AnyFileRead = FileRead | CustomerFileRead
MAX_BYTES = 5 * 1024 * 1024
MAX_FILES = 20  # the worker reads them one by one, and a photo takes a model some seconds
PDF = "application/pdf"


@lru_cache
def file_store() -> FileStore:
    return FileStore(get_settings().files_dir)


@dataclass(frozen=True)
class CheckedFile:
    """What the upload found out about a file."""

    content_type: str
    pages: int
    text: str = ""  # empty for a photo and for a scan: the worker reads those
    lines: tuple[EstimateLineRead, ...] = ()
    hidden: tuple[str, ...] = ()
    taken_at: datetime | None = None
    photo_hash: str | None = None


@router.post("/{claim_id}/files", response_model=AnyFileRead, status_code=status.HTTP_201_CREATED)
def upload_file(
    claim_id: uuid.UUID,
    user: CurrentUser,
    session: SessionDep,
    kind: Annotated[DocumentType, Form()],
    file: Annotated[UploadFile, File()],
) -> AnyFileRead:
    """Upload a PDF, or a JPEG or PNG photo. A repair estimate replaces the claim's estimate
    lines: a digital one now, after checking them against its total; a scan when the worker
    reads it.

    A plain ``def``, not ``async def``: FastAPI runs it in its thread pool, so waiting for
    the claim's row lock or reading a big file never blocks other requests."""
    claim = find_claim(session, claim_id, user, lock=True)
    require_customer(user)
    require_status(claim, ClaimStatus.DRAFT, ClaimStatus.WAITING_FOR_CUSTOMER)
    content = file.file.read(MAX_BYTES + 1)  # one byte more is enough to see it is too big
    try:
        checked = check_file(content, kind)
    except DocumentError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
    sha256 = hashlib.sha256(content).hexdigest()
    _refuse_repeats(session, claim_id, sha256)

    path = file_store().save(claim_id, sha256, checked.content_type, content)
    try:
        stored = _save(session, claim, user, kind, file.filename, content, sha256, path, checked)
    except Exception:
        file_store().delete(path)  # no row points to it
        raise
    return _present(stored, user)


def check_file(content: bytes, kind: str) -> CheckedFile:
    if len(content) > MAX_BYTES:
        raise DocumentError("the file is larger than 5 MB")
    if kind == "photos" or is_photo(content):
        # A document may also be a photo of a sheet of paper; the worker reads it as a scan.
        photo = read_photo_apart(content)
        if kind != "photos":
            return CheckedFile(photo.content_type, pages=1)
        return CheckedFile(
            photo.content_type, pages=1, taken_at=photo.taken_at, photo_hash=photo.fingerprint
        )
    if not is_pdf(content):
        raise DocumentError("only PDF files and JPEG or PNG photos are accepted")
    pdf = read_pdf_apart(content)
    lines = parse_estimate(pdf.rows) if kind == "repair_estimate" and pdf.rows else []
    return CheckedFile(PDF, pdf.pages, pdf.text, tuple(lines), pdf.hidden)


def _refuse_repeats(session: Session, claim_id: uuid.UUID, sha256: str) -> None:
    mine = ClaimFile.claim_id == claim_id
    if session.scalar(select(ClaimFile.id).where(mine, ClaimFile.sha256 == sha256)):
        raise HTTPException(status.HTTP_409_CONFLICT, "this file was already uploaded")
    if (session.scalar(select(func.count()).where(mine)) or 0) >= MAX_FILES:
        raise HTTPException(status.HTTP_409_CONFLICT, f"a claim can have {MAX_FILES} files")


def _save(
    session: Session,
    claim: Claim,
    user: User,
    kind: DocumentType,
    file_name: str | None,
    content: bytes,
    sha256: str,
    path: str,
    checked: CheckedFile,
) -> ClaimFile:
    """The file's row, its estimate lines and the audit row, in one transaction."""
    stored = ClaimFile(
        claim_id=claim.id,
        kind=kind,
        file_name=(file_name or "").replace("\x00", "")[:255] or "document",
        content_type=checked.content_type,
        size_bytes=len(content),
        page_count=checked.pages,
        sha256=sha256,
        text=checked.text,
        storage_path=path,
        read_by="pdfplumber" if checked.text else None,
        warnings=[{"found_by": "hidden_text", "quote": quote[:500]} for quote in checked.hidden],
        taken_at=checked.taken_at,
        photo_hash=checked.photo_hash,
    )
    session.add(stored)
    session.flush()  # gets the file's id, still inside the transaction
    if kind == "repair_estimate":
        # A scan has no lines yet. The old lines go now, so that nobody submits a mix.
        lines = [
            {
                **read.line.model_dump(),
                "file_id": stored.id,
                "page": read.source.page,
                "box": read.source.box.as_list(),
            }
            for read in checked.lines
        ]
        replace_estimate(session, claim.id, lines)
        if claim.status == ClaimStatus.DRAFT:
            claim.amount_claimed = sum(
                (read.line.net + read.line.vat for read in checked.lines), Decimal(0)
            )
    claim.documents = sorted({*claim.documents, kind})
    # Not the file's name: people put their own names in it, and this row is permanent.
    detail = {
        "file_id": stored.id,
        "kind": kind,
        "pages": checked.pages,
        "lines": len(checked.lines),
    }
    record(session, claim.id, user, "file_uploaded", detail)
    session.commit()
    session.refresh(stored)
    return stored


@router.get("/{claim_id}/files", response_model=list[AnyFileRead])
def list_files(claim_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> list[AnyFileRead]:
    find_claim(session, claim_id, user)
    query = select(ClaimFile).where(ClaimFile.claim_id == claim_id).order_by(ClaimFile.id)
    return [_present(stored, user) for stored in session.scalars(query)]


@router.get("/{claim_id}/facts", response_model=list[FactRead])
def list_facts(claim_id: uuid.UUID, user: Staff, session: SessionDep) -> list[ClaimFact]:
    """What the documents say, each fact with its place on the page. Staff only."""
    find_claim(session, claim_id, user)
    query = select(ClaimFact).where(ClaimFact.claim_id == claim_id).order_by(ClaimFact.id)
    return list(session.scalars(query))


@router.get("/{claim_id}/files/{file_id}")
def download_file(
    claim_id: uuid.UUID, file_id: int, user: CurrentUser, session: SessionDep
) -> Response:
    stored = _find_file(session, claim_id, file_id, user)
    content = stored.content
    if content is None:
        content = _from_volume(stored)
    # HTTP headers are Latin-1: a name like "declarație.pdf" goes in filename* (RFC 6266),
    # with a plain ASCII fallback for old clients. A control character, such as DEL, is not
    # allowed in a header at all: nginx would answer 502 and nobody could open the file.
    ascii_name = re.sub(r'[^ -~]|["\\]', "_", stored.file_name)
    disposition = f"inline; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(stored.file_name)}"
    headers = {"Content-Disposition": disposition, "X-Content-Type-Options": "nosniff"}
    return Response(content, media_type=stored.content_type, headers=headers)


@router.get("/{claim_id}/files/{file_id}/pages/{page}")
def page_picture(
    claim_id: uuid.UUID, file_id: int, page: int, user: CurrentUser, session: SessionDep
) -> Response:
    """One page as a picture, to show where a line or a fact was read. The worker draws the
    pages after the claim is submitted, so a PDF is never drawn inside this public API."""
    stored = _find_file(session, claim_id, file_id, user)
    if stored.storage_path is None or not 1 <= page <= stored.page_count:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no picture of this page")
    picture = file_store().read_page(stored.storage_path, page)
    if picture is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no picture of this page yet")
    return Response(picture, media_type="image/jpeg")


def _find_file(session: Session, claim_id: uuid.UUID, file_id: int, user: User) -> ClaimFile:
    find_claim(session, claim_id, user)
    stored = session.get(ClaimFile, file_id)
    if stored is None or stored.claim_id != claim_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")
    return stored


def _from_volume(stored: ClaimFile) -> bytes:
    try:
        return file_store().read(stored.storage_path or "")
    except OSError as error:
        # The volume was removed or not mounted; the claim itself can still be used.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "the file is no longer stored") from error


def _present(stored: ClaimFile, user: User) -> AnyFileRead:
    if user.is_staff:
        return FileRead.model_validate(stored)
    seen = CustomerFileRead.model_validate(stored)
    if stored.kind != "repair_estimate" and stored.read_status == "failed":
        # Only a new estimate is asked of the customer. The rest, such as a photo that no
        # model could describe, is for the handler.
        seen.read_status, seen.read_note = "read", None
    return seen
