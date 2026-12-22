"""Shared test setup for the worker.

Database tests use the same test database as the API tests and bring it to the latest
migration. Each test runs inside a transaction that is rolled back at the end, so tests
never see each other's data (like a TransactionScope that is never completed in .NET).
"""

import os
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config

REPO = Path(__file__).resolve().parents[3]
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://claims:claims@localhost:5432/claims_test"
)


@pytest.fixture(scope="session")
def migrated() -> None:
    os.environ["DATABASE_URL"] = TEST_DATABASE_URL  # read by the API's alembic env.py
    command.upgrade(Config(str(REPO / "services" / "api" / "alembic.ini")), "head")


@pytest.fixture
def conn(migrated: None) -> Iterator[psycopg.Connection]:
    url = TEST_DATABASE_URL.replace("postgresql+psycopg://", "postgresql://", 1)
    with psycopg.connect(url) as connection:
        yield connection
        connection.rollback()


PSYCOPG_TEST_URL = TEST_DATABASE_URL.replace("postgresql+psycopg://", "postgresql://", 1)


@pytest.fixture(scope="session")
def wordings_loaded(migrated: None) -> str:
    """Policy clauses committed in the test database, for steps that open their own
    connections. Returns the psycopg connection URL."""
    from claims_worker.retrieval.loader import load_directory
    from claims_worker.settings import WorkerSettings

    load_directory(WorkerSettings(database_url=PSYCOPG_TEST_URL, embedding_provider="hashing"))
    return PSYCOPG_TEST_URL
