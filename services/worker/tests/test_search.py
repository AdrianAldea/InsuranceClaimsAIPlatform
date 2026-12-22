"""Loader and hybrid search against a real PostgreSQL with pgvector."""

from dataclasses import replace
from datetime import date
from pathlib import Path

import psycopg
import pytest

from claims_worker.llm import HashingEmbeddings
from claims_worker.retrieval.loader import load_wording
from claims_worker.retrieval.search import hybrid_search
from claims_worker.retrieval.wordings import Wording, parse_wording

POLICIES = Path(__file__).resolve().parents[3] / "data" / "policies"
EMBEDDER = HashingEmbeddings()
MODEL = EMBEDDER.model_id


@pytest.fixture
def loaded(conn: psycopg.Connection) -> psycopg.Connection:
    conn.execute("DELETE FROM policy_wording")  # rolled back after the test
    for name in ("comprehensive-2025.md", "comprehensive-2026.md"):
        load_wording(conn, parse_wording(POLICIES / name), EMBEDDER, MODEL)
    return conn


def search(conn: psycopg.Connection, version: str, query: str) -> dict[str, str]:
    hits = hybrid_search(conn, EMBEDDER, MODEL, version, query)
    return {h.clause_no: h.body for h in hits}


def test_second_load_embeds_nothing(loaded: psycopg.Connection) -> None:
    stats = load_wording(loaded, parse_wording(POLICIES / "comprehensive-2026.md"), EMBEDDER, MODEL)
    assert (stats.embedded, stats.unchanged, stats.deleted) == (0, 19, 0)


def test_changed_and_removed_clauses(loaded: psycopg.Connection) -> None:
    wording = parse_wording(POLICIES / "comprehensive-2026.md")
    first = replace(wording.clauses[0], body=wording.clauses[0].body + " Extra sentence.")
    edited = replace(wording, clauses=(first, *wording.clauses[1:-1]))  # last one removed
    stats = load_wording(loaded, edited, EMBEDDER, MODEL)
    assert (stats.embedded, stats.unchanged, stats.deleted) == (1, 17, 1)


def test_two_versions_cannot_be_on_sale_on_the_same_day(loaded: psycopg.Connection) -> None:
    overlapping = Wording(
        version="COMP-2026B",
        product="comprehensive",
        title="Overlaps COMP-2026",
        valid_from=date(2026, 6, 1),
        valid_to=None,
        source_file="test",
    )
    with pytest.raises(psycopg.errors.ExclusionViolation):
        load_wording(loaded, overlapping, EMBEDDER, MODEL)


def test_finds_the_parked_car_clause_and_its_links(loaded: psycopg.Connection) -> None:
    hits = hybrid_search(
        loaded, EMBEDDER, MODEL, "COMP-2026", "another car hit my parked car and drove off"
    )
    numbers = [h.clause_no for h in hits]
    assert numbers[0] == "4.2"
    assert {"8.3", "6.1"} <= set(numbers)  # linked from 4.2
    # At most 8 found by search, plus any cover clause search did not find.
    assert len([h for h in hits if not h.found_by.startswith("always")]) <= 8
    assert all(h.found_by for h in hits)


def test_search_stays_in_one_wording_version(loaded: psycopg.Connection) -> None:
    old = search(loaded, "COMP-2025", "parked car hit, driver unknown")
    new = search(loaded, "COMP-2026", "parked car hit, driver unknown")
    assert "cannot be identified" in old["4.2"]
    assert "police report" in new["4.2"]


def test_exact_words_are_found(loaded: psycopg.Connection) -> None:
    assert "5.4" in search(loaded, "COMP-2026", "VAT")


def test_odd_input_is_safe(loaded: psycopg.Connection) -> None:
    # tsquery operators in user text must not break the query or change its meaning.
    assert search(loaded, "COMP-2026", "!(hail) & | :* <->") != {}
    assert search(loaded, "COMP-2026", "the and of") != {}  # only stop words
    assert search(loaded, "UNKNOWN", "hail") == {}


@pytest.mark.parametrize(
    "query",
    [
        "I drove into a pole and the front bumper broke.",
        "The road was icy, I slid and hit a fence.",
        "A deer ran out of the forest and I hit it.",
        "I scraped the side of the car on my garage wall while parking.",
        "I misjudged a turn and hit the kerb, the wheel and suspension are damaged.",
    ],
)
def test_ordinary_collisions_always_find_the_accidental_damage_clause(
    loaded: psycopg.Connection, query: str
) -> None:
    # Review finding: with the hashing embedder 4.1 was missing for 4 of 5 collisions.
    hits = hybrid_search(loaded, EMBEDDER, MODEL, "COMP-2026", query)
    found = {h.clause_no: h.found_by for h in hits}
    assert {"4.1", "4.2", "4.3", "4.4"} <= found.keys()
