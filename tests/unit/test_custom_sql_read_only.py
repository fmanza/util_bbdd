"""U-T8 (G19 y G20 de util_bbdd_web): ``read_only`` y ``max_rows`` en ``execute_custom_*``."""

from __future__ import annotations

import asyncio
import time

from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path
from typing import Any

import pytest

from util_bbdd import AsyncDatabaseManager, SyncDatabaseManager
from util_bbdd.exceptions import DatabaseOperationError, InvalidArgumentError, QueryTimeoutError
from util_bbdd.executors._read_only import READ_ONLY_EPILOGUE, READ_ONLY_PRELUDE, require_query
from util_bbdd.executors.async_query_executor import AsyncQueryExecutor
from util_bbdd.executors.sync_query_executor import SyncQueryExecutor

pytestmark = pytest.mark.unit


@pytest.fixture
def manager(tmp_path: Path) -> Iterator[SyncDatabaseManager]:
    with SyncDatabaseManager("sqlite", {"database": str(tmp_path / "t.db")}) as manager:
        manager.execute_custom_many("CREATE TABLE t (id INTEGER)")
        manager.execute_custom_many("INSERT INTO t VALUES (1), (2), (3)")
        yield manager


def test_max_rows_cuts_the_result(manager: SyncDatabaseManager) -> None:
    assert manager.execute_custom_many("SELECT id FROM t ORDER BY id", max_rows=2) == [(1,), (2,)]
    assert len(manager.execute_custom_many("SELECT id FROM t", max_rows=10)) == 3


@pytest.mark.parametrize("max_rows", [0, -1, True, 2.0, "3"])
def test_invalid_max_rows(manager: SyncDatabaseManager, max_rows: Any) -> None:
    with pytest.raises(ValueError, match="max_rows"):
        manager.execute_custom_many("SELECT 1", max_rows=max_rows)


def test_read_only_reads_and_rejects_writes(manager: SyncDatabaseManager) -> None:
    assert manager.execute_custom_one("SELECT COUNT(*) FROM t", read_only=True) == (3,)
    with pytest.raises(DatabaseOperationError) as caught:
        manager.execute_custom_many("INSERT INTO t VALUES (9)", read_only=True)
    assert "readonly" in str(caught.value.__cause__).replace(" ", "").lower()

    manager.execute_custom_many("INSERT INTO t VALUES (4)")  # la sesión vuelve a escritura
    assert manager.execute_custom_one("SELECT COUNT(*) FROM t") == (4,)


@pytest.mark.asyncio
async def test_async_read_only_and_max_rows(tmp_path: Path) -> None:
    pytest.importorskip("aiosqlite")
    async with AsyncDatabaseManager("sqlite", {"database": str(tmp_path / "a.db")}) as manager:
        await manager.execute_custom_many("CREATE TABLE t (id INTEGER)")
        await manager.execute_custom_many("INSERT INTO t VALUES (1), (2), (3)")

        assert await manager.execute_custom_many("SELECT id FROM t ORDER BY id", max_rows=1) == [(1,)]
        assert await manager.execute_custom_one("SELECT COUNT(*) FROM t", read_only=True) == (3,)
        with pytest.raises(DatabaseOperationError):
            await manager.execute_custom_many("DELETE FROM t", read_only=True)
        assert await manager.execute_custom_one("SELECT COUNT(*) FROM t") == (3,)


class _Cursor:
    def __init__(self, log: list[str]) -> None:
        self.log = log

    def execute(self, sql: str, *args: Any) -> None:
        self.log.append(sql)

    def fetchall(self) -> list[tuple[int]]:
        return [(1,)]

    def fetchmany(self, size: int) -> list[tuple[int]]:
        self.log.append(f"fetchmany({size})")
        return [(1,)]

    def close(self) -> None:
        pass


class _Connection:
    def __init__(self) -> None:
        self.log: list[str] = []

    def cursor(self) -> _Cursor:
        return _Cursor(self.log)

    def rollback(self) -> None:
        self.log.append("<rollback>")


