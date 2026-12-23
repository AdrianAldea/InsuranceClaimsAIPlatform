"""Grafana's database user: every query of the dashboards works, and nothing personal does."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
import yaml
from psycopg import sql
from psycopg.conninfo import make_conninfo

from claims_api import db
from claims_api.grafana_user import READABLE, create_user

GRAFANA = Path(__file__).resolve().parents[3] / "infra/helm/claims/files/grafana"


@pytest.fixture(scope="module")
def grafana() -> Iterator[psycopg.Connection[Any]]:
    url = db.get_engine().url.set(drivername="postgresql").render_as_string(hide_password=False)
    with psycopg.connect(url) as owner:
        create_user(owner, "first")
        create_user(owner, "second")  # again, with a new password
    with psycopg.connect(make_conninfo(url, user="grafana", password="second")) as conn:  # noqa: S106
        conn.autocommit = True
        yield conn


@pytest.mark.parametrize(
    "query",
    [
        "SELECT description FROM claim",
        "SELECT policy_number FROM claim",
        "SELECT decision_letter FROM claim",
        "SELECT * FROM claim",
        "SELECT content FROM claim_file",
        "SELECT payload FROM claim_job",
        "SELECT last_error FROM claim_job",
        "SELECT coverage FROM recommendation",
        "SELECT reason FROM decision",
        "SELECT user_name FROM decision",
        "SELECT actor FROM audit_event",
        "SELECT name FROM person",
        "UPDATE claim SET status = 'approved'",
        "DELETE FROM claim_job",
    ],
)
def test_nothing_personal_and_no_changes(grafana: psycopg.Connection[Any], query: str) -> None:
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        grafana.execute(sql.SQL(query))


def queries() -> dict[str, str]:
    """Every SQL text in the dashboards and the alert rules, by title."""
    found = {}
    for file in GRAFANA.glob("dashboards/*.json"):
        for panel in json.loads(file.read_text("utf-8"))["panels"]:
            for target in panel.get("targets", []):
                found[f"panel: {panel['title']} {target['refId']}"] = target["rawSql"]
    for file in GRAFANA.glob("alerting/*.yaml"):
        for group in yaml.safe_load(file.read_text("utf-8")).get("groups", []):
            for rule in group["rules"]:
                for part in rule["data"]:
                    if text := part["model"].get("rawSql"):
                        # In this file "$$" stands for "$" (Grafana fills in "$VARIABLES").
                        found[f"alert: {rule['title']}"] = text.replace("$$", "$")
    return found


def without_macros(query: str) -> str:
    """Grafana replaces its macros before it sends a query; this does the same."""
    query = re.sub(
        r"\$__timeFilter\(([^)]+)\)", r"\1 BETWEEN now() - interval '1 day' AND now()", query
    )
    return re.sub(r"\$__timeGroupAlias\(([^,]+),[^)]*\)", r"date_trunc('hour', \1) AS time", query)


@pytest.mark.parametrize("title", queries())
def test_every_query_works_with_only_these_columns(
    grafana: psycopg.Connection[Any], title: str
) -> None:
    query = without_macros(queries()[title])
    assert "$__" not in query, "a macro that without_macros does not know"
    grafana.execute(sql.SQL(query))


def test_the_readable_tables_exist_in_the_models() -> None:
    assert READABLE.keys() <= db.Base.metadata.tables.keys()
