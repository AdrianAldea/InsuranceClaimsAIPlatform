"""Creates Grafana's database user, which can read numbers but no personal data.

    uv run python -m claims_api.grafana_user        (with GRAFANA_DB_PASSWORD set)

It runs after the migrations, every time, so a new password or a new column in the list
below takes effect at the next start. The list is the whole permission: Grafana may read
these columns and nothing else. It cannot read a claim's description, an uploaded file, a
letter, a model's explanation, a person's name or an error text, whatever somebody types in a
dashboard. PostgreSQL enforces it, not Grafana.

A script and not a migration, because the password comes from the environment and a database
user belongs to the server, not to one database.
"""

from __future__ import annotations

import os
import sys

import psycopg
from psycopg import sql

from claims_api.config import get_settings

USER = "grafana"
READABLE = {
    "claim": ["id", "status", "created_at", "updated_at"],
    "claim_job": [
        "id", "claim_id", "kind", "status", "attempts", "run_after", "created_at", "locked_at",
    ],
    "agent_run": [
        "id", "claim_id", "step", "model", "input_tokens", "output_tokens", "duration_ms", "ok",
        "created_at",
    ],
    "recommendation": ["id", "claim_id", "version", "answer", "decided_by_role", "created_at"],
    "decision": [
        "id", "claim_id", "recommendation_version", "role", "action", "reason_code", "created_at",
    ],
}  # fmt: skip


def create_user(conn: psycopg.Connection, password: str) -> None:
    """Safe to run again. The caller commits, so all of it happens or none."""
    user = sql.Identifier(USER)
    if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (USER,)).fetchone():
        conn.execute(sql.SQL("CREATE ROLE {}").format(user))
    conn.execute(
        sql.SQL("ALTER ROLE {} LOGIN PASSWORD {} CONNECTION LIMIT 10").format(
            user, sql.Literal(password)
        )
    )
    # A slow query in a dashboard must not hold up the claims.
    conn.execute(sql.SQL("ALTER ROLE {} SET statement_timeout = '10s'").format(user))
    conn.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(user))
    conn.execute(sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {}").format(user))
    for table, columns in READABLE.items():
        conn.execute(
            sql.SQL("GRANT SELECT ({}) ON {} TO {}").format(
                sql.SQL(", ").join(map(sql.Identifier, columns)), sql.Identifier(table), user
            )
        )


def main() -> None:
    password = os.environ.get("GRAFANA_DB_PASSWORD")
    if not password:
        sys.exit("set GRAFANA_DB_PASSWORD")
    url = get_settings().database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    with psycopg.connect(url) as conn:
        create_user(conn, password)
    print(f"database user {USER!r} is ready")


if __name__ == "__main__":
    main()