@pytest.mark.parametrize("db_type", sorted(READ_ONLY_PRELUDE))
def test_each_engine_wraps_the_query(db_type: str) -> None:
    conn = _Connection()
    executor = SyncQueryExecutor(lambda: conn, lambda _conn: None)

    executor.execute_custom_many("SELECT 1", read_only=True, max_rows=5, db_type=db_type)

    assert conn.log == [
        "<rollback>",
        *READ_ONLY_PRELUDE[db_type],
        "SELECT 1",
        "fetchmany(5)",
        "<rollback>",
        *READ_ONLY_EPILOGUE.get(db_type, ()),
    ]


#: Nombres con caracteres que una expresión con ``\w`` no incluye.
NON_ASCII_NAMES = ("€f", "\u0301f", "\u0e31f", "·f", "™f", "\U0001f600f")


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE t",
        "CREATE TABLE x (a NUMBER)",
        "BEGIN COMMIT; END;",
        "/* SELECT */ DELETE FROM t",
        "-- SELECT\nTRUNCATE TABLE t",
        "SELECTED",
        "WITH FUNCTION f RETURN NUMBER IS BEGIN RETURN 1; END; SELECT f FROM dual",
        "with /* x */ procedure p IS BEGIN NULL; END; SELECT 1 FROM dual",
        "",
        "/* a */ CREATE TABLE z AS /* b */ SELECT * FROM t",
        "/**/ BEGIN DELETE FROM t; COMMIT; /**/ SELECT 1 INTO x FROM dual; END;",
        "/* a **/ DROP TABLE t /* b */ SELECT",
        "-- a\rSELECT 1 FROM dual",  # Oracle solo cierra el comentario en \n: no queda ninguna sentencia
        "WITH --a\r--b\nFUNCTION f RETURN NUMBER IS BEGIN RETURN 1; END; SELECT f FROM dual",
        "WITH FUNCTION --a\r--b\nf RETURN NUMBER IS BEGIN RETURN 1; END; SELECT f FROM dual",
        'WITH FUNCTION"f" RETURN NUMBER IS BEGIN RETURN 1; END; SELECT "f" FROM dual',
        "SELECT /*+ WITH_PLSQL */ * FROM (WITH FUNCTION f RETURN NUMBER IS BEGIN RETURN 1; END; SELECT f FROM dual)",
        "SELECT q'[']' FROM (WITH FUNCTION f RETURN NUMBER IS BEGIN RETURN 1; END; SELECT f FROM dual) WHERE '' = ''",
        "SELECT 1 xq'[' FROM (WITH FUNCTION f RETURN NUMBER IS BEGIN RETURN 1; END; SELECT f FROM dual) --]'",
        "SELECT q'a A' a' v FROM (WITH FUNCTION f RETURN NUMBER IS BEGIN RETURN 1; END; SELECT f FROM dual) --'",
        "SELECT Nq'é É' é' v FROM (WITH FUNCTION f RETURN NUMBER IS BEGIN RETURN 1; END; SELECT f FROM dual) --'",
        "WITH\x00FUNCTION f RETURN NUMBER IS BEGIN RETURN 1; END; SELECT f FROM dual",
        "WITH\u200bFUNCTION f RETURN NUMBER IS BEGIN RETURN 1; END; SELECT f FROM dual",
        *(f"WITH FUNCTION {name} RETURN NUMBER IS BEGIN RETURN 1; END; SELECT 1 FROM dual" for name in NON_ASCII_NAMES),
        "SELECT 1 a\u0301q'[' FROM (WITH FUNCTION f RETURN NUMBER IS BEGIN RETURN 1; END; SELECT f FROM dual) --]'",
        "SELECT 1\u00a0q'[' FROM (WITH FUNCTION f RETURN NUMBER IS BEGIN RETURN 1; END; SELECT f FROM dual) --]'",
        "WITH\u3000FUNCTION f RETURN NUMBER IS BEGIN RETURN 1; END; SELECT f FROM dual",
        "SELECT 'sin cerrar",
        "SELECT 1 /* sin cerrar",
        "WITH /* a */ FUNCTION /* b */ f RETURN NUMBER IS BEGIN RETURN 1; END; SELECT f FROM dual",
    ],
)
def test_oracle_only_sends_queries(sql: str) -> None:
    """COR-08: el DDL y el PL/SQL confirman aunque la transacción sea de solo lectura."""
    conn = _Connection()
    with pytest.raises(InvalidArgumentError) as raised:
        SyncQueryExecutor(lambda: conn, lambda _conn: None).execute_custom_many(sql, read_only=True, db_type="Oracle")
    assert raised.value.code == "READ_ONLY_NOT_A_QUERY"
    assert conn.log == []


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1 FROM dual",
        "\n  -- nota\n /* otra */ ((select 1 from dual))",
        "WITH c AS (SELECT 1 a FROM dual) SELECT a FROM c",
        "WITH function AS (SELECT 1 a FROM dual) SELECT a FROM function",
        "WITH function_x (a) AS (SELECT 1 FROM dual) SELECT a FROM function_x",
        "SELECT/**/1 FROM dual",
        "/***/ /* a * b ** / c **/ SELECT 1 /* d */ FROM dual",
        "-- nota\r\nSELECT 1 FROM dual",
        "-- a\r\r\nSELECT 1 FROM dual",
        'SELECT freq"Frecuencia" FROM t',
        "SELECT cafe\u0301, \u0e1b\u0e35\u0e48, \u00f1\u3000FROM t",
        "SELECT a FROM t START WITH function = 1 CONNECT BY PRIOR a = b",
        "SELECT Q'a A' a', '\x00\u200b' FROM dual /* \x00 */",
        "WITH function (a) AS (SELECT 1 FROM dual) SELECT a FROM function",
        "SELECT 'with function f', q'[it's with procedure p]', nq'!a'b!', \"with function f\" FROM dual",
        "SELECT date'2020-01-01', N'x', a$b, c#d FROM dual -- with function f",
    ],
)
def test_oracle_queries_are_sent(sql: str) -> None:
    require_query("oracle", sql)


