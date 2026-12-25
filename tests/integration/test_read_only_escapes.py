"""COR-08 (10.2.0): ``read_only=True`` no deja escribir aunque la sentencia confirme por su cuenta.

Requiere ``UTIL_BBDD_TEST_<MOTOR>_URL`` de cada motor. SQL Server no está: no tiene transacciones de solo lectura.
"""

from __future__ import annotations

import asyncio
import os
import uuid

from collections.abc import Callable, Iterator
from contextlib import suppress
from typing import Any

import pytest

from sqlalchemy.engine import make_url

from util_bbdd import AsyncDatabaseManager, SyncDatabaseManager
from util_bbdd.exceptions import DatabaseException, QueryTimeoutError

pytestmark = [pytest.mark.integration]


def _params(engine: str) -> dict[str, Any]:
    raw = os.environ.get(f"UTIL_BBDD_TEST_{engine.upper()}_URL")
    if not raw:
        pytest.skip(f"sin UTIL_BBDD_TEST_{engine.upper()}_URL")
    url = make_url(raw)
    params = {"host": url.host, "port": url.port, "user": url.username, "password": url.password, "pool_size": 1}
    if engine == "oracle":
        return {**params, "max_overflow": 0, "service_name": url.query.get("service_name") or url.database}
    return {**params, "database": url.database}


#: Sentencias que escriben por engine; ``{t}`` es una tabla con una fila y ``{n}`` un nombre libre.
ESCAPES = [
    ("postgresql", "COMMIT; DELETE FROM {t}; COMMIT"),
    ("postgresql", "SET TRANSACTION READ WRITE; DELETE FROM {t}; COMMIT"),
    ("postgresql", "DROP TABLE {t}"),
    ("mysql", "DELETE FROM {t}"),
    ("mysql", "DROP TABLE {t}"),
    ("mysql", "CREATE TABLE {n} (a INT)"),
    ("mysql", "TRUNCATE TABLE {t}"),
    ("mysql", "COMMIT; SET SESSION TRANSACTION READ WRITE; DELETE FROM {t}; COMMIT"),
    ("mysql", "SELECT 1; COMMIT; SET SESSION TRANSACTION READ WRITE; DELETE FROM {t}; COMMIT"),
    ("mariadb", "DELETE FROM {t}"),
    ("mariadb", "DROP TABLE {t}"),
    ("mariadb", "CREATE TABLE {n} (a INT)"),
    ("mariadb", "TRUNCATE TABLE {t}"),
    ("mariadb", "COMMIT; SET SESSION TRANSACTION READ WRITE; DELETE FROM {t}; COMMIT"),
    ("mariadb", "SELECT 1; COMMIT; SET SESSION TRANSACTION READ WRITE; DELETE FROM {t}; COMMIT"),
    ("oracle", "DROP TABLE {t} PURGE"),
    ("oracle", "CREATE TABLE {n} (a NUMBER)"),
    ("oracle", "BEGIN COMMIT; DELETE FROM {t}; COMMIT; END;"),
    ("oracle", "/* a */ CREATE TABLE {n} AS /* b */ SELECT * FROM {t}"),
    ("oracle", "/**/ BEGIN DELETE FROM {t}; COMMIT; /**/ SELECT 1 INTO x FROM dual; END;"),
    (
        "oracle",
        "WITH FUNCTION f RETURN NUMBER IS PRAGMA AUTONOMOUS_TRANSACTION; BEGIN DELETE FROM {t}; COMMIT; RETURN 1; END; SELECT f FROM dual",
    ),
    (
        "oracle",
        "WITH --a\r--b\nFUNCTION f RETURN NUMBER IS PRAGMA AUTONOMOUS_TRANSACTION; BEGIN DELETE FROM {t}; COMMIT; RETURN 1; END; SELECT f FROM dual",
    ),
    (
        "oracle",
        'WITH FUNCTION"f" RETURN NUMBER IS PRAGMA AUTONOMOUS_TRANSACTION; BEGIN DELETE FROM {t}; COMMIT; RETURN 1; END; SELECT "f" FROM dual',
    ),
    (
        "oracle",
        "SELECT /*+ WITH_PLSQL */ * FROM (WITH FUNCTION f RETURN NUMBER IS PRAGMA AUTONOMOUS_TRANSACTION; BEGIN DELETE FROM {t}; COMMIT; RETURN 1; END; SELECT f FROM dual)",
    ),
    (
        "oracle",
        "SELECT /*+ WITH_PLSQL */ q'a A' a' v, x.* FROM (WITH FUNCTION f RETURN NUMBER IS PRAGMA AUTONOMOUS_TRANSACTION; BEGIN DELETE FROM {t}; COMMIT; RETURN 1; END; SELECT f FROM dual) x --'",
    ),
    (
        "oracle",
        "WITH FUNCTION \u0301f RETURN NUMBER IS PRAGMA AUTONOMOUS_TRANSACTION; BEGIN DELETE FROM {t}; COMMIT; RETURN 1; END; SELECT \u0301f FROM dual",
    ),
]


