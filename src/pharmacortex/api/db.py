from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from functools import lru_cache
from typing import Any

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from . import settings

SLOW_HOLD_SECONDS = 5.0      # half the pool's wait: a connection held this long is on the way to exhausting it
log = logging.getLogger("pharmacortex.db")


@lru_cache
def engine() -> Engine:
    built = create_engine(settings.database_url(), pool_size=5, max_overflow=5, pool_pre_ping=True, pool_timeout=10,
                          connect_args={"options": "-c statement_timeout=15000 -c idle_in_transaction_session_timeout=30000"})
    answer_in_utc(built)
    watch_holds(built)
    return built


def answer_in_utc(engine: Engine) -> None:
    """The pages print "UTC" after the times they are sent. Set on the open connection, because a PGTZ variable in the server's environment would
    override a start-up option."""
    @event.listens_for(engine, "connect")
    def set_zone(connection: Any, record: Any) -> None:
        with connection.cursor() as cursor:
            cursor.execute("set timezone to 'UTC'")
        connection.commit()      # a later rollback must not undo it


def watch_holds(engine: Engine) -> None:
    """Log connections held too long: how long and the pool's counts, never statements or parameters."""
    @event.listens_for(engine, "checkout")
    def taken(connection: Any, record: Any, proxy: Any) -> None:
        record.info["taken"] = time.monotonic()

    @event.listens_for(engine, "checkin")
    def returned(connection: Any, record: Any) -> None:
        taken_at = record.info.pop("taken", None)
        if taken_at is not None and (held := time.monotonic() - taken_at) >= SLOW_HOLD_SECONDS:
            log.warning("a database connection was held for %.1f s (%s)", held, engine.pool.status())


@lru_cache
def _factory() -> sessionmaker[Session]:
    return sessionmaker(engine(), expire_on_commit=False)


def get_session() -> Iterator[Session]:
    with _factory()() as s:
        yield s


def session() -> Session:
    return _factory()()
