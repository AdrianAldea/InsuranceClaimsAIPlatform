"""Uploading, listing and downloading a claim's PDFs. ``documents.py`` reads them."""

from __future__ import annotations

import uuid
from dataclasses import asdict
from decimal import Decimal
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile, status
from sqlalchemy import select

from claims_api.auth import CurrentUser
from claims_api.claim_service import (
    find_claim,
    record,
    replace_estimate,
    require_customer,
    require_status,
)
from claims_api.db import SessionDep
from claims_api.documents import MAX_BYTES, DocumentError, parse_estimate, read_pdf
from claims_api.models import ClaimFile, ClaimStatus
from claims_api.schemas import DocumentType, FileRead

router = APIRouter(prefix="/claims", tags=["claims"])

PDF = "application/pdf"


@router.post("/{claim_id}/files", response_model=FileRead, status_code=status.HTTP_201_CREATED)
def upload_file(
    claim_id: uuid.UUID,
    user: CurrentUser,
    session: SessionDep,
    kind: Annotated[DocumentType, Form()],
    file: Annotated[UploadFile, File()],
) -> ClaimFile:
    """Upload a PDF. A repair estimate replaces the claim's estimate lines with the ones
    read from the file, after checking them against the estimate's total.

    A plain ``def``, not ``async def``: FastAPI runs it in its thread pool, so waiting for
    the claim's row lock or reading a big file never blocks other requests."""
    claim = find_claim(session, claim_id, user, lock=True)
    require_customer(user)
    require_status(claim, ClaimStatus.DRAFT, ClaimStatus.WAITING_FOR_CUSTOMER)
    content = file.file.read(MAX_BYTES + 1)  # one byte more is enough to see it is too big
    try:
        pdf = read_pdf(content)
        lines = parse_estimate(pdf.text) if kind == "repair_estimate" else []
    except DocumentError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
    if session.scalar(
        select(ClaimFile.id).where(ClaimFile.claim_id == claim_id, ClaimFile.sha256 == pdf.sha256)
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "this file was already uploaded")

    stored = ClaimFile(
        claim_id=claim_id,
        kind=kind,
        file_name=(file.filename or "").replace("\x00", "")[:255] or "document.pdf",
        content_type=PDF,
        size_bytes=len(content),
        page_count=pdf.pages,
        sha256=pdf.sha256,
        text=pdf.text,
        content=content,
    )
    session.add(stored)
    if lines:
        replace_estimate(session, claim_id, [asdict(line) for line in lines])
        if claim.status == ClaimStatus.DRAFT:
            claim.amount_claimed = sum((line.net + line.vat for line in lines), Decimal(0))
    claim.documents = sorted({*claim.documents, kind})
    session.flush()  # gets the file's id, still inside the transaction
    # Not the file's name: people put their own names in it, and this row is permanent.
    detail = {"file_id": stored.id, "kind": kind, "pages": pdf.pages, "lines": len(lines)}
    record(session, claim_id, user, "file_uploaded", detail)
    session.commit()
    session.refresh(stored)
    return stored


@router.get("/{claim_id}/files", response_model=list[FileRead])
def list_files(claim_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> list[ClaimFile]:
    find_claim(session, claim_id, user)
    query = select(ClaimFile).where(ClaimFile.claim_id == claim_id).order_by(ClaimFile.id)
    return list(session.scalars(query))


@router.get("/{claim_id}/files/{file_id}")
def download_file(
    claim_id: uuid.UUID, file_id: int, user: CurrentUser, session: SessionDep
) -> Response:
    find_claim(session, claim_id, user)
    stored = session.get(ClaimFile, file_id)
    if stored is None or stored.claim_id != claim_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")
    # HTTP headers are Latin-1: a name like "declarație.pdf" goes in filename* (RFC 6266),
    # with a plain ASCII fallback for old clients.
    ascii_name = stored.file_name.encode("ascii", "replace").decode().replace('"', "_")
    disposition = f"inline; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(stored.file_name)}"
    return Response(stored.content, media_type=PDF, headers={"Content-Disposition": disposition})
