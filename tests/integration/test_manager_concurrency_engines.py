"""Managers usados desde varias tareas o hilos a la vez, contra motores reales (10.6.0: COR-05, COR-07 y COR-09).

Cada motor se salta sin su variable: ``UTIL_BBDD_TEST_<POSTGRESQL|MYSQL|MARIADB|ORACLE|MSSQL>_URL`` y, para HSQLDB,
``UTIL_BBDD_TEST_HSQLDB_JAR`` y ``UTIL_BBDD_TEST_HSQLDB_SERVER_URL`` (ver ``test_hsqldb_server.py``).
"""

from __future__ import annotations

import asyncio
import os
import threading
import uuid

from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from typing import Any

import pytest

from sqlalchemy.engine import make_url

from util_bbdd import AsyncDatabaseManager, SyncDatabaseManager
from util_bbdd.factory.pool_factory import PoolFactory

pytestmark = [pytest.mark.integration]

ASYNC_ENGINES = ["postgresql", "mysql", "mariadb", "oracle", "sqlserver"]
SYNC_ENGINES = [*ASYNC_ENGINES, "hsqldb"]
TASKS = 6
ROUNDS = 3


def _params(engine: str) -> dict[str, Any]:
    if engine == "hsqldb":
        jar, url = os.environ.get("UTIL_BBDD_TEST_HSQLDB_JAR"), os.environ.get("UTIL_BBDD_TEST_HSQLDB_SERVER_URL")
        if not jar or not url:
            pytest.skip("sin UTIL_BBDD_TEST_HSQLDB_JAR o UTIL_BBDD_TEST_HSQLDB_SERVER_URL")
        return {"user": "SA", "password": "", "jdbc_url": url, "jdbc_jar": jar}
    env = f"UTIL_BBDD_TEST_{'MSSQL' if engine == 'sqlserver' else engine.upper()}_URL"
    raw = os.environ.get(env)
    if not raw:
        pytest.skip(f"sin {env}")
    parsed = make_url(raw)
    params = {"host": parsed.host, "port": parsed.port, "user": parsed.username, "password": parsed.password}
    if engine == "oracle":
        return {**params, "service_name": parsed.query.get("service_name") or parsed.database}
    if engine == "sqlserver":
        return {**params, "database": parsed.database, "tls_mode": "require"}
    return {**params, "database": parsed.database}


def _select(engine: str) -> str:
    return {"oracle": "SELECT 7 FROM dual", "hsqldb": "VALUES (7)"}.get(engine, "SELECT 7")


def _run(connection: Any, sql: str) -> None:
    cursor = connection.cursor()
    try:
        cursor.execute(sql)
    finally:
        cursor.close()


@pytest.fixture
def make_tables() -> Iterator[Callable[[str, int], list[str]]]:
    """Crea tablas con una columna propia cada una (``c0``, ``c1``…): una lectura cruzada entre hilos se nota."""
    created: list[tuple[str, str]] = []

    def execute(engine: str, statements: list[str]) -> None:
        with SyncDatabaseManager(engine, _params(engine), use_pool=False) as manager:
            connection = manager.get_connection()
            for sql in statements:
                _run(connection, sql)
            connection.commit()

    def make(engine: str, count: int) -> list[str]:
        names = [f"zz_mc_{uuid.uuid4().hex[:8]}" for _ in range(count)]
        execute(engine, [f"CREATE TABLE {name} (c{i} INT)" for i, name in enumerate(names)])
        created.extend((engine, name) for name in names)
        return names

    yield make
    for engine in {engine for engine, _ in created}:
        with suppress(Exception):
            execute(engine, [f"DROP TABLE {name}" for owner, name in created if owner == engine])


