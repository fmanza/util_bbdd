"""CON-1 (10.2.0): el pool de SQL Server no reparte conexiones rotas ni con cambios de otro.

Requiere ``UTIL_BBDD_TEST_MSSQL_URL`` con permiso para ``KILL``; ``pyodbc`` y aioodbc, además, un ODBC Driver.
"""

from __future__ import annotations

import asyncio
import os
import threading
import time
import uuid

from collections.abc import Iterator
from typing import Any

import pytest

from sqlalchemy.engine import make_url

from util_bbdd import AsyncDatabaseManager, SyncDatabaseManager
from util_bbdd.connection.sqlserver.pool_connection_sqlserver import PoolConnection

pytestmark = [pytest.mark.integration]
DRIVERS = ["pymssql", "pyodbc", "mssql_python"]


@pytest.fixture
def params() -> dict[str, Any]:
    raw = os.environ.get("UTIL_BBDD_TEST_MSSQL_URL")
    if not raw:
        pytest.skip("sin UTIL_BBDD_TEST_MSSQL_URL")
    url = make_url(raw)
    return {"host": url.host, "port": url.port, "user": url.username, "password": url.password,
            "database": url.database, "pool_size": 1, "max_overflow": 0, "pool_timeout": 10}  # fmt: skip


@pytest.fixture
def admin(params: dict[str, Any]) -> Iterator[Any]:
    pymssql = pytest.importorskip("pymssql")
    connection = pymssql.connect(
        server=params["host"], port=str(params["port"]), user=params["user"], password=params["password"],
        database=params["database"], autocommit=True,
    )  # fmt: skip
    yield connection.cursor()
    connection.close()


@pytest.fixture
def table(admin: Any) -> Iterator[str]:
    name = f"zz_pool_{uuid.uuid4().hex[:8]}"
    admin.execute(f"CREATE TABLE {name} (id INT PRIMARY KEY, v INT); INSERT INTO {name} VALUES (1, 0)")
    yield name
    admin.execute(f"DROP TABLE {name}")


def _run(connection: Any, sql: str) -> Any:
    cursor = connection.cursor()
    cursor.execute(sql)
    row = cursor.fetchone() if cursor.description else None
    cursor.close()
    return row and row[0]


@pytest.fixture(params=DRIVERS)
def pool(request: pytest.FixtureRequest, params: dict[str, Any]) -> Iterator[PoolConnection]:
    pytest.importorskip(request.param)
    native = PoolConnection({**params, "driver": request.param})
    yield native
    native.close(force=True)


def test_uncommitted_change_is_undone_on_return(pool: PoolConnection, table: str, admin: Any) -> None:
    connection = pool.get_connection()
    _run(connection, f"UPDATE {table} SET v = 9 WHERE id = 1")
    pool.close_connection(connection)

    admin.execute(f"SET LOCK_TIMEOUT 2000; SELECT v FROM {table}")  # antes: error 1222, fila bloqueada
    assert admin.fetchone()[0] == 0

    other = pool.get_connection()
    assert other is connection
    other.commit()  # antes confirmaba el cambio ajeno
    pool.close_connection(other)
    admin.execute(f"SELECT v FROM {table}")
    assert admin.fetchone()[0] == 0


def test_committed_change_is_kept(pool: PoolConnection, table: str, admin: Any) -> None:
    connection = pool.get_connection()
    _run(connection, f"UPDATE {table} SET v = 5 WHERE id = 1")
    connection.commit()
    pool.close_connection(connection)
    admin.execute(f"SELECT v FROM {table}")
    assert admin.fetchone()[0] == 5


def test_healthy_connection_is_reused(pool: PoolConnection) -> None:
    """Ni las filas sin leer ni ``autocommit`` hacen pasar por rota una conexión sana."""
    connection = pool.get_connection()
    cursor = connection.cursor()
    cursor.execute("SELECT name FROM sys.all_objects")
    cursor.fetchone()
    pool.close_connection(connection)
    assert pool.get_connection() is connection


def test_killed_session_is_replaced_for_the_waiting_thread(pool: PoolConnection, admin: Any) -> None:
    connection = pool.get_connection()
    admin.execute(f"KILL {_run(connection, 'SELECT @@SPID')}")
    received: list[Any] = []

    def wait() -> None:
        other = pool.get_connection()
        received.append(_run(other, "SELECT 7"))
        pool.close_connection(other)

    waiter = threading.Thread(target=wait)
    waiter.start()
    time.sleep(0.3)
    pool.close_connection(connection)
    waiter.join(timeout=30)
    assert received == [7]


def test_session_killed_while_idle_is_replaced(
    pool: PoolConnection, admin: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("util_bbdd.connection.sqlserver.pool_connection_sqlserver._IDLE_CHECK_SECONDS", 0)
    connection = pool.get_connection()
    session = _run(connection, "SELECT @@SPID")
    pool.close_connection(connection)
    admin.execute(f"KILL {session}")
    time.sleep(0.3)
    for _ in range(3):
        other = pool.get_connection()
        assert _run(other, "SELECT 7") == 7
        pool.close_connection(other)


def test_manager_recovers_from_a_killed_session(params: dict[str, Any], admin: Any) -> None:
    with SyncDatabaseManager("sqlserver", params) as manager:
        admin.execute(f"KILL {manager.execute_custom_many('SELECT @@SPID')[0][0]}")
        time.sleep(0.3)
        failures = 0
        for _ in range(5):
            try:
                assert manager.execute_custom_many("SELECT 7") == [(7,)]
            except Exception:
                failures += 1
    assert failures <= 1  # antes: todas


def test_async_change_is_undone_and_waiter_gets_a_connection(params: dict[str, Any], table: str, admin: Any) -> None:
    pytest.importorskip("aioodbc")

    async def run() -> Any:
        manager = AsyncDatabaseManager("sqlserver", params)
        await manager.init()
        try:
            connection = await manager.get_connection()
            cursor = await connection.cursor()
            await cursor.execute(f"UPDATE {table} SET v = 9 WHERE id = 1")
            await cursor.close()
            await manager.release_connection(connection)

            connection = await manager.get_connection()
            cursor = await connection.cursor()
            await cursor.execute("SELECT @@SPID")
            session = (await cursor.fetchone())[0]
            await cursor.close()
            waiter = asyncio.create_task(manager.execute_custom_many("SELECT 7"))
            await asyncio.sleep(0.2)
            admin.execute(f"KILL {session}")
            await asyncio.sleep(0.3)
            await manager.release_connection(connection)
            return await asyncio.wait_for(waiter, 8)
        finally:
            await manager.close()

    assert asyncio.run(run()) == [(7,)]
    admin.execute(f"SET LOCK_TIMEOUT 2000; SELECT v FROM {table}")
    assert admin.fetchone()[0] == 0
