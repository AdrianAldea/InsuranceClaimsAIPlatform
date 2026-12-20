"""Reading policy wording files into clauses."""

from pathlib import Path

import pytest

from claims_worker.retrieval.wordings import WordingFormatError, parse_wording

POLICIES = Path(__file__).resolve().parents[3] / "data" / "policies"


def test_both_wordings_have_the_same_clause_numbers() -> None:
    old = parse_wording(POLICIES / "comprehensive-2025.md")
    new = parse_wording(POLICIES / "comprehensive-2026.md")
    assert old.version == "COMP-2025" and new.version == "COMP-2026"
    assert [c.clause_no for c in old.clauses] == [c.clause_no for c in new.clauses]
    assert len(new.clauses) == 19


def test_dates_come_from_the_front_matter() -> None:
    old = parse_wording(POLICIES / "comprehensive-2025.md")
    new = parse_wording(POLICIES / "comprehensive-2026.md")
    assert str(old.valid_from) == "2025-01-01" and str(old.valid_to) == "2026-01-01"
    assert new.valid_to is None  # still on sale


def test_clause_links_and_contextual_header() -> None:
    clause = {c.clause_no: c for c in parse_wording(POLICIES / "comprehensive-2026.md").clauses}
    parked = clause["4.2"]
    assert parked.kind == "cover"
    assert parked.refers_to == ("8.3", "6.1")
    assert parked.context_header == (
        "Comprehensive Car Cover, policy wording 2026 · Part 4. Damage to your car · "
        "4.2 Collision while parked · Type: cover · Refers to: 8.3, 6.1"
    )
    assert parked.embedding_text.endswith(parked.body)
    assert "Type:" not in parked.body


def test_content_hash_changes_with_the_embedding_model() -> None:
    clause = parse_wording(POLICIES / "comprehensive-2026.md").clauses[0]
    assert clause.content_hash("model-a") == clause.content_hash("model-a")
    assert clause.content_hash("model-a") != clause.content_hash("model-b")


FRONT = "---\nproduct: p\nwording_version: V1\ntitle: T\nvalid_from: 2026-01-01\n---\n"


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("## Part 1\n### 1.1 A\nNo type line here.\n", "needs a Type line"),
        ("## Part 1\n### 1.1 A\nType: magic\nText.\n", "unknown type"),
        ("## Part 1\n### 1.1 A\nType: cover\nSee it (see 9.9).\n", "refers to missing"),
        ("## Part 1\n### 1.1 A\nType: cover\n\n", "has no text"),
    ],
)
def test_format_errors_stop_the_load(tmp_path: Path, body: str, message: str) -> None:
    path = tmp_path / "bad.md"
    path.write_text(FRONT + body, encoding="utf-8")
    with pytest.raises(WordingFormatError, match=message):
        parse_wording(path)


def test_missing_front_matter(tmp_path: Path) -> None:
    path = tmp_path / "bad.md"
    path.write_text("### 1.1 A\nType: cover\nText.\n", encoding="utf-8")
    with pytest.raises(WordingFormatError, match="front matter"):
        parse_wording(path)
