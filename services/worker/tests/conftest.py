"""Shared test setup for the worker.

Database tests use the same test database as the API tests and bring it to the latest
migration. A test with ``conn`` runs inside a transaction that is rolled back at the end, so
such tests never see each other's data (like a TransactionScope that is never completed in
.NET). A test with ``api`` commits, like the real API and worker, and starts without claims.
"""

import os
import tempfile
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fake_sign_in import use_fake_sign_in
from fastapi.testclient import TestClient

from claims_api.main import app
from claims_worker import runner
from claims_worker.retrieval.loader import load_directory
from claims_worker.settings import WorkerSettings

use_fake_sign_in()  # the API accepts "Bearer dev-ana" in these tests, without Keycloak
REPO = Path(__file__).resolve().parents[3]
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://claims:claims@localhost:5432/claims_test"
)
# The API and the worker share one folder, as they share a volume in Docker.
os.environ.setdefault("FILES_DIR", tempfile.mkdtemp(prefix="claims-files-"))
PSYCOPG_TEST_URL = TEST_DATABASE_URL.replace("postgresql+psycopg://", "postgresql://", 1)


@pytest.fixture(scope="session")
def migrated() -> None:
    os.environ["DATABASE_URL"] = TEST_DATABASE_URL  # read by Alembic and by the API
    command.upgrade(Config(str(REPO / "services" / "api" / "alembic.ini")), "head")


@pytest.fixture
def conn(migrated: None) -> Iterator[psycopg.Connection]:
    with psycopg.connect(PSYCOPG_TEST_URL) as connection:
        yield connection
        connection.rollback()


@pytest.fixture(scope="session")
def wordings_loaded(migrated: None) -> str:
    """Policy clauses committed in the test database, for steps that open their own
    connections. Returns the psycopg connection URL."""
    load_directory(WorkerSettings(database_url=PSYCOPG_TEST_URL, embedding_provider="hashing"))
    return PSYCOPG_TEST_URL


@pytest.fixture
def api(wordings_loaded: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """The real API on the test database, signed in as Ana, the customer. Staff calls pass
    the STAFF headers from workflow_helpers.py."""
    with psycopg.connect(wordings_loaded) as conn:
        conn.execute("TRUNCATE claim CASCADE")  # jobs, lines, decisions of earlier runs
    # A failed job waits 30 s before its next attempt; tests don't.
    monkeypatch.setattr(runner, "RETRY_DELAY_SECONDS", 0)
    with TestClient(app, headers={"Authorization": "Bearer dev-ana"}) as client:
        yield client
