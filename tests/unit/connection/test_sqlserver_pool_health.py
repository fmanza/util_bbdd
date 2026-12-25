"""CON-1 (10.2.0): los pools de SQL Server devuelven conexiones limpias y sustituyen las rotas. Sin servidor."""

from __future__ import annotations

import asyncio
import sys
import threading
import time

from types import SimpleNamespace
from typing import Any

import pytest

from util_bbdd.connection.sqlserver import (
    async_pool_connection_sqlserver as async_module,
    pool_connection_sqlserver as sync_module,
)
from util_bbdd.connection.sqlserver.async_pool_connection_sqlserver import AsyncSQLServerPool

NET = {"host": "h", "user": "u", "password": "p", "database": "d"}


class _Cursor:
    def __init__(self, connection: _Connection) -> None:
        self.connection = connection

    def execute(self, _sql: str) -> None:
        self.connection.pings += 1
        if self.connection.broken:
            raise OSError("cortada")

    def fetchall(self) -> list[Any]:
        return [(1,)]

    def close(self) -> None:
        return None


class _Connection:
    def __init__(self) -> None:
        self.broken = False
        self.closed = False
        self.rollbacks = 0
        self.pings = 0

    def cursor(self) -> _Cursor:
        return _Cursor(self)

    def rollback(self) -> None:
        if self.broken:
            raise OSError("cortada")
        self.rollbacks += 1

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    now = SimpleNamespace(value=1000.0)
    monkeypatch.setattr(sync_module, "time", SimpleNamespace(monotonic=lambda: now.value))
    return now


@pytest.fixture(autouse=True)
def fake_driver(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sync_module.PoolConnection, "_create_connection", lambda self: _Connection())


def _pool(**extra: Any) -> sync_module.PoolConnection:
    return sync_module.PoolConnection({**NET, "pool_size": 1, "max_overflow": 0, "pool_timeout": 5, **extra})


def test_returned_connection_has_no_open_transaction() -> None:
    pool = _pool()
    connection = pool.get_connection()
    pool.close_connection(connection)
    assert connection.rollbacks == 1
    assert pool.get_connection() is connection
    assert connection.pings == 0  # recién usada: no se comprueba


def test_connection_broken_while_in_use_is_replaced() -> None:
    pool = _pool()
    connection = pool.get_connection()
    connection.broken = True
    pool.close_connection(connection)
    assert connection.closed

    replacement = pool.get_connection()
    assert replacement is not connection
    assert pool._total_connections == 1


def test_connection_cut_while_idle_is_replaced(clock: SimpleNamespace) -> None:
    pool = _pool()
    connection = pool.get_connection()
    pool.close_connection(connection)
    connection.broken = True
    clock.value += sync_module._IDLE_CHECK_SECONDS

    assert pool.get_connection() is not connection
    assert connection.closed
    assert pool._total_connections == 1


def test_idle_connection_that_answers_is_kept_without_transaction(clock: SimpleNamespace) -> None:
    pool = _pool()
    clock.value += sync_module._IDLE_CHECK_SECONDS
    connection = pool.get_connection()
    assert (connection.pings, connection.rollbacks) == (1, 1)


@pytest.mark.parametrize(("recycle", "replaced"), [(60, True), (-1, False)])
def test_pool_recycle_limits_the_age(clock: SimpleNamespace, recycle: int, replaced: bool) -> None:
    pool = _pool(pool_recycle=recycle)
    connection = pool.get_connection()
    pool.close_connection(connection)
    clock.value += 61
    assert (pool.get_connection() is not connection) is replaced
    assert connection.closed is replaced


def test_waiting_thread_gets_a_replacement() -> None:
    pool = _pool()
    connection = pool.get_connection()
    received: list[Any] = []
    waiter = threading.Thread(target=lambda: received.append(pool.get_connection()))
    waiter.start()
    time.sleep(0.05)
    connection.broken = True
    pool.close_connection(connection)
    waiter.join(timeout=3)
    assert len(received) == 1
    assert received[0] is not connection


