"""Pooled connections are pinged only after sitting idle."""

from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from nexctf.core.db import ping_idle_connections


@pytest.fixture
async def engine(worker_db_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(worker_db_url, pool_size=1, max_overflow=0)
    try:
        yield engine
    finally:
        await engine.dispose()


def _count_pings(engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch) -> list[int]:
    dialect = engine.sync_engine.dialect
    do_ping = dialect.do_ping
    pings: list[int] = []

    def _spy(conn: DBAPIConnection) -> bool:
        pings.append(1)
        return do_ping(conn)

    monkeypatch.setattr(dialect, "do_ping", _spy)
    return pings


async def _backend_pid(engine: AsyncEngine) -> int:
    async with engine.connect() as conn:
        return await conn.scalar(text("SELECT pg_backend_pid()"))


async def test_a_busy_pool_is_never_pinged(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    ping_idle_connections(engine, idle_seconds=60)
    pings = _count_pings(engine, monkeypatch)

    for _ in range(5):
        await _backend_pid(engine)

    assert pings == []


async def test_an_idle_connection_is_pinged_before_reuse(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    ping_idle_connections(engine, idle_seconds=0)
    pings = _count_pings(engine, monkeypatch)

    first = await _backend_pid(engine)
    second = await _backend_pid(engine)

    assert pings == [1]
    assert second == first


async def test_a_connection_that_died_while_idle_is_replaced(
    engine: AsyncEngine, worker_db_url: str
) -> None:
    ping_idle_connections(engine, idle_seconds=0)
    dead = await _backend_pid(engine)
    killer = create_async_engine(worker_db_url)
    try:
        async with killer.connect() as conn:
            await conn.execute(text("SELECT pg_terminate_backend(:pid)"), {"pid": dead})
    finally:
        await killer.dispose()

    assert await _backend_pid(engine) != dead