def test_other_engines_do_not_check_the_statement() -> None:
    require_query("mysql", "SHOW TABLES")


def test_oracle_check_is_linear() -> None:
    started = time.perf_counter()
    for sql in (
        "/*" * 20_000 + "-- \n" * 20_000 + "(" * 20_000 + "x",
        "/**/" * 20_000 + "x",
        "/*" + "*" * 40_000,
        "q'[" * 20_000,
    ):
        with pytest.raises(InvalidArgumentError):
            require_query("oracle", sql)
    assert time.perf_counter() - started < 2


class _Pooled(_Connection):
    """Conexión de un pool de SQLAlchemy cuyo epílogo falla."""

    def __init__(self) -> None:
        super().__init__()
        self.invalidated = False

    def cursor(self) -> _Cursor:
        cursor = _Cursor(self.log)
        if self.log.count("<rollback>") == 2:
            raise OSError("cortada")
        return cursor

    def invalidate(self) -> None:
        self.invalidated = True


def test_connection_left_in_read_only_does_not_go_back_to_the_pool() -> None:
    conn = _Pooled()
    SyncQueryExecutor(lambda: conn, lambda _conn: None).execute_custom_many("SELECT 1", read_only=True, db_type="mysql")
    assert conn.invalidated


@pytest.mark.parametrize("read_only", [False, True])
@pytest.mark.parametrize("named", [False, True])
def test_cancelling_at_any_point_returns_the_connection(tmp_path: Path, read_only: bool, named: bool) -> None:
    """COR-03: cancelar durante la limpieza dejaba el manager sin su conexión."""
    pytest.importorskip("aiosqlite")
    if named and read_only:
        pytest.skip("las consultas con nombre no tienen read_only")

    async def query(manager: AsyncDatabaseManager) -> None:
        if named:
            await manager.get_tables()
        else:
            await manager.execute_custom_many("SELECT 1", read_only=read_only)

    async def run() -> tuple[int, list[int]]:
        stuck: list[int] = []
        for steps in range(400):
            async with AsyncDatabaseManager("sqlite", {"database": ":memory:"}) as manager:
                task = asyncio.create_task(query(manager))
                for _ in range(steps):
                    await asyncio.sleep(0)
                if task.done():
                    await task
                    return steps, stuck
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
                try:
                    await asyncio.wait_for(manager.execute_custom_many("CREATE TABLE x (a)"), 1)  # y en escritura
                except Exception:
                    stuck.append(steps)
        raise AssertionError("la consulta no termina")

    points, stuck = asyncio.run(run())
    assert points > 5
    assert stuck == []


def test_read_only_needs_a_known_engine() -> None:
    executor = SyncQueryExecutor(lambda: _Connection(), lambda _conn: None)
    with pytest.raises(ValueError, match="db_type"):
        executor.execute_custom_many("SELECT 1", read_only=True)


