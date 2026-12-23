"""The first step of the workflow: read what the customer sent.

For each file that is new:

* a **document** gets a picture of each page, for the screen. A scan is read by Docling. A
  scanned estimate becomes estimate lines; a report gives facts, each with its quote;
* a **photo** is described by the vision model;
* the text is checked for hidden instructions. A document with a finding gives no facts.

Then all files are looked at together, and what does not fit the claim becomes a *problem*
that the handler sees. Only a scan reader, a model server or a database that is not running
stops the claim, and the job is tried again. Everything else is a note, because a person can
still look at the file.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import asdict
from datetime import date
from typing import Any

import psycopg
from langchain_core.language_models import BaseChatModel

from claims_documents import DocumentError, ReadText
from claims_documents.estimate import estimate_facts, parse_estimate
from claims_documents.images import smaller_copy
from claims_documents.pdf import page_pictures, read_pdf
from claims_documents.scan_lines import split_into_lines
from claims_worker.agents.documents import read_facts
from claims_worker.agents.photos import LONGEST_SIDE, describe_photo, read_words
from claims_worker.documents import store
from claims_worker.documents.docling import ScanReaderUnavailable
from claims_worker.documents.guard import WITHHELD, Guard
from claims_worker.documents.store import ReadResult, StoredFile
from claims_worker.llm import describe_failure, is_unreachable
from claims_worker.rules.documents import Photo, check_incident_date, check_photos, readable
from claims_worker.workflow.context import DocumentTools, WorkflowContext
from claims_worker.workflow.state import ClaimState, EstimateLineState

log = logging.getLogger(__name__)

ESTIMATE = "repair_estimate"
PHOTOS = "photos"
PAGE_SIDE = 1754  # pixels: the long side of A4 at 150 dots per inch
SCAN_SIDE = 3508  # and at 300, which text recognition likes

# Short texts (a line, a file name, the customer's words) are checked for the fixed phrases
# only. The classifier was trained on whole documents.
PHRASES = Guard()

Problem = dict[str, str]


def read_claim_files(
    state: ClaimState, ctx: WorkflowContext, tools: DocumentTools
) -> dict[str, Any]:
    """Read the new files, then return what the next steps need to know from all of them."""
    claim_id = state["claim_id"]
    incident = date.fromisoformat(state["incident_date"])
    with psycopg.connect(ctx.database_url) as conn:
        files = store.files_of(conn, claim_id)
        newest_estimate = max((f.id for f in files if f.kind == ESTIMATE), default=None)
        for file in files:
            if file.read_status != "waiting" or not file.storage_path:
                continue
            if file.kind == ESTIMATE and file.id != newest_estimate:
                # The customer sent another one after it. Its lines must not come back.
                result = ReadResult(note="a newer estimate was sent", warnings=file.warnings)
            else:
                result = read_file(file, ctx.model, tools)
            store.save_result(conn, claim_id, file, result)
        amount = store.set_missing_amount(conn, claim_id)
        estimate = store.estimate_of(conn, claim_id)
        files = store.files_of(conn, claim_id)
        facts = store.facts_of(conn, claim_id)
        photos = _photos(conn, claim_id, files)

    checks = check_photos(
        [(line["id"], line["description"]) for line in estimate], photos, incident
    )
    problems = [
        *_not_read(files),
        *_orders_in_files(files),
        *_orders_in_text(state, estimate),
        *_facts_that_do_not_fit(state["policy_number"], incident, facts, ctx),
        *checks.problems,
    ]
    return {
        "estimate": [_without_orders(line) for line in estimate],
        "amount_claimed": amount,
        "document_facts": [
            f"{readable(kind)}, {readable(name)}: {value}" for kind, name, value in facts
        ],
        "document_checks": {
            "problems": problems,
            "not_in_photos": dict(checks.not_in_photos),
            "signals": dict(checks.signals),
        },
    }


# --- one file ---------------------------------------------------------------------------


def read_file(file: StoredFile, model: BaseChatModel, tools: DocumentTools) -> ReadResult:
    try:
        content = tools.files.read(file.storage_path or "")
        if file.kind == PHOTOS:
            return _read_photo(file, content, tools)
        return _read_document(file, content, model, tools)
    except DocumentError as error:
        note = str(error)
    except FileNotFoundError:
        note = "the file is no longer stored"
    except ScanReaderUnavailable:
        if file.kind == ESTIMATE:
            raise  # no amount without it: try again later, then ask a person
        note = "it is a scan, and the scan reader is not running"
    log.warning("file %s was not read: %s", file.id, note)
    return ReadResult(status="failed", note=note, warnings=file.warnings)


def _read_photo(file: StoredFile, content: bytes, tools: DocumentTools) -> ReadResult:
    tools.files.save_page(file.storage_path or "", 1, smaller_copy(content, PAGE_SIDE))
    if tools.vision_model is None:
        return ReadResult(status="failed", note="the photo agent is switched off")
    picture = smaller_copy(content, LONGEST_SIDE)
    try:
        warnings = tools.guard.check([read_words(tools.vision_model, picture)])
        if warnings:
            # The note is part of what the model looks at. With one in the picture, qwen3-vl
            # reported a car with ten missing parts. A document with orders gives no facts either.
            return ReadResult(
                status="failed",
                note="a text in it gives orders to the software",
                read_by="photo agent",
                warnings=[finding.as_dict() for finding in warnings],
            )
        found, version = describe_photo(tools.vision_model, picture)
    except Exception as error:  # a photo is evidence for a person; it never blocks a claim
        if is_unreachable(error):
            raise
        log.warning("photo %s was not described", file.id, exc_info=error)
        return ReadResult(status="failed", note=describe_failure(error))
    return ReadResult(photo=asdict(found), read_by="photo agent", prompt_version=version)


def _read_document(
    file: StoredFile, content: bytes, model: BaseChatModel, tools: DocumentTools
) -> ReadResult:
    if file.content_type == "application/pdf":
        pictures = page_pictures(content)
        read = read_pdf(content)
    else:  # a photo of a sheet of paper
        pictures = [smaller_copy(content, PAGE_SIDE)]
        read = ReadText(pages=1, rows=())
    for number, picture in enumerate(pictures, start=1):
        tools.files.save_page(file.storage_path or "", number, picture)

    result = ReadResult(warnings=list(file.warnings))
    if not read.rows:
        read = _read_scan(content, file.content_type, tools)
        if file.kind == ESTIMATE:
            result.lines = parse_estimate(read.rows)
        else:
            read = split_into_lines(read, pictures)
        result.read_by, result.text = "docling", read.text
    rows = [row.text for row in read.rows]
    result.warnings += [finding.as_dict() for finding in tools.guard.check(rows)]

    if file.kind == ESTIMATE:
        result.facts = estimate_facts(read.rows)
    elif not result.warnings:
        try:
            result.facts, result.prompt_version = read_facts(model, readable(file.kind), read)
        except Exception as error:  # a person can read the document
            if is_unreachable(error):
                raise
            log.warning("no facts from file %s", file.id, exc_info=error)
            result.note = f"no facts were taken from it: {describe_failure(error)}"
    return result


def _read_scan(content: bytes, content_type: str, tools: DocumentTools) -> ReadText:
    if tools.scans is None:
        raise ScanReaderUnavailable("no scan reader is configured (DOCLING_URL)")
    if content_type != "application/pdf":
        # Turned the right way up, like the picture on the screen, so that places match.
        content, content_type = smaller_copy(content, SCAN_SIDE), "image/jpeg"
    return tools.scans.read(content, content_type)


# --- all files together -------------------------------------------------------------------


def _photos(conn: store.Connection, claim_id: str, files: Sequence[StoredFile]) -> list[Photo]:
    """Photos are numbered from 1 in the order they were sent, as on the screen."""
    photos = []
    for number, file in enumerate((f for f in files if f.kind == PHOTOS), start=1):
        found = file.photo or {}
        photos.append(
            Photo(
                number=number,
                described=file.photo is not None,
                shows_car=found.get("shows_car", False),
                damaged_parts=tuple(found.get("damaged_parts", ())),
                taken_on=file.taken_at.date() if file.taken_at else None,
                also_in=store.other_claim_with(conn, claim_id, file.photo_hash),
            )
        )
    return photos


def _not_read(files: Sequence[StoredFile]) -> list[Problem]:
    problems = []
    for place, file in enumerate(files):
        replaced = any(f.kind == file.kind and f.read_status == "read" for f in files[place + 1 :])
        if file.read_status == "failed" and file.kind != PHOTOS and not replaced:
            text = f"The {readable(file.kind)} was not read: {file.read_note}."
            problems.append(_problem("documents", text))
    notes = [f.read_note or "" for f in files if f.kind == PHOTOS and f.read_status == "failed"]
    if notes:
        reasons = "; ".join(dict.fromkeys(notes))
        if len(notes) == 1:
            text = f"1 photo was not described: {reasons}. Look at it yourself."
        else:
            text = f"{len(notes)} photos were not described: {reasons}. Look at them yourself."
        problems.append(_problem("photos", text))
    return problems


def _orders_in_files(files: Sequence[StoredFile]) -> list[Problem]:
    problems = []
    for file in files:
        name = "a photo" if file.kind == PHOTOS else f"the {readable(file.kind)}"
        for warning in file.warnings:
            if warning["found_by"] == "hidden_text":
                text = f"Text that nobody can see in {name}. No agent read it"
            else:
                gives = "seems to give" if warning["found_by"] == "classifier" else "gives"
                text = f"Text that {gives} orders to the software in {name}"
                if file.kind not in (PHOTOS, ESTIMATE):
                    text += ". The agents did not get what it says; read it yourself"
            problems.append(_problem("security", f'{text}: "{warning["quote"]}"'))
        if PHRASES.check([file.file_name.replace("_", " ").replace("-", " ")]):
            problems.append(_problem("security", f"The file name of {name} gives orders."))
    return problems


def _orders_in_text(state: ClaimState, estimate: Sequence[EstimateLineState]) -> list[Problem]:
    texts = [state["description"], *state.get("answers", [])]
    found = [finding for text in texts for finding in PHRASES.check(text.splitlines())]
    problems = [
        _problem(
            "security",
            "Text that gives orders to the software in the customer's words. The agents did not "
            f'get the sentence: "{finding.quote}"',
        )
        for finding in found
    ]
    problems += [
        _problem("security", f"The agents did not get the text of {line['id']}: it gives orders.")
        for line in estimate
        if PHRASES.check([line["description"]])
    ]
    return problems


def _without_orders(line: EstimateLineState) -> EstimateLineState:
    """The database keeps the real text, and the handler sees it on the claim page."""
    if PHRASES.check([line["description"]]):
        return {**line, "description": WITHHELD}
    return line


def _facts_that_do_not_fit(
    policy_number: str,
    incident: date,
    facts: Sequence[tuple[str, str, str]],
    ctx: WorkflowContext,
) -> list[Problem]:
    problems = []
    for kind, name, value in facts:
        if name == "incident_date" and (
            text := check_incident_date(readable(kind), value, incident)
        ):
            problems.append(_problem("documents", text))
        if name == "vehicle_registration":
            answer = ctx.policy.check_vehicle(policy_number, value)
            if not answer.get("matches"):
                text = f"The {readable(kind)} is about the car {value}, not the insured car."
                problems.append(_problem("documents", text))
    return problems


def _problem(source: str, text: str) -> Problem:
    return {"source": source, "text": text}