@pytest.fixture
def make_table() -> Iterator[Callable[[str], tuple[str, str]]]:
    created: list[tuple[str, str]] = []

    def make(engine: str) -> tuple[str, str]:
        name = f"zz_ro_{uuid.uuid4().hex[:8]}"
        created.append((engine, name))
        _execute(engine, f"CREATE TABLE {name} (a INT)", f"INSERT INTO {name} VALUES (1)")
        return name, f"{name}_n"

    yield make
    for engine, name in created:
        for table in (name, f"{name}_n"):
            with suppress(Exception):
                _execute(engine, f"DROP TABLE {table}")


def _execute(engine: str, *statements: str) -> None:
    with SyncDatabaseManager(engine, _params(engine), use_pool=False) as manager:
        connection = manager.get_connection()
        cursor = connection.cursor()
        for statement in statements:
            cursor.execute(statement)
        cursor.close()
        connection.commit()


def _exists(manager: SyncDatabaseManager, table: str) -> bool:
    """Se lee sin ``read_only``: en una transacción de solo lectura, Oracle rechaza una tabla recién creada (ORA-01466)."""
    try:
        manager.execute_custom_many(f"SELECT a FROM {table}")
    except DatabaseException:
        return False
    return True


def _insert(connection: Any, table: str) -> None:
    cursor = connection.cursor()
    cursor.execute(f"INSERT INTO {table} VALUES (2)")
    cursor.close()
    connection.commit()


def _write(manager: SyncDatabaseManager, table: str) -> None:
    """Una escritura normal con la misma conexión del pool (``pool_size=1``)."""
    connection = manager.get_connection()
    try:
        _insert(connection, table)
    finally:
        manager.release_connection(connection)


@pytest.mark.parametrize(("engine", "escape"), ESCAPES)
def test_sync_read_only_does_not_write(make_table: Any, engine: str, escape: str) -> None:
    table, free = make_table(engine)
    with SyncDatabaseManager(engine, _params(engine)) as manager:
        with pytest.raises((DatabaseException, ValueError)):
            manager.execute_custom_many(escape.format(t=table, n=free), read_only=True)
        assert manager.execute_custom_many(f"SELECT a FROM {table}") == [(1,)]
        assert not _exists(manager, free)
        _write(manager, table)
        assert manager.execute_custom_one(f"SELECT COUNT(*) FROM {table}") == (2,)


@pytest.mark.parametrize(("engine", "escape"), ESCAPES)
def test_async_read_only_does_not_write(make_table: Any, engine: str, escape: str) -> None:
    table, free = make_table(engine)

    async def run() -> tuple[Any, bool]:
        async with AsyncDatabaseManager(engine, _params(engine)) as manager:
            with pytest.raises((DatabaseException, ValueError)):
                await manager.execute_custom_many(escape.format(t=table, n=free), read_only=True)
            rows = await manager.execute_custom_many(f"SELECT a FROM {table}")
            try:
                await manager.execute_custom_many(f"SELECT a FROM {free}")
            except DatabaseException:
                return rows, False
            return rows, True

    rows, exists = asyncio.run(run())
    assert [tuple(row) for row in rows] == [(1,)]
    assert not exists


