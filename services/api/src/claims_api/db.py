"""Database engine and one session per HTTP request."""

from collections.abc import Iterator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from claims_api.config import get_settings


class Base(DeclarativeBase):
    """Base class for all tables. Alembic reads ``Base.metadata`` to compare schemas."""


@lru_cache
def get_engine() -> Engine:
    # pool_pre_ping checks a pooled connection before use, so a database restart
    # does not surface as an error on the next request.
    return create_engine(get_settings().database_url, pool_pre_ping=True)


@lru_cache
def session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


def get_session() -> Iterator[Session]:
    """FastAPI dependency: opens a session for one request and always closes it.

    ``yield`` hands the session to the endpoint; the code after it runs when the request
    ends, even after an error. Same idea as a scoped ``DbContext`` in ASP.NET Core.
    """
    session = session_factory()()
    try:
        yield session
    finally:
        session.close()


# FastAPI's dependency injection: an endpoint parameter ``session: SessionDep`` is filled by
# calling ``get_session`` for every request.
SessionDep = Annotated[Session, Depends(get_session)]
