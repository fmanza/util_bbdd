"""Ejecutor de aioodbc: nunca dos operaciones a la vez en una conexión, y cancelar interrumpe la consulta."""

from __future__ import annotations

import asyncio
import sys
import threading
import time

from functools import partial
from typing import Any

import pytest

from util_bbdd.connection.sqlserver import _statement_turns
from util_bbdd.connection.sqlserver._statement_turns import STATEMENT_TURNS, StatementTurns
from util_bbdd.connection.sqlserver.async_connection_sqlserver import AsyncSQLServerConnection
from util_bbdd.connection.sqlserver.async_pool_connection_sqlserver import AsyncSQLServerPool
from util_bbdd.executors import _transaction
from util_bbdd.executors.async_query_executor import AsyncQueryExecutor
from util_bbdd.managers._catalog_executor import AsyncManagerCatalogExecutor

LIMIT = 5.0


class _Connection:
    def __init__(self) -> None:
        self.running = 0
        self.overlaps = 0
        self.events: list[str] = []

    def work(self, name: str, wait: threading.Event | None = None) -> str:
        self.running += 1
        self.overlaps += self.running > 1
        if wait is not None:
            wait.wait(LIMIT)
        self.events.append(name)
        self.running -= 1
        return name

    def rollback(self) -> None:
        self.work("rollback")


class _Cursor:
    def __init__(self, connection: _Connection, *, ignored_cancels: int = 0) -> None:
        self.connection = connection
        self.started = threading.Event()
        self.stop = threading.Event()
        self.cancels = 0
        self._ignored = ignored_cancels

    def execute(self, sql: str) -> str:
        self.started.set()
        return self.connection.work(sql, self.stop)

    def cancel(self) -> None:
        self.cancels += 1
        if self.cancels > self._ignored:
            self.stop.set()

    def close(self) -> None:
        self.started.set()
        self.connection.work("close", self.stop)


_Connection.__module__ = _Cursor.__module__ = "pyodbc"


@pytest.fixture
def turns() -> Any:
    executor = StatementTurns()
    yield executor
    assert executor._waiting == {}  # no se guarda nada de las conexiones que ya no trabajan
    executor.shutdown()


async def _cancel_while_running(turns: StatementTurns, cursor: _Cursor, function: Any) -> None:
    loop = asyncio.get_running_loop()
    future = loop.run_in_executor(turns, function)
    assert await asyncio.to_thread(cursor.started.wait, LIMIT)
    future.cancel()


def test_cancelling_interrupts_the_statement_and_close_waits_for_it(turns: StatementTurns) -> None:
    connection = _Connection()
    cursor = _Cursor(connection)

    async def main() -> None:
        await _cancel_while_running(turns, cursor, partial(cursor.execute, "SELECT 1"))
        loop = asyncio.get_running_loop()
        await asyncio.gather(
            loop.run_in_executor(turns, cursor.close), loop.run_in_executor(turns, connection.rollback)
        )

    asyncio.run(main())
    assert cursor.cancels == 1
    assert connection.events == ["SELECT 1", "close", "rollback"]
    assert connection.overlaps == 0


def test_cancel_is_repeated_if_the_driver_missed_it(turns: StatementTurns, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_statement_turns, "_CANCEL_AGAIN_SECONDS", 0.01)
    cursor = _Cursor(_Connection(), ignored_cancels=2)

    async def main() -> None:
        await _cancel_while_running(turns, cursor, partial(cursor.execute, "SELECT 1"))
        await asyncio.get_running_loop().run_in_executor(turns, cursor.connection.rollback)

    asyncio.run(main())
    assert cursor.cancels == 3


def test_a_blocked_cancel_does_not_stop_the_event_loop(turns: StatementTurns) -> None:
    """Sin respuesta del servidor, ``Cursor.cancel()`` no vuelve: medido con el ODBC Driver 18."""
    unblock = threading.Event()

    class _Unreachable(_Cursor):
        def cancel(self) -> None:
            unblock.wait(LIMIT)
            super().cancel()

    _Unreachable.__module__ = "pyodbc"
    cursor = _Unreachable(_Connection())

    async def main() -> float:
        start = time.monotonic()
        await _cancel_while_running(turns, cursor, partial(cursor.execute, "SELECT 1"))
        elapsed = time.monotonic() - start
        unblock.set()
        await asyncio.get_running_loop().run_in_executor(turns, cursor.connection.rollback)
        return elapsed

    assert asyncio.run(main()) < LIMIT / 2