@pytest.mark.parametrize("engine", ASYNC_ENGINES)
def test_first_queries_at_once_open_one_pool(engine: str) -> None:
    params = {**_params(engine), "pool_size": 2}
    pools: list[Any] = []

    async def _factory(db_type: str, conn_params: dict[str, Any]) -> Any:
        pools.append(await PoolFactory.create_async_pool(db_type, conn_params))
        return pools[-1]

    async def _scenario() -> None:
        manager = AsyncDatabaseManager(engine, params, pool_factory=_factory)
        rows = await asyncio.gather(*(manager.execute_custom_one(_select(engine)) for _ in range(TASKS)))
        assert rows == [(7,)] * TASKS
        engines = await asyncio.gather(*(manager.get_sqlalchemy_engine() for _ in range(TASKS)))
        assert len({id(item) for item in engines}) == 1
        await manager.close()

    asyncio.run(asyncio.wait_for(_scenario(), 60))
    assert len(pools) == 1
    assert pools[0]._closed


@pytest.mark.parametrize("engine", ASYNC_ENGINES)
def test_engine_requested_while_close_waits_for_a_connection(engine: str) -> None:
    async def _scenario() -> None:
        manager = AsyncDatabaseManager(engine, {**_params(engine), "pool_size": 2, "close_timeout": 20})
        connection = await manager.get_connection()
        closing = asyncio.create_task(manager.close("graceful"))
        await asyncio.sleep(0.2)
        assert await asyncio.wait_for(manager.get_sqlalchemy_engine(), 10) is not None
        await manager.release_connection(connection)
        await asyncio.wait_for(closing, 10)
        assert manager.pool_connection is None

    asyncio.run(asyncio.wait_for(_scenario(), 60))


@pytest.mark.parametrize("engine", SYNC_ENGINES)
def test_threads_share_one_sync_engine(engine: str) -> None:
    if engine == "hsqldb":
        pytest.skip("HSQLDB no tiene Engine de SQLAlchemy")
    start = threading.Barrier(TASKS)
    with SyncDatabaseManager(engine, _params(engine)) as manager, ThreadPoolExecutor(TASKS) as executor:

        def _request(_index: int) -> Any:
            start.wait(30)
            return manager.get_sqlalchemy_engine()

        assert len({id(item) for item in executor.map(_request, range(TASKS), timeout=60)}) == 1


@pytest.mark.parametrize("engine", SYNC_ENGINES)
def test_threads_read_the_catalog_at_once(engine: str, make_tables: Callable[[str, int], list[str]]) -> None:
    tables = make_tables(engine, TASKS)
    for _ in range(ROUNDS):  # manager nuevo: el diagnóstico de charset de MariaDB y MySQL se hace en la primera lectura
        start = threading.Barrier(TASKS)
        with SyncDatabaseManager(engine, _params(engine)) as manager, ThreadPoolExecutor(TASKS) as executor:

            def _read(index: int, manager: SyncDatabaseManager = manager, start: Any = start) -> list[str]:
                start.wait(30)
                snapshot = manager.get_schema_metadata()
                names = {table.name.lower(): table.name for table in snapshot.tables()}
                return [column.name.lower() for column in snapshot.columns(names[tables[index]])]

            assert list(executor.map(_read, range(TASKS), timeout=120)) == [[f"c{i}"] for i in range(TASKS)]


@pytest.mark.parametrize(("engine", "kept"), [("sqlserver", 0), ("mariadb", 0), ("hsqldb", 1)])
def test_sync_engines_that_cannot_detect_pending_changes(
    engine: str, kept: int, make_tables: Callable[[str, int], list[str]]
) -> None:
    """Límite documentado en ``docs/api/query_execution.md``: si cambia, hay que cambiar también esa tabla.

    SQL Server y MariaDB no informan y la consulta deshace los cambios; HSQLDB confirma cada sentencia.
    """
    (table,) = make_tables(engine, 1)
    with SyncDatabaseManager(engine, _params(engine), use_pool=False) as manager:
        _run(manager.get_connection(), f"INSERT INTO {table} VALUES (1)")
        assert manager.execute_custom_one(_select(engine), read_only=True) == (7,)
        assert manager.execute_custom_one(f"SELECT COUNT(*) FROM {table}") == (kept,)
