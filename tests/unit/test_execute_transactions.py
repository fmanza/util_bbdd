"""``execute_custom_*`` y ``execute_query_*`` cierran la transacción que abren (11.0.0), con drivers simulados y SQLite.

En motores reales: ``tests/integration/test_execute_transactions_engines.py``.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import sqlite3
import threading
import time

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from util_bbdd import AsyncDatabaseManager, SyncDatabaseManager
from util_bbdd.connection.sqlserver.pool_connection_sqlserver import PoolConnection
from util_bbdd.exceptions import DatabaseOperationError, QueryTimeoutError
from util_bbdd.executors import async_query_executor
from util_bbdd.executors._transaction import CallTransaction, opens_transaction
from util_bbdd.executors.async_query_executor import AsyncQueryExecutor
from util_bbdd.executors.sync_query_executor import SyncQueryExecutor
from util_bbdd.query.registry import QueryRegistry

pytestmark = pytest.mark.unit

INSERT = "INSERT INTO t VALUES (1)"
SELECT = "SELECT a FROM t"


class FakeCursor:
    def __init__(self, connection: FakeConnection) -> None:
        self.connection = connection
        self.description: Any = None

    def execute(self, sql: str, *_: Any) -> None:
        self.connection.calls.append(sql)
        if sql.startswith("BAD"):
            raise RuntimeError("sentencia incorrecta")
        self.description = (
            [("a",)] if sql.startswith("SELECT") or sql.endswith("@@TRANCOUNT") or "RETURNING" in sql else None
        )
        if hasattr(self.connection, "in_transaction"):
            self.connection.in_transaction = True

    def fetchone(self) -> Any:
        return self.connection.fetch()[0]

    def fetchall(self) -> Any:
        return self.connection.fetch()

    def nextset(self) -> bool:
        self.connection.calls.append("nextset")
        if self.connection.late_error:
            raise RuntimeError("error de la segunda sentencia")
        return False

    def close(self) -> None:
        return None


class FakeConnection:
    late_error = False
    commit_error: Exception | None = None

    def __init__(self) -> None:
        self.calls: list[str] = []

    def cursor(self) -> FakeCursor:
        return FakeCursor(self)

    def fetch(self) -> list[tuple[int]]:
        return [(1,)]

    def commit(self) -> None:
        self.calls.append("commit")
        if self.commit_error is not None:
            raise self.commit_error
        self._end()

    def rollback(self) -> None:
        self.calls.append("rollback")
        self._end()

    def _end(self) -> None:
        if hasattr(self, "in_transaction"):
            self.in_transaction = False


def connection(driver: str, *, status: bool | None = False, **state: Any) -> Any:
    """Conexión simulada de ``driver``; ``status=None``: el driver no dice si hay transacción."""
    cls = type("Connection", (FakeConnection,), {"__module__": driver, **state})
    item = cls()
    if status is not None:
        item.in_transaction = status  # type: ignore[attr-defined]
    return item


def run(conn: Any, mode: str, sql: str, *, pooled: bool = False, **options: Any) -> Any:
    if mode == "sync":
        return SyncQueryExecutor(lambda: conn, lambda _c: None, pooled=pooled).execute_custom_many(sql, **options)

    async def _provide() -> Any:
        return conn

    async def _release(_c: Any) -> None:
        return None

    return asyncio.run(AsyncQueryExecutor(_provide, _release, pooled=pooled).execute_custom_many(sql, **options))


both = pytest.mark.parametrize("mode", ["sync", "async"])


# --- qué sentencias abren una transacción ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("driver", "sql", "opens"),
    [
        ("psycopg", "BEGIN", True),
        ("psycopg", "  -- nota\n/* x */; begin isolation level serializable", True),
        ("asyncpg", "START  TRANSACTION", True),
        ("psycopg", "SAVEPOINT a", True),
        ("psycopg", "SET TRANSACTION READ ONLY", True),
        ("psycopg", "SET search_path = x", False),
        ("psycopg", "SELECT 'BEGIN'", False),
        ("psycopg", "beginning", False),
        ("sqlite3", "BEGIN IMMEDIATE", True),
        ("pymysql", "BEGIN WORK", True),
        ("mariadb", "BEGIN NOT ATOMIC INSERT INTO t VALUES (1); END", False),
        ("mariadb", "XA START 'x'", True),
        ("oracledb", "BEGIN INSERT INTO t VALUES (1); END;", False),
        ("oracledb", "BEGIN transaction_pkg.run; END;", False),
        ("oracledb", "SET TRANSACTION READ WRITE", True),
        ("pyodbc", "BEGIN INSERT INTO t VALUES (1) END", False),
        ("pymssql", "BEGIN TRY SELECT 1 END TRY BEGIN CATCH END CATCH", False),
        ("pymssql", "BEGIN TRAN", False),
        ("pyodbc", "SET TRANSACTION ISOLATION LEVEL SNAPSHOT", False),
        ("psycopg", "-- begin de la carga\nINSERT INTO t VALUES (1)", False),
        ("mariadb", "--START TRANSACTION no\nINSERT INTO t VALUES (1)", False),
        ("oracledb", "-- savepoint x", False),
        ("pyodbc", "-- begin tran\nDELETE FROM t", False),
        ("psycopg", "/* a */ INSERT INTO t VALUES (1); /* b */ BEGIN", False),
        ("psycopg", "/* ** begin **/ -- x\nBEGIN", True),
        ("pymysql", "# begin\nBEGIN", True),
    ],
)
def test_opens_transaction(driver: str, sql: str, opens: bool) -> None:
    assert opens_transaction(driver, sql) is opens


class _SqlServer(FakeConnection):
    """``level``: transacciones abiertas que dice el servidor después de ejecutar el texto."""

    level = 1

    def fetch(self) -> list[tuple[int]]:
        return [(self.level,)]


@both
@pytest.mark.parametrize("driver", ["pymssql", "pyodbc"])
@pytest.mark.parametrize(
    ("sql", "level", "closes", "warns"),
    [
        ("SET TRANSACTION ISOLATION LEVEL SNAPSHOT; UPDATE t SET a = 1", 1, "commit", 0),
        ("BEGIN TRAN; UPDATE t SET a = 1; COMMIT", 1, "commit", 0),
        ("BEGIN TRAN; UPDATE t SET a = 1", 2, "rollback", 1),
        ("BEGIN TRAN; DENY SELECT ON t TO x", 2, "rollback", 1),
        ("BEGIN TRAN; DISABLE TRIGGER x ON t", 2, "rollback", 1),
        ("SET NOEXEC ON; BEGIN TRAN", None, "commit", 0),
        ("SET SHOWPLAN_XML ON; BEGIN TRAN", "<ShowPlanXML/>", "commit", 0),
        ("SET XACT_ABORT ON; IF 1 = 1 BEGIN TRANSACTION; UPDATE t SET a = 1", 2, "rollback", 1),
        ("UPDATE t SET a = 1; COMMIT", 0, "rollback", 0),
        ("BEGIN TRAN; UPDATE t SET a = 1; ROLLBACK", 0, "rollback", 0),
    ],
)
def test_sqlserver_closes_by_the_level_the_text_leaves(
    mode: str, driver: str, sql: str, level: Any, closes: str, warns: int, caplog: pytest.LogCaptureFixture
) -> None:
    conn = type("Connection", (_SqlServer,), {"__module__": driver, "level": level})()
    assert run(conn, mode, sql, pooled=True) == []
    assert sum(call.endswith("SELECT @@TRANCOUNT") for call in conn.calls) == 1
    assert [call for call in conn.calls if call in ("commit", "rollback")] == [closes]
    assert len(caplog.records) == warns


def test_pymssql_does_not_keep_implicit_transactions() -> None:
    """Con ellas, su ``BEGIN TRAN`` deja dos abiertas y ningún ``commit()`` posterior guarda nada en esa sesión."""
    for driver, turns_off in (("pymssql", True), ("pyodbc", False)):  # los demás drivers las usan ellos mismos
        conn = connection(driver, status=None)
        run(conn, "sync", "SET IMPLICIT_TRANSACTIONS ON; UPDATE t SET a = 1", pooled=True)
        assert any("IMPLICIT_TRANSACTIONS OFF" in call for call in conn.calls) is turns_off
        assert conn.calls[-1] == "commit"


class _Dead(FakeConnection):
    """Como pyodbc tras un corte: falla toda sentencia, pero solo el primer ``commit()`` o ``rollback()``."""

    warned = closed = False
    dies_at = ""

    def _end(self, name: str) -> None:
        self.calls.append(name)
        if self.closed:
            raise RuntimeError("conexión cerrada")
        if self.late_error and not self.warned:
            self.warned = True
            raise RuntimeError("conexión cortada")

    def commit(self) -> None:
        if self.dies_at == "commit":
            self.late_error = True
        self._end("commit")

    def rollback(self) -> None:
        self._end("rollback")

    def close(self) -> None:
        self.closed = True

    def cursor(self) -> FakeCursor:
        cursor = FakeCursor(self)
        execute = cursor.execute

        def _execute(sql: str, *_: Any) -> None:
            if self.dies_at == "execute" or (self.dies_at == "level" and "@@TRANCOUNT" in sql):
                self.late_error = True
            if self.late_error:
                raise RuntimeError("conexión cortada")
            execute(sql)

        cursor.execute = _execute  # type: ignore[method-assign]
        return cursor


@pytest.mark.parametrize(
    ("dies_at", "options"), [("execute", {}), ("execute", {"read_only": True}), ("commit", {}), ("level", {})]
)
def test_the_sqlserver_pool_replaces_a_connection_that_dies_in_a_call(dies_at: str, options: dict[str, Any]) -> None:
    """La llamada gasta el único error del driver: sin cerrar la conexión, el pool la volvía a prestar muerta."""
    opened: list[_Dead] = []

    def _connect(*_: Any, **__: Any) -> Any:
        cls = type("Connection", (_Dead,), {"__module__": "pyodbc", "dies_at": "" if opened else dies_at})
        opened.append(cls())
        return opened[-1]

    if options:
        options = {**options, "db_type": "sqlserver"}
    params: dict[str, Any] = {
        "host": "h", "user": "u", "password": "p", "database": "d", "driver": "pyodbc", "tls_mode": "require",
        "pool_size": 1, "max_overflow": 0,
    }  # fmt: skip
    target = "util_bbdd.connection.sqlserver.pool_connection_sqlserver.SQLServerConnection.connect"
    with patch(target, side_effect=_connect):
        pool = PoolConnection(params)
        executor = SyncQueryExecutor(pool.get_connection, pool.close_connection, pooled=True)
        sql = "SELECT 1" if options else "BEGIN TRAN; UPDATE t SET a = 1; COMMIT"
        with pytest.raises(DatabaseOperationError):
            executor.execute_custom_many(sql, **options)
        executor.execute_custom_many(sql, **options)
        assert len(opened) == 2 and opened[0].closed and not opened[1].closed
        pool.close()


def test_an_aioodbc_connection_is_closed_if_the_commit_fails() -> None:
    conn = type("Connection", (_Dead,), {"__module__": "aioodbc.connection", "dies_at": "commit"})()
    with pytest.raises(DatabaseOperationError):
        run(conn, "async", INSERT, pooled=True)
    assert conn.closed


@both
def test_only_a_pooled_sqlserver_connection_is_closed(mode: str) -> None:
    """Sin pool la conexión es la del manager, y los demás pools ya detectan el corte."""
    for driver, pooled in (("pyodbc", False), ("pymysql.connections", True)):
        conn = type("Connection", (_Dead,), {"__module__": driver, "dies_at": "commit"})()
        with contextlib.suppress(DatabaseOperationError):
            run(conn, mode, INSERT, pooled=pooled)
        assert not conn.closed


@both
def test_sqlserver_does_not_ask_the_level_without_need(mode: str, caplog: pytest.LogCaptureFixture) -> None:
    conn = connection("pyodbc", status=None)
    run(conn, mode, "UPDATE t SET a = 1", pooled=True)
    assert "SELECT @@TRANCOUNT" not in conn.calls and "commit" in conn.calls
    conn = connection("pyodbc", status=None)
    run(conn, mode, "BEGIN TRAN; UPDATE t SET a = 1; COMMIT", pooled=False)
    assert not {"SELECT @@TRANCOUNT", "commit", "rollback"} & set(conn.calls)
    assert ["sin pool" in record.getMessage() for record in caplog.records] == [True]


@both
@pytest.mark.parametrize("isolation_level", ["", "DEFERRED", "IMMEDIATE"])
@pytest.mark.parametrize("pooled", [True, False])
def test_sqlite_saves_a_returning_that_is_not_read_to_the_end(
    mode: str, isolation_level: str, pooled: bool, tmp_path: Path
) -> None:
    path = tmp_path / "r.db"
    with sqlite3.connect(path) as raw:
        raw.execute("CREATE TABLE t (a INTEGER)")
    raw.close()
    params = {"database": str(path), "isolation_level": isolation_level}
    sql = "INSERT INTO t VALUES (1), (2), (3) RETURNING a"

    async def _async() -> list[Any]:
        async with AsyncDatabaseManager("sqlite", params, use_pool=pooled) as manager:
            return [await manager.execute_custom_one(sql), await manager.execute_custom_many(sql, max_rows=1)]

    if mode == "async":
        results = asyncio.run(_async())
    else:
        with SyncDatabaseManager("sqlite", params, use_pool=pooled) as manager:
            results = [manager.execute_custom_one(sql), manager.execute_custom_many(sql, max_rows=1)]
    assert results == [(1,), [(1,)]]
    reader = sqlite3.connect(path)
    assert reader.execute("SELECT COUNT(*) FROM t").fetchone() == (6,)
    reader.close()


@both
@pytest.mark.parametrize(("ends", "pooled", "warns"), [(False, True, 1), (True, True, 0), (False, False, 0)])
def test_with_a_pool_an_unfinished_transaction_warns(
    mode: str, ends: bool, pooled: bool, warns: int, caplog: pytest.LogCaptureFixture
) -> None:
    """Con pool nadie puede continuarla: se pierde al devolver la conexión. Si el texto acaba en ``COMMIT``, no."""

    class _Text(FakeConnection):
        in_transaction = False

        def cursor(self) -> FakeCursor:
            cursor = FakeCursor(self)
            execute = cursor.execute

            def _execute(sql: str, *_: Any) -> None:
                execute(sql)
                self.in_transaction = not ends

            cursor.execute = _execute  # type: ignore[method-assign]
            return cursor

    _Text.__module__ = "psycopg"
    conn = _Text()
    run(conn, mode, "BEGIN; INSERT INTO t VALUES (1)" + ("; COMMIT" if ends else ""), pooled=pooled)
    assert not {"commit", "rollback"} & set(conn.calls)
    assert sum("use_pool=False" in record.getMessage() for record in caplog.records) == warns


def test_interrupting_the_rollback_gives_the_connection_back() -> None:
    conn = connection("pymysql.connections")
    conn.rollback = lambda: (_ for _ in ()).throw(KeyboardInterrupt)
    released: list[Any] = []
    turn = threading.RLock()
    executor = SyncQueryExecutor(lambda: conn, released.append, connection_turn=turn)
    with pytest.raises(KeyboardInterrupt):
        executor.execute_custom_many("BAD")
    assert released == [conn]
    with ThreadPoolExecutor(1) as other:
        assert other.submit(turn.acquire, timeout=1).result()


def test_a_long_comment_is_read_in_linear_time() -> None:
    start = time.perf_counter()
    opens_transaction("psycopg", "/* " * 20_000)
    opens_transaction("psycopg", "-" * 100_000 + "\nSELECT 1")
    opens_transaction("psycopg", "/**/" * 50_000 + "SELECT 1")
    opens_transaction("psycopg", " \n;" * 50_000 + "x")
    assert time.perf_counter() - start < 2


# --- la regla -------------------------------------------------------------------------------------------------------


@both
def test_a_call_without_a_transaction_commits(mode: str) -> None:
    conn = connection("pymysql.connections")
    assert run(conn, mode, INSERT) == []
    assert run(conn, mode, SELECT) == [(1,)]  # también tras leer: si no, la siguiente parecería del usuario
    assert conn.calls == [INSERT, "nextset", "commit", SELECT, "commit"]


@both
def test_an_open_transaction_is_not_touched(mode: str) -> None:
    conn = connection("pymysql.connections", status=True)
    run(conn, mode, INSERT)
    with pytest.raises(DatabaseOperationError):
        run(conn, mode, "BAD")
    run(connection("pymysql.connections"), mode, "BEGIN")
    assert conn.calls == [INSERT, "BAD"]


@both
def test_opening_a_transaction_does_not_commit_it(mode: str) -> None:
    conn = connection("pymysql.connections")
    run(conn, mode, "BEGIN")
    assert conn.calls == ["BEGIN"]


@both
def test_a_failure_rolls_back(mode: str) -> None:
    conn = connection("pymysql.connections")
    with pytest.raises(DatabaseOperationError, match="sentencia incorrecta"):
        run(conn, mode, "BAD")
    assert conn.calls == ["BAD", "rollback"]


@both
def test_an_exact_driver_saves_the_commit_when_nothing_is_pending(mode: str) -> None:
    class _Idle(FakeConnection):
        in_transaction = property(lambda _self: False, lambda _self, _value: None)

    _Idle.__module__ = "oracledb.connection"
    conn = _Idle()
    run(conn, mode, SELECT)
    assert conn.calls == [SELECT]


@both
@pytest.mark.parametrize("driver", ["pymssql", "mssql_python.connection"])
def test_an_unknown_state_commits_only_with_a_pool(driver: str, mode: str, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="util_bbdd.executors"):
        pooled = connection(driver, status=None)
        run(pooled, mode, INSERT, pooled=True)
        assert pooled.calls == [INSERT, "nextset", "commit"]
        single = connection(driver, status=None)
        run(single, mode, SELECT)
        assert caplog.records == []

        run(single, mode, INSERT)
        assert single.calls == [SELECT, INSERT]
    assert [("commit()" in r.getMessage(), INSERT in r.getMessage()) for r in caplog.records] == [(True, False)]


@both
@pytest.mark.parametrize("state", [{"autocommit": True}, {"autocommit_state": True}])
def test_autocommit_needs_nothing(state: dict[str, bool], mode: str, caplog: pytest.LogCaptureFixture) -> None:
    conn = connection("pyodbc", status=None, **state)
    run(conn, mode, INSERT, pooled=True)
    run(conn, mode, INSERT)
    assert conn.calls == [INSERT, INSERT]
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


@pytest.mark.parametrize("autocommit", [True, False])
def test_hsqldb_without_autocommit_warns(autocommit: bool, caplog: pytest.LogCaptureFixture) -> None:
    jconn = type("J", (), {"getAutoCommit": lambda _self: autocommit})()
    conn = connection("jaydebeapi", status=None, jconn=jconn)
    run(conn, "sync", INSERT)
    assert conn.calls == [INSERT]
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == int(not autocommit)


@both
def test_a_late_error_undoes_everything(mode: str) -> None:
    conn = connection("pyodbc" if mode == "sync" else "aiomysql.connection", status=None, late_error=True)
    with pytest.raises(DatabaseOperationError, match="segunda sentencia"):
        run(conn, mode, INSERT, pooled=True)
    assert "commit" not in conn.calls
    assert conn.calls[-1] == "rollback"


@pytest.mark.parametrize(("mode", "driver"), [("sync", "pymssql"), ("sync", "pymysql.connections"), ("async", "")])
def test_the_time_limit_covers_the_rest_of_the_text(mode: str, driver: str) -> None:
    """En SQL Server y MySQL, las demás sentencias se esperan en ``nextset()``: antes de confirmar."""

    class _SlowSync(FakeCursor):
        def nextset(self) -> bool:
            super().nextset()
            time.sleep(0.1)
            return False

    class _SlowAsync(FakeCursor):
        async def nextset(self) -> bool:  # type: ignore[override]
            super().nextset()
            await asyncio.sleep(0.5)
            return False

    conn = connection(driver if mode == "sync" else "aiomysql.connection", status=None)
    conn.cursor = lambda: (_SlowSync if mode == "sync" else _SlowAsync)(conn)
    options = {"timeout": 0.05} if mode == "sync" else {"deadline_seconds": 0.05}
    with pytest.raises(QueryTimeoutError):
        run(conn, mode, INSERT, pooled=True, **options)
    assert conn.calls == [INSERT, "nextset", "rollback"]


@pytest.mark.parametrize(
    ("sql", "writes"),
    [
        ("dbo.guardar 5", True),
        ("-- select\n[dbo].[guardar] 5", True),
        ("EXEC guardar", True),
        ("#guardar 5", True),
        ("SELECT 1", False),
        ("SET NOCOUNT ON", False),
        ("(SELECT 1)", False),
        ("COMMIT", False),
        ("", False),
    ],
)
def test_sqlserver_procedures_without_exec_may_write(sql: str, writes: bool) -> None:
    assert CallTransaction.start(connection("pyodbc", status=None), sql, pooled=False).unconfirmed is writes
    assert CallTransaction.start(connection("pymysql"), "guardar 5", pooled=False).may_write is False


@both
def test_a_failed_commit_is_an_error_and_rolls_back(mode: str) -> None:
    error = RuntimeError("clave foránea")
    conn = connection("pymysql.connections", commit_error=error)
    with pytest.raises(DatabaseOperationError, match="no se pudo confirmar.*clave foránea") as raised:
        run(conn, mode, INSERT)
    assert raised.value.__cause__ is error
    assert conn.calls == [INSERT, "nextset", "commit", "rollback"]


@both
def test_read_only_does_not_commit(mode: str) -> None:
    conn = connection("pymysql.connections")
    run(conn, mode, SELECT, read_only=True, db_type="oracle")
    assert "commit" not in conn.calls
    assert conn.calls[-1] == "rollback"


@both
def test_read_only_without_a_result_set_reads_no_rows(mode: str) -> None:
    class _NoRows(FakeConnection):
        in_transaction = False

        def fetch(self) -> list[Any]:
            raise RuntimeError("the last operation didn't produce records")

    _NoRows.__module__ = "psycopg"
    assert run(_NoRows(), mode, "SET x = 1", read_only=True, db_type="postgresql") == []


class _RowsCursor(FakeCursor):
    """Toda sentencia devuelve filas."""

    def execute(self, sql: str, *args: Any) -> None:
        super().execute(sql, *args)
        self.description = [("a",)]


class _Undecodable(FakeConnection):
    """MariaDB: la primera lectura no se puede decodificar. ``transactional``: ejecutar abre una transacción."""

    def __init__(self, *, transactional: bool = True, user_transaction: bool = False, warnings: int = 0) -> None:
        super().__init__()
        self.reads = 0
        self.warnings = warnings
        self._transactional = transactional
        self._open = user_transaction

    @property
    def in_transaction(self) -> bool:
        return self._open

    @in_transaction.setter
    def in_transaction(self, value: bool) -> None:
        self._open = value and (self._transactional or self._open)

    def cursor(self) -> FakeCursor:
        return _RowsCursor(self)

    def fetch(self) -> list[Any]:
        self.reads += 1
        if self.reads == 1:
            raise UnicodeDecodeError("utf-8", b"\xf1", 0, 1, "x")
        return [(b"1",)] if self.reads == 2 else [None]


_Undecodable.__module__ = "mariadb.connections"
RETURNING = f"{INSERT} RETURNING a"


def _relevant(conn: _Undecodable, sql: str) -> list[str]:
    return [c for c in conn.calls if c in (sql, "commit", "rollback")]


def test_a_statement_is_not_saved_twice_when_mariadb_repeats_it() -> None:
    """Si las filas no se pueden decodificar, la consulta se repite con otro cursor: antes hay que deshacer la primera."""
    conn = _Undecodable()
    assert run(conn, "sync", RETURNING) == [("1",)]
    assert _relevant(conn, RETURNING) == [RETURNING, "rollback", RETURNING, "commit"]


@pytest.mark.parametrize(
    ("conn", "sql"),
    [
        pytest.param(_Undecodable(user_transaction=True), RETURNING, id="transacción del usuario"),
        pytest.param(_Undecodable(transactional=False), RETURNING, id="MyISAM o autocommit"),
        pytest.param(_Undecodable(warnings=1), RETURNING, id="parte sin transacciones"),
        pytest.param(_Undecodable(), "CALL guardar()", id="procedimiento"),
        pytest.param(_Undecodable(user_transaction=True), "/* a */ DELETE FROM t RETURNING a", id="con comentario"),
        pytest.param(_Undecodable(user_transaction=True), "WITH c AS (SELECT 1) DELETE FROM t RETURNING a", id="with"),
    ],
)
def test_mariadb_does_not_repeat_a_write_it_cannot_undo(conn: _Undecodable, sql: str) -> None:
    with pytest.raises(DatabaseOperationError, match="Ya se ha ejecutado"):
        run(conn, "sync", sql)
    assert conn.calls.count(sql) == 1
    assert "commit" not in conn.calls


@pytest.mark.parametrize(
    "sql", ["SELECT a FROM t FOR UPDATE", "WITH c AS (SELECT 1) SELECT * FROM c", "# nota\nSHOW TABLES", "(SELECT 1)"]
)
def test_mariadb_repeats_a_read_inside_the_user_transaction(sql: str) -> None:
    conn = _Undecodable(user_transaction=True)
    assert run(conn, "sync", sql) == [("1",)]
    assert _relevant(conn, sql) == [sql, sql]


def test_a_pool_of_an_unknown_driver_without_commit_still_works() -> None:
    class _Other:
        pass

    assert CallTransaction.start(_Other(), INSERT, pooled=True).owned is False


def test_a_sync_timeout_rolls_back() -> None:
    conn = connection("pymysql.connections")

    class _Slow(FakeCursor):
        def execute(self, sql: str, *args: Any) -> None:
            super().execute(sql, *args)
            time.sleep(0.05)

    conn.cursor = lambda: _Slow(conn)
    with pytest.raises(QueryTimeoutError):
        run(conn, "sync", INSERT, timeout=0.02)
    assert conn.calls == [INSERT, "rollback"]


# --- cancelación y plazo en async -----------------------------------------------------------------------------------


class _AsyncConnection(FakeConnection):
    """``execute`` o ``commit`` tardan; ``step`` avisa de que han empezado."""

    def __init__(self, slow: str, seconds: float = 0.2) -> None:
        super().__init__()
        self.in_transaction = False
        self.slow, self.seconds = slow, seconds
        self.step = asyncio.Event()

    def cursor(self) -> Any:
        conn = self

        class _Cursor(FakeCursor):
            async def execute(self, sql: str, *args: Any) -> None:  # type: ignore[override]
                super().execute(sql, *args)
                await conn.wait("execute")

        return _Cursor(self)

    async def wait(self, name: str) -> None:
        if self.slow == name:
            self.step.set()
            await asyncio.sleep(self.seconds)

    async def commit(self) -> None:  # type: ignore[override]
        self.calls.append("commit")
        await self.wait("commit")
        self.calls.append("committed")
        self._end()


_AsyncConnection.__module__ = "aiomysql.connection"


async def _start(slow: str, **options: Any) -> tuple[_AsyncConnection, asyncio.Task[Any], list[Any]]:
    conn = _AsyncConnection(slow)
    released: list[Any] = []

    async def _provide() -> Any:
        return conn

    async def _release(item: Any) -> None:
        released.append(item)

    call = AsyncQueryExecutor(_provide, _release).execute_custom_result(INSERT, **options)
    task = asyncio.create_task(call)
    await asyncio.wait_for(conn.step.wait(), 5)
    return conn, task, released


@pytest.mark.asyncio
async def test_cancelling_the_statement_rolls_back() -> None:
    conn, task, released = await _start("execute")
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert conn.calls == [INSERT, "rollback"]
    assert released == [conn]


@pytest.mark.asyncio
async def test_a_timeout_rolls_back() -> None:
    conn, task, released = await _start("execute", deadline_seconds=0.05)
    with pytest.raises(QueryTimeoutError):
        await task
    assert conn.calls == [INSERT, "rollback"]
    assert released == [conn]


@pytest.mark.asyncio
async def test_the_commit_ends_even_if_cancelled_or_out_of_time() -> None:
    conn, task, released = await _start("commit", deadline_seconds=0.05)
    assert (await task).rows == []
    assert conn.calls == [INSERT, "nextset", "commit", "committed"]

    conn, task, released = await _start("commit")
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert conn.calls == [INSERT, "nextset", "commit", "committed"]  # guardado, y sin un rollback después
    assert released == [conn]


@pytest.mark.asyncio
async def test_a_cancelled_commit_that_never_ends_is_abandoned(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(async_query_executor, "CLEANUP_TIMEOUT_SECONDS", 0.05)
    conn, task, released = await _start("commit")
    conn.seconds = 60
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 5)
    assert "committed" not in conn.calls
    assert released == [conn]


# --- SQLite real y consultas con nombre -----------------------------------------------------------------------------


def _saved(path: Path) -> int:
    with sqlite3.connect(path) as conn:
        return int(conn.execute("SELECT COUNT(*) FROM t").fetchone()[0])


@pytest.fixture
def database(tmp_path: Path) -> Path:
    path = tmp_path / "a.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE t (a INTEGER)")
    conn.commit()
    conn.close()
    (tmp_path / "q.json").write_text(json.dumps({"sqlite": {"add": INSERT, "all": SELECT}}), encoding="utf-8")
    return path


@pytest.mark.parametrize("isolation_level", ["", "DEFERRED"])
@pytest.mark.parametrize("use_pool", [True, False])
def test_sqlite_sync_saves_every_kind_of_call(database: Path, isolation_level: str, use_pool: bool) -> None:
    params = {"database": str(database), "isolation_level": isolation_level}
    with SyncDatabaseManager("sqlite", params, queries_file=database.parent / "q.json", use_pool=use_pool) as manager:
        assert manager.execute_custom_many(INSERT) == []
        assert manager.execute_custom_one(INSERT) is None
        assert manager.execute_custom_result(INSERT).rows == []
        assert manager.execute_query_many("add") == []
        assert manager.execute_query_one("add") is None
        assert _saved(database) == 5


@pytest.mark.parametrize("isolation_level", ["", "DEFERRED"])
@pytest.mark.parametrize("use_pool", [True, False])
@pytest.mark.asyncio
async def test_sqlite_async_saves_every_kind_of_call(database: Path, isolation_level: str, use_pool: bool) -> None:
    params = {"database": str(database), "isolation_level": isolation_level}
    queries = database.parent / "q.json"
    async with AsyncDatabaseManager("sqlite", params, queries_file=queries, use_pool=use_pool) as manager:
        assert await manager.execute_custom_many(INSERT) == []
        assert await manager.execute_custom_one(INSERT) is None
        assert (await manager.execute_custom_result(INSERT)).rows == []
        assert await manager.execute_query_many("add") == []
        assert await manager.execute_query_one("add") is None
        assert _saved(database) == 5


@pytest.mark.asyncio
async def test_a_read_does_not_close_the_transaction_of_another_task(database: Path) -> None:
    """SQLite confirma cada sentencia: con la conexión compartida, una lectura no puede cerrar el ``BEGIN`` de otra."""
    async with AsyncDatabaseManager("sqlite", {"database": str(database)}, use_pool=False) as manager:
        reads = asyncio.gather(*(manager.execute_custom_many(SELECT) for _ in range(20)))
        await manager.execute_custom_many("BEGIN")
        await manager.execute_custom_many(INSERT)
        await reads
        await manager.execute_custom_many("ROLLBACK")
    assert _saved(database) == 0


def test_threads_sharing_a_connection_save_one_at_a_time(tmp_path: Path) -> None:
    """Sin pool, cada llamada confirma lo suyo antes de ceder el turno: el error de un hilo no deshace lo de otro."""
    path = tmp_path / "a.db"
    with SyncDatabaseManager("sqlite", {"database": str(path), "isolation_level": ""}, use_pool=False) as manager:
        manager.execute_custom_many("CREATE TABLE t (a INTEGER UNIQUE)")
        manager.execute_custom_many("INSERT INTO t VALUES (-1)")

        def work(number: int) -> None:
            manager.execute_custom_many(f"INSERT INTO t VALUES ({number})")
            with pytest.raises(DatabaseOperationError):
                manager.execute_custom_many("INSERT INTO t VALUES (-1)")

        with ThreadPoolExecutor(8) as threads:
            list(threads.map(work, range(80)))
        assert _saved(path) == 81


@both
def test_a_named_query_that_fails_rolls_back(mode: str, tmp_path: Path) -> None:
    path = tmp_path / "q.json"
    path.write_text(json.dumps({"mysql": {"bad": "BAD"}}), encoding="utf-8")
    conn = connection("pymysql.connections")
    registry = QueryRegistry(path)
    if mode == "sync":
        with pytest.raises(DatabaseOperationError):
            SyncQueryExecutor(lambda: conn, lambda _c: None, registry).execute_query_many("bad", "mysql", {})
    else:

        async def _provide() -> Any:
            return conn

        async def _release(_c: Any) -> None:
            return None

        with pytest.raises(DatabaseOperationError):
            asyncio.run(AsyncQueryExecutor(_provide, _release, registry).execute_query_many("bad", "mysql", {}))
    assert conn.calls == ["BAD", "rollback"]