def test_closing_a_cursor_is_never_interrupted(turns: StatementTurns) -> None:
    cursor = _Cursor(_Connection())

    async def main() -> None:
        await _cancel_while_running(turns, cursor, cursor.close)
        cursor.stop.set()
        await asyncio.get_running_loop().run_in_executor(turns, cursor.connection.rollback)

    asyncio.run(main())
    assert cursor.cancels == 0


def test_an_operation_cancelled_while_waiting_does_not_run(turns: StatementTurns) -> None:
    connection = _Connection()
    first, second = _Cursor(connection), _Cursor(connection)
    running = turns.submit(first.execute, "a")
    waiting = turns.submit(second.execute, "b")
    assert waiting.cancel()
    first.stop.set()
    assert running.result(LIMIT) == "a"
    turns.submit(connection.rollback).result(LIMIT)
    assert connection.events == ["a", "rollback"]


def test_different_connections_work_at_the_same_time(turns: StatementTurns) -> None:
    one, two = _Cursor(_Connection()), _Cursor(_Connection())
    futures = [turns.submit(one.execute, "a"), turns.submit(two.execute, "b")]
    assert one.started.wait(LIMIT) and two.started.wait(LIMIT)
    one.stop.set()
    two.stop.set()
    assert [future.result(LIMIT) for future in futures] == ["a", "b"]


def test_a_large_pool_works_at_the_same_time(turns: StatementTurns) -> None:
    """Con el tope por defecto de ``ThreadPoolExecutor`` (32 como mucho) las demás conexiones esperarían."""
    cursors = [_Cursor(_Connection()) for _ in range(60)]
    futures = [turns.submit(cursor.execute, "a") for cursor in cursors]
    assert all(cursor.started.wait(LIMIT / 2) for cursor in cursors)
    for cursor in cursors:
        cursor.stop.set()
    assert [future.result(LIMIT) for future in futures] == ["a"] * 60


def test_errors_reach_the_caller_and_the_next_operation_runs(turns: StatementTurns) -> None:
    connection = _Connection()
    with pytest.raises(TypeError):
        turns.submit(_Cursor(connection).execute).result(LIMIT)
    turns.submit(connection.rollback).result(LIMIT)
    assert turns.submit(lambda: 7).result(LIMIT) == 7  # sin conexión, como ``pyodbc.connect``


def test_connection_and_pool_use_it(monkeypatch: pytest.MonkeyPatch) -> None:
    used: list[Any] = []

    class _Aioodbc:
        async def connect(self, **kwargs: Any) -> Any:
            used.append(kwargs["executor"])

        async def create_pool(self, **kwargs: Any) -> Any:
            used.append(kwargs["executor"])

    monkeypatch.setitem(sys.modules, "aioodbc", _Aioodbc())
    params = {
        "host": "h",
        "user": "u",
        "password": "p",
        "database": "d",
        "odbc_driver": "ODBC Driver 18 for SQL Server",
    }
    asyncio.run(AsyncSQLServerConnection.connect(params))
    asyncio.run(AsyncSQLServerPool.create(params))
    assert used == [STATEMENT_TURNS, STATEMENT_TURNS]


def test_cleanup_does_not_wait_forever_for_the_cursor(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sin red, la consulta interrumpida puede no acabar nunca."""
    monkeypatch.setattr(_transaction, "CLEANUP_TIMEOUT_SECONDS", 0.05)
    released: list[Any] = []

    class _Conn:
        pass

    class _Stuck:
        async def close(self) -> None:
            await asyncio.sleep(60)

    _Conn.__module__ = "aioodbc.connection"

    async def _provide() -> Any:
        return None

    async def _release(connection: Any) -> None:
        released.append(connection)

    executor = AsyncQueryExecutor(_provide, _release)
    start = time.monotonic()
    asyncio.run(executor._cleanup_cursor_and_connection(True, _Stuck(), _Conn()))
    assert len(released) == 1
    assert time.monotonic() - start < LIMIT


def test_reading_the_catalog_can_be_cancelled_without_a_server(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_transaction, "CLEANUP_TIMEOUT_SECONDS", 0.05)
    released: list[Any] = []

    class _StuckCursor:
        async def execute(self, *_: Any) -> None:
            await asyncio.sleep(60)

        async def close(self) -> None:
            await asyncio.sleep(60)

    class _Conn:
        async def cursor(self) -> Any:
            return _StuckCursor()

    _Conn.__module__ = "aioodbc.connection"

    async def _provide() -> Any:
        return _Conn()

    async def _release(connection: Any) -> None:
        released.append(connection)

    async def main() -> None:
        task = asyncio.create_task(AsyncManagerCatalogExecutor(_provide, _release).fetch_all("SELECT 1", {}))
        await asyncio.sleep(0.1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(asyncio.shield(task), LIMIT)

    asyncio.run(main())
    assert len(released) == 1
