"""COR-07: ``read_only=True`` y una lectura de catálogo que falla no deshacen los cambios sin confirmar del usuario."""

from __future__ import annotations

import asyncio
import sqlite3
import time

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from util_bbdd import AsyncDatabaseManager, SyncDatabaseManager
from util_bbdd.exceptions import DatabaseOperationError, MetadataError, QueryTimeoutError
from util_bbdd.executors._transaction import has_pending_changes
from util_bbdd.executors.async_query_executor import AsyncQueryExecutor
from util_bbdd.executors.sync_query_executor import SyncQueryExecutor
from util_bbdd.managers._catalog_executor import AsyncManagerCatalogExecutor, ManagerCatalogExecutor

pytestmark = pytest.mark.unit

COUNT = "SELECT COUNT(*) FROM t"


@pytest.mark.parametrize("use_pool", [True, False])
def test_sync_rejects_and_keeps_the_pending_row(tmp_path: Path, use_pool: bool) -> None:
    with SyncDatabaseManager("sqlite", {"database": str(tmp_path / "a.db")}, use_pool=use_pool) as manager:
        manager.execute_custom_many("CREATE TABLE t (id INTEGER)")
        manager.execute_custom_many("BEGIN")
        manager.execute_custom_many("INSERT INTO t VALUES (1)")

        with pytest.raises(DatabaseOperationError) as raised:
            manager.execute_custom_result(COUNT, read_only=True)
        assert raised.value.code == "READ_ONLY_PENDING_CHANGES"
        assert manager.execute_custom_one(COUNT) == (1,)

        manager.execute_custom_many("COMMIT")
        assert manager.execute_custom_one(COUNT, read_only=True) == (1,)
        assert manager.execute_custom_one(COUNT, read_only=True) == (1,)  # la primera no deja nada pendiente


@pytest.mark.parametrize("use_pool", [True, False])
def test_async_rejects_and_keeps_the_pending_row(tmp_path: Path, use_pool: bool) -> None:
    async def _scenario() -> None:
        async with AsyncDatabaseManager("sqlite", {"database": str(tmp_path / "a.db")}, use_pool=use_pool) as manager:
            await manager.execute_custom_many("CREATE TABLE t (id INTEGER)")
            await manager.execute_custom_many("BEGIN")
            await manager.execute_custom_many("INSERT INTO t VALUES (1)")

            with pytest.raises(DatabaseOperationError) as raised:
                await manager.execute_custom_result(COUNT, read_only=True)
            assert raised.value.code == "READ_ONLY_PENDING_CHANGES"
            assert await manager.execute_custom_one(COUNT) == (1,)

            await manager.execute_custom_many("COMMIT")
            assert await manager.execute_custom_one(COUNT, read_only=True) == (1,)

    asyncio.run(_scenario())


def _pending_sqlite() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:", isolation_level=None)
    connection.execute("CREATE TABLE t (id INTEGER)")
    connection.execute("BEGIN")
    connection.execute("INSERT INTO t VALUES (1)")
    return connection


def test_a_timeout_before_starting_does_not_roll_back() -> None:
    """El plazo puede vencer al recibir la conexión: el cierre de la lectura deshacía una transacción que no era suya."""
    connection = _pending_sqlite()

    def _slow_provider() -> sqlite3.Connection:
        time.sleep(0.05)
        return connection

    executor = SyncQueryExecutor(_slow_provider, lambda _c: None)
    with pytest.raises(QueryTimeoutError):
        executor.execute_custom_many(COUNT, timeout=0.01, read_only=True, db_type="sqlite")

    assert connection.execute(COUNT).fetchone() == (1,)


# --- drivers simulados ----------------------------------------------------------------------------------------------


class _Postgresql:
    """psycopg: ``status`` es su ``TransactionStatus``; ``written``, si ``txid_current_if_assigned()`` tiene valor."""

    def __init__(self, status: int, *, written: bool = False, version: int = 170000) -> None:
        self.info = SimpleNamespace(transaction_status=status, server_version=version)
        self._written = written
        self.executed: list[str] = []
        self.rollbacks = 0

    def cursor(self) -> Any:
        def _execute(sql: str, *_: Any) -> None:
            self.executed.append(sql)
            if "missing" in sql:
                raise RuntimeError("no existe")

        return SimpleNamespace(execute=_execute, fetchone=lambda: (1,) if self._written else None, close=lambda: None)

    def rollback(self) -> None:
        self.rollbacks += 1


_Postgresql.__module__ = "psycopg"


@pytest.mark.parametrize(
    ("status", "written", "pending", "queries"),
    [
        pytest.param(0, False, False, 0, id="sin-transaccion"),
        pytest.param(2, False, False, 1, id="solo-lecturas"),
        pytest.param(2, True, True, 1, id="con-cambios"),
        pytest.param(3, True, False, 0, id="abortada"),
    ],
)
def test_postgresql_distinguishes_reading_from_writing(status: int, written: bool, pending: bool, queries: int) -> None:
    connection = _Postgresql(status, written=written)

    assert has_pending_changes(connection) is pending
    assert len(connection.executed) == queries  # sin transacción abierta no cuesta ninguna consulta


