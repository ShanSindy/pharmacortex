from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from . import settings


@lru_cache
def engine() -> Engine:
    return create_engine(settings.database_url(), pool_size=5, max_overflow=5, pool_pre_ping=True, pool_timeout=10,
                         connect_args={"options": "-c statement_timeout=15000 -c idle_in_transaction_session_timeout=30000"})


@lru_cache
def _factory() -> sessionmaker[Session]:
    return sessionmaker(engine(), expire_on_commit=False)


def get_session() -> Iterator[Session]:
    with _factory()() as s:
        yield s


def session() -> Session:
    return _factory()()
