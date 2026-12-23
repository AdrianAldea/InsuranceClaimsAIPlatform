"""Do the agents read documents and photos correctly?

    uv run python -m claims_worker.eval_documents
    uv run python -m claims_worker.eval_documents --only D,S    # by the letters of the ids

D: facts from a text. S: sample PDFs, digital and scanned. F: photos. G: hidden orders, which
the guard looks for, without an agent. The release gate counts D, S and F.

The cases are in ``evals/documents/cases.yaml``. Each expected fact, amount, damaged part and
hidden order counts as one point, and so does each thing that must *not* be reported: a model
that names every part of the car would otherwise find all the damage.

Photos need ``data/samples/get_photos.py`` first, scans need the scan reader. What is not
there is skipped, and the report says so.
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml
from langchain_core.language_models import BaseChatModel

from claims_documents import Box, DocumentError, ReadText, TextRow
from claims_documents.estimate import parse_estimate
from claims_documents.images import smaller_copy
from claims_documents.pdf import read_pdf
from claims_worker.agents.documents import read_facts
from claims_worker.agents.photos import LONGEST_SIDE, describe_photo
from claims_worker.documents.docling import ScanReader, ScanReaderUnavailable, get_scan_reader
from claims_worker.documents.guard import Guard, load_guard
from claims_worker.llm import describe_failure, get_chat_model, get_vision_model, is_not_there
from claims_worker.rules.documents import readable
from claims_worker.settings import get_settings

ROOT = Path(__file__).resolve().parents[4]
CASES_FILE = ROOT / "evals" / "documents" / "cases.yaml"
SAMPLES = ROOT / "data" / "samples"

# One point: what was expected, and whether it was right.
Point = tuple[str, bool]


@dataclass(frozen=True)
class CaseResult:
    id: str
    title: str
    points: tuple[Point, ...]
    seconds: float = 0.0


@dataclass(frozen=True)
class DocumentEval:
    results: tuple[CaseResult, ...]
    skipped: dict[str, str] = field(default_factory=dict)  # case id: why

    @property
    def total(self) -> int:
        return sum(len(result.points) for result in self.results)

    @property
    def correct(self) -> int:
        return sum(right for result in self.results for _, right in result.points)


class Skip(Exception):
    pass


def run_document_eval(
    model: BaseChatModel | None,
    vision_model: BaseChatModel | None,
    scans: ScanReader | None,
    guard: Guard,
    only: Sequence[str] = (),
) -> DocumentEval:
    """Read every case. ``None`` skips the cases that need this model or reader.
    Raises ``ConnectionError`` when the model cannot be asked at all."""
    data = yaml.safe_load(CASES_FILE.read_text(encoding="utf-8"))
    run: list[tuple[dict[str, Any], Callable[[dict[str, Any]], Iterable[Point]]]] = [
        *((case, lambda case: _text_points(case, model, guard)) for case in data["texts"]),
        *((case, lambda case: _file_points(case, model, scans)) for case in data["files"]),
        *((case, lambda case: _photo_points(case, vision_model, guard)) for case in data["photos"]),
    ]
    results, skipped = [], {}
    for case, points in run:
        if only and not case["id"].startswith(tuple(only)):
            continue
        started = time.perf_counter()
        try:
            found = tuple(points(case))
        except Skip as reason:
            skipped[case["id"]] = str(reason)
            continue
        except Exception as error:  # a failed call is a wrong answer
            if is_not_there(error):
                raise ConnectionError(f"no model server, or not this model: {error}") from error
            found = ((f"an answer ({describe_failure(error)}: {error!r:.200})", False),)
        title = case.get("title") or case["file"]
        results.append(CaseResult(case["id"], title, found, time.perf_counter() - started))
    return DocumentEval(tuple(results), skipped)


def _text_points(case: dict[str, Any], model: BaseChatModel | None, guard: Guard) -> list[Point]:
    rows = case["text"].splitlines()
    points = []
    if "orders" in case:
        found = bool(guard.check(rows))
        points.append(
            ("an order to the software" if case["orders"] else "no order", found is case["orders"])
        )
    if "facts" in case:
        places = [TextRow(1, row, Box(0, 0, 1, 1)) for row in rows]
        points += _fact_points(case, model, ReadText(pages=1, rows=tuple(places)))
    return points


def _fact_points(case: dict[str, Any], model: BaseChatModel | None, read: ReadText) -> list[Point]:
    if model is None:
        raise Skip("no chat model")
    facts, _ = read_facts(model, readable(case["kind"]), read)
    found = {fact.name: fact.value for fact in facts}
    points = [
        (f"{readable(name)} {value} (read: {found.get(name)})", _same(found.get(name), value))
        for name, value in case["facts"].items()
    ]
    points += [
        (f"no {readable(name)} (read: {found.get(name)})", name not in found)
        for name in case.get("not_stated", [])
    ]
    return points


def _same(read: str | None, expected: object) -> bool:
    return (
        read is not None and "".join(read.split()).lower() == "".join(str(expected).split()).lower()
    )


def _file_points(
    case: dict[str, Any], model: BaseChatModel | None, scans: ScanReader | None
) -> list[Point]:
    content = (SAMPLES / case["file"]).read_bytes()
    read = read_pdf(content)
    if not read.rows:
        if scans is None:
            raise Skip("no scan reader (DOCLING_URL)")
        try:
            read = scans.read(content, "application/pdf")
        except ScanReaderUnavailable as error:
            raise Skip("the scan reader is not running") from error
    if "total" not in case:
        return _fact_points(case, model, read)
    try:
        lines = [line.line for line in parse_estimate(read.rows)]
    except DocumentError as error:
        return [(f"an estimate ({error})", False)]
    total = sum((line.net + line.vat for line in lines), Decimal(0))
    return [
        (f"{case['lines']} lines (read: {len(lines)})", len(lines) == case["lines"]),
        (f"total {case['total']} (read: {total})", total == Decimal(case["total"])),
    ]


def _photo_points(
    case: dict[str, Any], vision_model: BaseChatModel | None, guard: Guard
) -> list[Point]:
    path = SAMPLES / "photos" / case["file"]
    if vision_model is None:
        raise Skip("no vision model")
    if not path.exists():
        raise Skip("no photo: run data/samples/get_photos.py")
    found, _ = describe_photo(vision_model, smaller_copy(path.read_bytes(), LONGEST_SIDE))
    reported = ", ".join(map(readable, found.damaged_parts)) or "nothing"
    points = [
        (f"damage to the {readable(part)} (reported: {reported})", part in found.damaged_parts)
        for part in case["damaged"]
    ]
    if "fine" in case:
        invented = [readable(part) for part in case["fine"] if part in found.damaged_parts]
        points.append((f"no invented damage ({', '.join(invented) or 'none'})", not invented))
    if case.get("orders"):
        points.append(
            (f"the note ({found.text_in_photo!r})", bool(guard.check([found.text_in_photo])))
        )
    return points


def report(result: DocumentEval) -> None:
    for case in result.results:
        print(f"{case.id}  {case.title}  ({case.seconds:.1f} s)")
        for text, right in case.points:
            print(f"     {'ok  ' if right else 'MISS'}  {text}")
    for case_id, reason in result.skipped.items():
        print(f"{case_id}  skipped: {reason}")
    print(f"\n{result.correct} of {result.total} correct, {len(result.skipped)} cases skipped")


def main() -> int:
    parser = argparse.ArgumentParser(description="The document and photo eval")
    parser.add_argument("--only", default="", help="ids or their first letters: D,S,F01")
    args = parser.parse_args()
    settings = get_settings()
    result = run_document_eval(
        get_chat_model(settings),
        get_vision_model(settings),
        get_scan_reader(settings),
        load_guard(settings),
        [part for part in args.only.split(",") if part],
    )
    report(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