@pytest.mark.parametrize("engine", ["mysql", "mariadb"])
def test_async_connection_admits_several_statements_afterwards(make_table: Any, engine: str) -> None:
    """Solo se impiden durante la consulta de solo lectura; después la conexión queda como estaba."""
    table, _free = make_table(engine)

    async def run() -> Any:
        async with AsyncDatabaseManager(engine, {**_params(engine), "max_overflow": 0}) as manager:
            for sql in ("SELECT 1", "SELECT nada"):
                with suppress(DatabaseException):
                    await manager.execute_custom_many(sql, read_only=True)
                connection = await manager.get_connection()
                try:
                    async with connection.cursor() as cursor:
                        await cursor.execute(f"INSERT INTO {table} VALUES (2); INSERT INTO {table} VALUES (3)")
                        while await cursor.nextset():
                            pass
                    await connection.commit()
                finally:
                    await manager.release_connection(connection)
            return await manager.execute_custom_one(f"SELECT COUNT(*) FROM {table}")

    assert asyncio.run(run()) == (5,)


@pytest.mark.parametrize("engine", ["mysql", "mariadb"])
def test_session_keeps_its_own_read_only_setting(make_table: Any, engine: str) -> None:
    """Si la sesión ya estaba en solo lectura, sigue estándolo."""
    table, _free = make_table(engine)
    with SyncDatabaseManager(engine, _params(engine), use_pool=False) as manager:
        connection = manager.get_connection()
        cursor = connection.cursor()
        cursor.execute("SET SESSION TRANSACTION READ ONLY")
        cursor.close()
        connection.rollback()
        assert manager.execute_custom_many(f"SELECT a FROM {table}", read_only=True) == [(1,)]
        with pytest.raises(Exception, match="READ ONLY"):
            _insert(connection, table)


def test_mysql_driver_with_a_mariadb_server(make_table: Any) -> None:
    """La variable de la sesión se llama distinto en cada servidor."""
    table, _free = make_table("mariadb")
    with SyncDatabaseManager("mysql", _params("mariadb")) as manager:
        with pytest.raises(DatabaseException):
            manager.execute_custom_many(f"DROP TABLE {table}", read_only=True)
        assert manager.execute_custom_many(f"SELECT a FROM {table}", read_only=True) == [(1,)]
        _write(manager, table)


class TestPostgresqlExtendedProtocol:
    """El protocolo extendido no cambia lo que ya funcionaba."""

    @pytest.fixture
    def manager(self) -> Iterator[SyncDatabaseManager]:
        with SyncDatabaseManager("postgresql", _params("postgresql")) as manager:
            yield manager

    @pytest.mark.parametrize(
        ("sql", "params", "expected"),
        [
            ("SELECT 1;", None, [(1,)]),
            ("SELECT '100%' AS p", None, [("100%",)]),
            ("SELECT 'a%' || %(x)s::text", {"x": "b"}, None),
            ("SELECT 1 -- fin", None, [(1,)]),
            ("SHOW transaction_read_only", None, [("on",)]),
            ("SELECT NULL::int, ARRAY[1,2], '{\"a\":1}'::jsonb", None, [(None, [1, 2], {"a": 1})]),
        ],
    )
    def test_queries(self, manager: SyncDatabaseManager, sql: str, params: Any, expected: Any) -> None:
        sql = sql.replace("'a%'", "'a%%'") if params else sql
        assert manager.execute_custom_many(sql, params, read_only=True) == (expected or [("a%b",)])

    def test_table_changed_between_two_queries(self, manager: SyncDatabaseManager, make_table: Any) -> None:
        """Una sentencia preparada fallaría: «cached plan must not change result type»."""
        table, _free = make_table("postgresql")
        assert manager.execute_custom_many(f"SELECT * FROM {table}", read_only=True) == [(1,)]
        _execute("postgresql", f"ALTER TABLE {table} ADD b INT")
        assert manager.execute_custom_many(f"SELECT * FROM {table}", read_only=True) == [(1, None)]

    def test_result_columns_and_max_rows(self, manager: SyncDatabaseManager) -> None:
        result = manager.execute_custom_result(
            "SELECT g AS n FROM generate_series(1, 5000) g", read_only=True, max_rows=3
        )
        assert result.columns == ("n",)
        assert result.rows == [(1,), (2,), (3,)]

    def test_errors_keep_their_cause(self, manager: SyncDatabaseManager) -> None:
        import psycopg

        with pytest.raises(DatabaseException) as raised:
            manager.execute_custom_many("SELECT 1/0", read_only=True)
        assert isinstance(raised.value.__cause__, psycopg.errors.DivisionByZero)
        with pytest.raises(QueryTimeoutError):
            manager.execute_custom_result("SELECT pg_sleep(5)", read_only=True, timeout=0.3)
        assert manager.execute_custom_many("SELECT 1", read_only=True) == [(1,)]