def test_without_options_nothing_changes() -> None:
    conn = _Connection()
    SyncQueryExecutor(lambda: conn, lambda _conn: None).execute_custom_many("SELECT 1")
    assert conn.log == ["SELECT 1"]


def _slow_query(steps: int) -> str:
    return f"WITH RECURSIVE c(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM c WHERE i < {steps}) SELECT COUNT(*) FROM c"


def test_async_sqlite_timeout_does_not_leave_the_session_in_read_only(tmp_path: Path) -> None:
    """La consulta seguía en el hilo de aiosqlite, la limpieza agotaba su plazo y ``query_only`` no se quitaba."""
    pytest.importorskip("aiosqlite")

    async def run() -> float:
        async with AsyncDatabaseManager("sqlite", {"database": str(tmp_path / "t.db")}) as manager:
            started = time.perf_counter()
            with pytest.raises(QueryTimeoutError):
                await manager.execute_custom_result(_slow_query(2_000_000_000), read_only=True, timeout=0.3)
            elapsed = time.perf_counter() - started
            await manager.execute_custom_many("CREATE TABLE z (a INT)")
            assert await manager.execute_custom_one("PRAGMA query_only") == (0,)
            return elapsed

    assert asyncio.run(run()) < 5


def test_async_sqlite_restores_the_session_even_if_the_cleanup_times_out(monkeypatch: pytest.MonkeyPatch) -> None:
    """Las órdenes que quitan la solo lectura quedan en la cola del hilo aunque se agote el plazo."""
    aiosqlite = pytest.importorskip("aiosqlite")
    monkeypatch.setattr("util_bbdd.executors.async_query_executor.CLEANUP_TIMEOUT_SECONDS", 0.05)

    async def no_interrupt(_self: Any) -> None:
        return None

    monkeypatch.setattr(aiosqlite.Connection, "interrupt", no_interrupt)

    async def run() -> Any:
        async with AsyncDatabaseManager("sqlite", {"database": ":memory:"}) as manager:
            with pytest.raises(QueryTimeoutError):
                await manager.execute_custom_result(_slow_query(3_000_000), read_only=True, timeout=0.05)
            await manager.execute_custom_many("CREATE TABLE z (a INT)")
            return await manager.execute_custom_one("PRAGMA query_only")

    assert asyncio.run(run()) == (0,)


def _aiomysql_connection(fail_at: str = "") -> Any:
    """Conexión con la forma de la de aiomysql: anota lo que se le envía y falla en la orden ``fail_at``."""

    class Connection(_Connection):
        closed = False

        async def _execute_command(self, command: int, payload: bytes) -> None:
            assert command == 0x1B
            self.log.append(f"varias sentencias: {'no' if payload == bytes([1, 0]) else 'sí'}")
            if self.log[-1] == fail_at:
                raise OSError("cortada")

        async def _read_packet(self) -> None:
            return None

        def close(self) -> None:
            self.closed = True

    Connection.__module__ = "aiomysql.connection"
    return Connection()


@pytest.mark.parametrize("fail_at", ["", "varias sentencias: no", "varias sentencias: sí"])
def test_async_mysql_sends_one_statement_only_while_in_read_only(fail_at: str) -> None:
    """aiomysql admite varias sentencias en un texto, y una de ellas podía quitar la solo lectura."""
    conn = _aiomysql_connection(fail_at)

    async def provide() -> Any:
        return conn

    async def release(_conn: Any) -> None:
        return None

    async def run() -> None:
        with suppress(DatabaseOperationError):
            await AsyncQueryExecutor(provide, release).execute_custom_many("SELECT 1", read_only=True, db_type="mysql")

    asyncio.run(run())
    log = conn.log
    off = log.index("varias sentencias: no")
    if fail_at.endswith("no"):
        assert "SELECT 1" not in log
        return
    query = log.index("SELECT 1")
    assert off < log.index(READ_ONLY_PRELUDE["mysql"][0]) < query < log.index(READ_ONLY_EPILOGUE["mysql"][0])
    assert log[-1] == "varias sentencias: sí"
    assert conn.closed is bool(fail_at)  # si no se pudo restaurar, no vuelve al pool
