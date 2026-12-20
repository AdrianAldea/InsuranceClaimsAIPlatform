"""Load policy wordings into PostgreSQL: one row per wording, one row per clause.

Run it after changing a file in data/policies (docker compose must be running)::

    uv run python -m claims_worker.retrieval.loader

Loading is idempotent, like an EF Core seed that checks before inserting: a clause whose
text and embedding model have not changed keeps its stored vector, so running the loader
twice costs nothing the second time. Clauses removed from a file are deleted.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import psycopg
from langchain_core.embeddings import Embeddings

from claims_worker.llm import embedding_model_id, get_embeddings
from claims_worker.retrieval.wordings import Wording, parse_wording
from claims_worker.settings import WorkerSettings, get_settings

DEFAULT_DIR = Path(__file__).resolve().parents[5] / "data" / "policies"


@dataclass(frozen=True)
class LoadStats:
    version: str
    embedded: int
    unchanged: int
    deleted: int


def load_wording(
    conn: psycopg.Connection, wording: Wording, embeddings: Embeddings, model_id: str
) -> LoadStats:
    """Insert or update one wording and its clauses, in the caller's transaction."""
    conn.execute(
        """
        INSERT INTO policy_wording (version, product, title, valid_from, valid_to, source_file)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (version) DO UPDATE SET product = EXCLUDED.product,
            title = EXCLUDED.title, valid_from = EXCLUDED.valid_from,
            valid_to = EXCLUDED.valid_to, source_file = EXCLUDED.source_file
        """,
        (
            wording.version,
            wording.product,
            wording.title,
            wording.valid_from,
            wording.valid_to,
            wording.source_file,
        ),
    )
    stored: dict[str, str] = dict(
        conn.execute(
            "SELECT clause_no, content_hash FROM policy_clause WHERE wording_version = %s",
            (wording.version,),
        ).fetchall()
    )

    changed = [c for c in wording.clauses if stored.get(c.clause_no) != c.content_hash(model_id)]
    # One call for all changed clauses: embedding APIs are much faster in batches.
    vectors = embeddings.embed_documents([c.embedding_text for c in changed]) if changed else []
    for clause, vector in zip(changed, vectors, strict=True):
        conn.execute(
            """
            INSERT INTO policy_clause (wording_version, clause_no, title, kind, section, body,
                context_header, refers_to, content_hash, embedding_model, embedding)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::vector)
            ON CONFLICT (wording_version, clause_no) DO UPDATE SET title = EXCLUDED.title,
                kind = EXCLUDED.kind, section = EXCLUDED.section, body = EXCLUDED.body,
                context_header = EXCLUDED.context_header, refers_to = EXCLUDED.refers_to,
                content_hash = EXCLUDED.content_hash,
                embedding_model = EXCLUDED.embedding_model, embedding = EXCLUDED.embedding
            """,
            (
                wording.version,
                clause.clause_no,
                clause.title,
                clause.kind,
                clause.section,
                clause.body,
                clause.context_header,
                list(clause.refers_to),
                clause.content_hash(model_id),
                model_id,
                vector,
            ),
        )

    keep = [c.clause_no for c in wording.clauses]
    deleted = conn.execute(
        "DELETE FROM policy_clause WHERE wording_version = %s AND NOT (clause_no = ANY(%s))",
        (wording.version, keep),
    ).rowcount
    return LoadStats(wording.version, len(changed), len(wording.clauses) - len(changed), deleted)


def load_directory(
    settings: WorkerSettings, directory: Path = DEFAULT_DIR, embeddings: Embeddings | None = None
) -> list[LoadStats]:
    """Load every wording file in ``directory`` in one transaction: all or nothing."""
    wordings = [parse_wording(p) for p in sorted(directory.glob("*.md")) if p.name != "README.md"]
    embeddings = embeddings or get_embeddings(settings)
    model_id = embedding_model_id(settings)
    with psycopg.connect(settings.psycopg_url) as conn:  # commits on success
        return [load_wording(conn, w, embeddings, model_id) for w in wordings]


def main() -> None:
    directory = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_DIR
    settings = get_settings()
    print(f"Embedding model: {embedding_model_id(settings)}")
    for stats in load_directory(settings, directory):
        print(
            f"{stats.version}: {stats.embedded} embedded, {stats.unchanged} unchanged, "
            f"{stats.deleted} deleted"
        )


if __name__ == "__main__":
    main()
