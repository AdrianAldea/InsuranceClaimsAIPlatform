"""Read a policy wording file (Markdown) into clauses.

Chunking rule: one clause is one chunk. Clauses are short, numbered and self-contained,
so splitting by size would only cut sentences in half. Each clause gets a *contextual
header* (product, part, clause number, type, linked clauses) that goes in front of the
text before embedding, so a clause that says only "The excess applies" still carries
where it belongs.

File format (see data/policies/README.md)::

    ---                       front matter (YAML): version, dates, title
    ## Part 4. Damage ...     a part (section)
    ### 4.2 Collision ...     a clause: number and title
    Type: cover               the clause type
    We pay for ... (see 8.3)  the text; "see X.Y" links to another clause
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import yaml

_CLAUSE_HEADING = re.compile(r"^### (\d+\.\d+) (.+)$")
_PART_HEADING = re.compile(r"^## (.+)$")
_TYPE_LINE = re.compile(r"^Type: (\w+)$")
_SEE = re.compile(r"\bsee (\d+\.\d+)")
KINDS = frozenset({"definition", "condition", "cover", "limit", "excess", "exclusion"})


class WordingFormatError(ValueError):
    """The wording file does not follow the expected format."""


@dataclass(frozen=True)
class Clause:
    clause_no: str
    title: str
    kind: str
    section: str
    body: str
    refers_to: tuple[str, ...]
    context_header: str

    @property
    def embedding_text(self) -> str:
        """What the embedding model sees: header first, then the exact clause text."""
        return f"{self.context_header}\n{self.body}"

    def content_hash(self, embedding_model: str) -> str:
        """Changes when the text or the embedding model changes, so the loader knows
        which clauses need a new embedding."""
        data = f"{embedding_model}\n{self.embedding_text}".encode()
        return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class Wording:
    version: str
    product: str
    title: str
    valid_from: date
    valid_to: date | None
    source_file: str
    clauses: tuple[Clause, ...] = field(default=())


def parse_wording(path: Path) -> Wording:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        raise WordingFormatError(f"{path.name}: missing front matter")
    front, _, body = text[4:].partition("\n---\n")
    meta = yaml.safe_load(front)
    for key in ("product", "wording_version", "title", "valid_from"):
        if not meta.get(key):
            raise WordingFormatError(f"{path.name}: front matter needs {key}")

    clauses = _parse_clauses(body, meta["title"], path.name)
    numbers = {c.clause_no for c in clauses}
    for clause in clauses:
        unknown = set(clause.refers_to) - numbers
        if unknown:
            raise WordingFormatError(
                f"{path.name}: clause {clause.clause_no} refers to missing {sorted(unknown)}"
            )
    return Wording(
        version=meta["wording_version"],
        product=meta["product"],
        title=meta["title"],
        valid_from=meta["valid_from"],  # YAML reads 2026-01-01 as a date already
        valid_to=meta.get("valid_to"),
        source_file=path.name,
        clauses=tuple(clauses),
    )


def _parse_clauses(body: str, title: str, file_name: str) -> list[Clause]:
    clauses: list[Clause] = []
    section = ""
    current: dict[str, str] | None = None
    lines: list[str] = []

    def finish() -> None:
        if current is None:
            return
        text = " ".join(line.strip() for line in lines if line.strip())
        if not text:
            raise WordingFormatError(f"{file_name}: clause {current['no']} has no text")
        refers = tuple(dict.fromkeys(n for n in _SEE.findall(text) if n != current["no"]))
        header = " · ".join(
            [title, current["section"], f"{current['no']} {current['title']}"]
            + [f"Type: {current['kind']}"]
            + ([f"Refers to: {', '.join(refers)}"] if refers else [])
        )
        clauses.append(
            Clause(
                clause_no=current["no"],
                title=current["title"],
                kind=current["kind"],
                section=current["section"],
                body=text,
                refers_to=refers,
                context_header=header,
            )
        )

    for raw in body.splitlines():
        line = raw.rstrip()
        if heading := _CLAUSE_HEADING.match(line):
            finish()
            current = {"no": heading[1], "title": heading[2], "section": section, "kind": ""}
            lines = []
        elif part := _PART_HEADING.match(line):
            finish()
            current, lines, section = None, [], part[1]
        elif current is not None and not current["kind"] and (kind := _TYPE_LINE.match(line)):
            if kind[1] not in KINDS:
                raise WordingFormatError(f"{file_name}: unknown type {kind[1]!r}")
            current["kind"] = kind[1]
        elif current is not None:
            if not current["kind"] and line.strip():
                raise WordingFormatError(f"{file_name}: clause {current['no']} needs a Type line")
            lines.append(line)
    finish()
    return clauses
