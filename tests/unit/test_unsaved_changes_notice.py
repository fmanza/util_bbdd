"""Sentencias sin conjunto de resultados y aviso de cambios sin confirmar (MP-1, D-7 y D-9, 10.8.0)."""

from __future__ import annotations

import json
import logging

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from util_bbdd.executors._unsaved_changes import UnsavedChangesNotice
from util_bbdd.executors.async_query_executor import AsyncQueryExecutor
from util_bbdd.executors.sync_query_executor import SyncQueryExecutor
from util_bbdd.query.registry import QueryRegistry

NOTICE = "cambios sin confirmar"


class _Info:
    server_version = 170000

    def __init__(self) -> None:
        self.transaction_status = 0


class _PgCursor:
    """Cursor de psycopg: leer filas de una sentencia que no las devuelve es un error."""

    def __init__(self, connection: _Pg) -> None:
        self.connection = connection
        self.description: Any = None
        self.rows: list[tuple[Any, ...]] = []

    def execute(self, sql: str, params: Any = None) -> None:
        self.connection.sent.append(sql)
        verb = sql.split()[0].upper()
        if verb in ("COMMIT", "ROLLBACK"):
            self.connection.commit()
            return
        self.connection.info.transaction_status = 2
        if "txid_current_if_assigned" in sql:
            self.description, self.rows = (("?",),), [(1,)] if self.connection.written else []
        elif verb == "SELECT" or "RETURNING" in sql:
            self.description, self.rows = (("a",),), [(1,)]
        self.connection.written |= verb in ("INSERT", "CREATE")

    def fetchall(self) -> list[tuple[Any, ...]]:
        if self.description is None:
            raise RuntimeError("the last operation didn't produce records")
        return self.rows

    def fetchone(self) -> tuple[Any, ...] | None:
        rows = self.fetchall()
        return rows[0] if rows else None

    def close(self) -> None: ...


class _Pg:
    def __init__(self) -> None:
        self.info = _Info()
        self.written = False
        self.sent: list[str] = []

    def cursor(self) -> _PgCursor:
        return _PgCursor(self)

    def commit(self) -> None:
        self.info.transaction_status, self.written = 0, False


_Pg.__module__ = "psycopg"

INSERT = "INSERT INTO t VALUES (1)"


@pytest.fixture
def notices(caplog: pytest.LogCaptureFixture) -> Callable[[], int]:
    caplog.set_level(logging.WARNING)
    return lambda: sum(NOTICE in record.getMessage() for record in caplog.records)


@pytest.fixture
def registry(tmp_path: Path) -> QueryRegistry:
    path = tmp_path / "queries.json"
    path.write_text(json.dumps({"postgresql": {"alta": INSERT}, "mysql": {"alta": INSERT}}), encoding="utf-8")
    return QueryRegistry(path)


def _single(connection: Any, registry: QueryRegistry | None = None) -> SyncQueryExecutor:
    import threading

    return SyncQueryExecutor(lambda: connection, lambda _c: None, registry, connection_turn=threading.RLock())


def test_statement_without_rows_does_not_fail(registry: QueryRegistry) -> None:
    executor = _single(_Pg(), registry)
    assert executor.execute_custom_many(INSERT) == []
    assert executor.execute_custom_one(INSERT) is None
    assert executor.execute_custom_result(INSERT).rows == []
    assert executor.execute_query_many("alta", "postgresql", {}) == []
    assert executor.execute_query_one("alta", "postgresql", {}) is None


@pytest.mark.parametrize("named", [False, True])
def test_insert_without_commit_warns_once_per_transaction(
    notices: Callable[[], int], registry: QueryRegistry, named: bool
) -> None:
    connection = _Pg()
    executor = _single(connection, registry)

    def insert() -> None:
        if named:
            executor.execute_query_many("alta", "postgresql", {})
        else:
            executor.execute_custom_many(INSERT)

    insert()
    insert()
    assert notices() == 1
    connection.commit()
    insert()
    assert notices() == 2


def test_reading_does_not_warn_nor_ask_the_server(notices: Callable[[], int]) -> None:
    connection = _Pg()
    _single(connection).execute_custom_many("SELECT 1")
    assert notices() == 0
    assert connection.sent == ["SELECT 1"]


def test_select_and_then_insert_warns(notices: Callable[[], int]) -> None:
    executor = _single(_Pg())
    executor.execute_custom_many("SELECT 1")
    executor.execute_custom_many(INSERT)
    assert notices() == 1


@pytest.mark.parametrize(
    "sql", [INSERT + " RETURNING id", "WITH x AS (SELECT 1) INSERT INTO t SELECT 1", "CREATE TABLE t (a int)"]
)
def test_other_ways_of_writing_warn(notices: Callable[[], int], sql: str) -> None:
    connection = _Pg()
    connection.written = True
    _single(connection).execute_custom_many(sql)
    assert notices() == 1