def test_failed_replacement_keeps_the_slot(monkeypatch: pytest.MonkeyPatch) -> None:
    pool = _pool()
    connection = pool.get_connection()
    connection.broken = True
    pool.close_connection(connection)

    def fail(self: Any) -> Any:
        raise OSError("servidor caído")

    with monkeypatch.context() as patch:
        patch.setattr(sync_module.PoolConnection, "_create_connection", fail)
        for _ in range(3):
            with pytest.raises(OSError, match="servidor caído"):
                pool.get_connection()

    assert isinstance(pool.get_connection(), _Connection)  # el servidor vuelve: el pool también
    assert pool._total_connections == 1


def test_broken_overflow_connection_frees_its_slot() -> None:
    pool = _pool(max_overflow=1)
    first, second = pool.get_connection(), pool.get_connection()
    pool.close_connection(first)
    second.broken = True
    pool.close_connection(second)
    assert second.closed
    assert pool._total_connections == 1


def test_close_ignores_the_slot_of_a_broken_connection() -> None:
    pool = _pool()
    connection = pool.get_connection()
    connection.broken = True
    pool.close_connection(connection)
    pool.close()
    assert not pool._created_at


def test_concurrent_use_never_exceeds_the_limit() -> None:
    pool = _pool(pool_size=2, max_overflow=1)
    in_use: set[int] = set()
    errors: list[str] = []
    lock = threading.Lock()

    def work(seed: int) -> None:
        for step in range(60):
            connection = pool.get_connection()
            with lock:
                if id(connection) in in_use or len(in_use) >= 3:
                    errors.append("repetida o de más")
                in_use.add(id(connection))
            connection.broken = (seed + step) % 5 == 0
            with lock:
                in_use.discard(id(connection))
            pool.close_connection(connection)

    threads = [threading.Thread(target=work, args=(seed,)) for seed in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)
    assert errors == []
    assert not pool._leased_connections
    assert 1 <= pool._total_connections <= 3


# --- async (aioodbc) ----------------------------------------------------------------------------------------------


class _AsyncConnection:
    def __init__(self, broken: bool = False, delay: float = 0) -> None:
        self.broken, self.delay = broken, delay
        self.closed = False
        self.rollbacks = 0

    async def rollback(self) -> None:
        await asyncio.sleep(self.delay)
        if self.broken:
            raise OSError("cortada")
        self.rollbacks += 1

    async def close(self) -> None:
        self.closed = True


class _AsyncPool:
    def __init__(self) -> None:
        self.released: list[Any] = []
        self.wakeups = 0

    async def release(self, connection: Any) -> None:
        self.released.append(connection)

    async def _wakeup(self) -> None:
        self.wakeups += 1


@pytest.mark.parametrize("broken", [False, True])
def test_async_release_rolls_back_or_closes(broken: bool) -> None:
    native, connection = _AsyncPool(), _AsyncConnection(broken=broken)
    asyncio.run(AsyncSQLServerPool(native, None).release(connection))
    assert native.released == [connection]
    assert (connection.rollbacks, connection.closed) == ((0, True) if broken else (1, False))
    assert native.wakeups == int(broken)  # quien espera tiene que enterarse del hueco


def test_async_release_survives_cancellation() -> None:
    native, connection = _AsyncPool(), _AsyncConnection(delay=0.05)

    async def run() -> None:
        task = asyncio.create_task(AsyncSQLServerPool(native, None).release(connection))
        await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())
    assert connection.rollbacks == 1
    assert native.released == [connection]


def test_async_rollback_that_never_answers_closes_the_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(async_module, "CLEANUP_TIMEOUT_SECONDS", 0.01)
    native, connection = _AsyncPool(), _AsyncConnection(delay=30)
    asyncio.run(AsyncSQLServerPool(native, None).release(connection))
    assert connection.closed
    assert native.released == [connection]


def test_async_pool_receives_pool_recycle(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    async def create_pool(**kwargs: Any) -> _AsyncPool:
        captured.update(kwargs)
        return _AsyncPool()

    monkeypatch.setitem(sys.modules, "aioodbc", SimpleNamespace(create_pool=create_pool))
    asyncio.run(AsyncSQLServerPool.create({**NET, "pool_recycle": 120}))
    assert captured["pool_recycle"] == 120


def test_connection_returned_while_the_pool_closes_is_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """``close()`` no la ve en la cola ni entre las prestadas mientras hace su ``rollback()``."""
    pool = _pool()
    connection = pool.get_connection()
    monkeypatch.setattr(connection, "rollback", pool.close)
    pool.close_connection(connection)
    assert connection.closed
    assert pool._available.empty()