@pytest.mark.parametrize(
    ("driver", "state", "pending"),
    [
        pytest.param("pymysql.connections", {"server_status": 0x0003}, True, id="mysql-con-cambios"),
        pytest.param("pymysql.connections", {"server_status": 0x0002}, False, id="mysql-sin-transaccion"),
        pytest.param("aiomysql.connection", {"server_status": 0x0001}, True, id="aiomysql"),
        pytest.param("oracledb.connection", {"transaction_in_progress": True}, True, id="oracle"),
        pytest.param("mariadb", {"server_status": 0x0021}, False, id="mariadb-no-distingue"),
        pytest.param("pyodbc", {}, False, id="sqlserver-no-informa"),
    ],
)
def test_other_drivers(driver: str, state: dict[str, Any], pending: bool) -> None:
    connection = type("Connection", (), {"__module__": driver, **state})()

    assert has_pending_changes(connection) is pending


def test_postgresql_9_6_is_not_asked() -> None:
    """``txid_current_if_assigned()`` es de la 10: preguntarlo anularía la transacción del usuario."""
    connection = _Postgresql(2, written=True, version=90624)

    assert has_pending_changes(connection) is False
    assert connection.executed == []


def test_asyncpg_rejects_inside_a_transaction_of_the_user() -> None:
    """Dentro de otra, ``transaction(readonly=True)`` es un SAVEPOINT que admite escrituras."""

    class _Asyncpg:
        started = False

        def is_in_transaction(self) -> bool:
            return True

        def transaction(self, **_: Any) -> None:
            self.started = True

    _Asyncpg.__module__ = "asyncpg.connection"
    connection = _Asyncpg()

    async def _provider() -> Any:
        return connection

    async def _releaser(_c: Any) -> None:
        return None

    executor = AsyncQueryExecutor(_provider, _releaser)
    with pytest.raises(DatabaseOperationError) as raised:
        asyncio.run(executor.execute_custom_many("SELECT 1", read_only=True, db_type="postgresql"))

    assert raised.value.code == "READ_ONLY_PENDING_CHANGES"
    assert not connection.started


# --- catálogo -------------------------------------------------------------------------------------------------------


def test_a_failed_catalog_read_keeps_the_transaction_of_the_user() -> None:
    connection = _pending_sqlite()
    executor = ManagerCatalogExecutor(lambda: connection, lambda _c: None)

    with pytest.raises(MetadataError):
        executor.fetch_all("SELECT * FROM missing", {})

    assert connection.in_transaction
    assert connection.execute(COUNT).fetchone() == (1,)


def test_a_failed_async_catalog_read_keeps_the_transaction_of_the_user(tmp_path: Path) -> None:
    async def _scenario() -> None:
        async with AsyncDatabaseManager("sqlite", {"database": str(tmp_path / "a.db")}, use_pool=False) as manager:
            for sql in ("CREATE TABLE t (id INTEGER)", "BEGIN", "INSERT INTO t VALUES (1)"):
                await manager.execute_custom_many(sql)
            executor = AsyncManagerCatalogExecutor(manager.get_connection, manager.release_connection)

            with pytest.raises(MetadataError):
                await executor.fetch_all("SELECT * FROM missing", {})

            assert await manager.execute_custom_one(COUNT) == (1,)

    asyncio.run(_scenario())


@pytest.mark.parametrize(("status", "rollbacks"), [(2, 0), (3, 1)], ids=["utilizable", "abortada"])
def test_a_failed_catalog_read_ends_an_aborted_transaction(status: int, rollbacks: int) -> None:
    """PostgreSQL anula la transacción con el error: sin ``rollback`` la conexión no admite nada más."""
    connection = _Postgresql(status)
    executor = ManagerCatalogExecutor(lambda: connection, lambda _c: None)

    with pytest.raises(MetadataError):
        executor.fetch_all("SELECT * FROM missing", {})

    assert connection.rollbacks == rollbacks


def test_a_failed_catalog_read_reports_its_error_if_the_connection_is_closed() -> None:
    """Una conexión cerrada falla también al preguntarle por su transacción: ese error tapaba el de la lectura."""

    class _Closed(_Postgresql):
        closed = False

        @property
        def info(self) -> Any:
            if self.closed:
                raise ValueError("no active connection")
            return SimpleNamespace(transaction_status=2)

        @info.setter
        def info(self, _value: Any) -> None:
            return None

        def cursor(self) -> Any:
            self.closed = True
            raise RuntimeError("conexión perdida")

    _Closed.__module__ = "psycopg"
    executor = ManagerCatalogExecutor(lambda: _Closed(2), lambda _c: None)

    with pytest.raises(MetadataError, match="conexión perdida"):
        executor.fetch_all("SELECT 1", {})