@pytest.mark.parametrize(
    "begin", ["BEGIN", "begin;", "-- alta\nSTART TRANSACTION", "BEGIN ISOLATION LEVEL SERIALIZABLE"]
)
def test_a_transaction_opened_by_the_user_does_not_warn(notices: Callable[[], int], begin: str) -> None:
    executor = _single(_Pg())
    executor.execute_custom_many(begin)
    executor.execute_custom_many(INSERT)
    assert notices() == 0
    executor.execute_custom_many("COMMIT")
    executor.execute_custom_many(INSERT)
    assert notices() == 1


def test_with_pool_every_call_is_its_own_transaction(notices: Callable[[], int]) -> None:
    executor = SyncQueryExecutor(_Pg, lambda _c: None)
    executor.execute_custom_many("BEGIN")
    executor.execute_custom_many(INSERT)
    executor.execute_custom_many(INSERT)
    assert notices() == 2


def test_the_notice_shows_neither_sql_nor_params(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING)
    _single(_Pg()).execute_custom_many("INSERT INTO t VALUES (%(clave)s)", {"clave": "s3creto"})
    message = next(r.getMessage() for r in caplog.records if NOTICE in r.getMessage())
    assert "INSERT" not in message and "s3creto" not in message


def _fake(root: str, **attributes: Any) -> Any:
    cls = type("Connection", (), attributes)
    cls.__module__ = root
    return cls()


@pytest.mark.parametrize(
    ("connection", "sql", "has_rows", "expected"),
    [
        (_fake("pymssql", autocommit_state=False, autocommit=lambda self, v: None), INSERT, False, 1),
        (_fake("pymssql", autocommit_state=True), INSERT, False, 0),
        (_fake("pyodbc", autocommit=False), INSERT, False, 1),
        (_fake("pyodbc", autocommit=True), INSERT, False, 0),
        (_fake("pyodbc", autocommit=False), "CREATE TABLE t (a int)", False, 0),
        (_fake("pyodbc", autocommit=False), "SET NOCOUNT ON", False, 0),
        (_fake("pyodbc", autocommit=False), "SELECT 1", True, 0),
        (_fake("mariadb", server_status=1), INSERT, False, 1),
        (_fake("mariadb", server_status=0), INSERT, False, 0),
        (_fake("mariadb", server_status=1), "SELECT 1", True, 0),
        (_fake("mariadb", server_status=1), INSERT + " RETURNING id", True, 1),
        (_fake("pymysql", server_status=1), INSERT, False, 1),
        (_fake("pymysql", server_status=0), INSERT, False, 0),
        (_fake("jaydebeapi"), INSERT, False, 0),
    ],
)
def test_engines_that_do_not_tell_if_something_was_written(
    notices: Callable[[], int], connection: Any, sql: str, has_rows: bool, expected: int
) -> None:
    UnsavedChangesNotice(logging.getLogger("prueba"), single_connection=False).after(connection, sql, has_rows=has_rows)
    assert notices() == expected


def test_a_plsql_block_is_not_a_user_transaction(notices: Callable[[], int]) -> None:
    notice = UnsavedChangesNotice(logging.getLogger("prueba"), single_connection=True)
    connection = _fake("oracledb", transaction_in_progress=True)
    notice.after(connection, "BEGIN INSERT INTO t VALUES (1); END;", has_rows=False)
    assert notices() == 1


def test_a_failing_check_does_not_break_the_query(notices: Callable[[], int]) -> None:
    connection = _Pg()
    connection.info = None  # type: ignore[assignment]
    connection.in_transaction = True  # type: ignore[attr-defined]
    connection.cursor = lambda: 1 / 0  # type: ignore[assignment, method-assign, return-value]
    UnsavedChangesNotice(logging.getLogger("prueba"), single_connection=True).after(connection, INSERT, has_rows=False)
    assert notices() == 0


@pytest.mark.asyncio
async def test_async_executor_warns_too(notices: Callable[[], int], registry: QueryRegistry) -> None:
    class Cursor:
        description = None

        async def execute(self, *_args: Any) -> None:
            connection.server_status = 1

        async def fetchall(self) -> Any:
            raise RuntimeError("No results. Previous SQL was not a query.")

        fetchone = fetchall

        async def close(self) -> None: ...

    async def cursor(_self: Any) -> Cursor:
        return Cursor()

    connection = _fake("aiomysql", server_status=0, cursor=cursor)

    async def provide() -> Any:
        return connection

    async def release(_connection: Any) -> None: ...

    executor = AsyncQueryExecutor(provide, release, registry, single_connection=True)
    assert await executor.execute_custom_many(INSERT) == []
    assert await executor.execute_query_one("alta", "mysql") is None
    assert notices() == 1
    connection.server_status = 0
    assert await executor.execute_query_many("alta", "mysql") == []
    assert notices() == 2
