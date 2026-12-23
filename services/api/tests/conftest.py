"""Shared test setup for the API.

The tests run against a real PostgreSQL with pgvector, as in production, because a fake
database hides real errors (types, constraints, sequences). Point TEST_DATABASE_URL at an
empty database; the default matches the database started by compose.yaml.
"""

import os
import tempfile
from collections.abc import Iterator

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://claims:claims@localhost:5432/claims_test"
)
# Settings are read from the environment, so set it before the app is imported.
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["FILES_DIR"] = tempfile.mkdtemp(prefix="claims-files-")

from fake_sign_in import use_fake_sign_in  # noqa: E402

from claims_api import config, db  # noqa: E402
from claims_api.main import app  # noqa: E402

use_fake_sign_in()
ALEMBIC_INI = os.path.join(os.path.dirname(__file__), "..", "alembic.ini")


@pytest.fixture(scope="session", autouse=True)
def migrated_database() -> Iterator[None]:
    """Start every test run from an empty schema, then apply all migrations."""
    config.get_settings.cache_clear()
    db.get_engine.cache_clear()
    engine = create_engine(TEST_DATABASE_URL)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    engine.dispose()
    command.upgrade(Config(ALEMBIC_INI), "head")
    yield


def as_user(name: str) -> dict[str, str]:
    """The header a test user sends (see support/fake_sign_in.py)."""
    return {"Authorization": f"Bearer dev-{name}"}


@pytest.fixture
def client() -> Iterator[TestClient]:
    """An HTTP client that calls the app in-process, signed in as Ana (customer)."""
    with TestClient(app, headers=as_user("ana")) as test_client:
        yield test_client
    with db.get_engine().begin() as conn:
        conn.execute(text("TRUNCATE claim CASCADE"))


@pytest.fixture
def staff() -> Iterator[TestClient]:
    """Signed in as Adrian (claims handler)."""
    with TestClient(app, headers=as_user("adrian")) as test_client:
        yield test_client
