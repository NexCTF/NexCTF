import time

from fastapi_toolsets.db import Database
from sqlalchemy import event
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.exc import DisconnectionError
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.pool import ConnectionPoolEntry, PoolProxiedConnection

from nexctf.core.config import settings

_CHECKED_IN_AT = "nexctf_checked_in_at"


def ping_idle_connections(engine: AsyncEngine, idle_seconds: float) -> None:
    """Ping a pooled connection on checkout only after *idle_seconds* unused.

    Replaces ``pool_pre_ping``: the asyncpg dialect pings inside a transaction
    it rolls back, so pinging every checkout costs a ROLLBACK and three round
    trips per session. A busy pool's connections are never idle that long; a
    dead one (say, after a database restart) is replaced before use.
    """
    sync_engine = engine.sync_engine

    @event.listens_for(sync_engine, "checkin")
    def _stamp(_conn: DBAPIConnection | None, record: ConnectionPoolEntry) -> None:
        record.info[_CHECKED_IN_AT] = time.monotonic()

    @event.listens_for(sync_engine, "checkout")
    def _ping(
        conn: DBAPIConnection,
        record: ConnectionPoolEntry,
        _proxy: PoolProxiedConnection,
    ) -> None:
        checked_in_at = record.info.get(_CHECKED_IN_AT)
        if checked_in_at is None or time.monotonic() - checked_in_at < idle_seconds:
            return
        try:
            alive = sync_engine.dialect.do_ping(conn)
        except Exception as exc:
            # The pool discards the connection and checks out another.
            raise DisconnectionError() from exc
        if not alive:
            raise DisconnectionError()


def _database(pool_size: int, max_overflow: int) -> Database:
    database = Database(
        str(settings.SQLALCHEMY_DATABASE_URI),
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_timeout=settings.POSTGRES_POOL_TIMEOUT,
    )
    ping_idle_connections(database.engine, settings.POSTGRES_PING_AFTER_IDLE)
    return database


db = _database(settings.POSTGRES_POOL_SIZE, settings.POSTGRES_MAX_OVERFLOW)

# Pool for the auth validators' sessions, separate from the request sessions'.
auth_db = _database(
    settings.POSTGRES_AUTH_POOL_SIZE, settings.POSTGRES_AUTH_MAX_OVERFLOW
)

# Session context manager for code outside request handlers (CLI, worker,
# background tasks). Also referenced by [tool.fastapi-toolsets] db_context.
get_db_context = db.session
get_auth_db_context = auth_db.session
