"""COR-07: ``read_only=True`` no deshace los cambios sin confirmar del usuario en motores reales.

Requiere ``UTIL_BBDD_TEST_<MOTOR>_URL`` de cada motor. No están SQL Server ni MariaDB síncrono: su driver no permite saber
si hay cambios pendientes y la consulta los sigue deshaciendo (documentado en ``docs/api/query_execution.md``).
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
from util_bbdd.async_utils import maybe_await
from util_bbdd.exceptions import DatabaseOperationError, MetadataError
from util_bbdd.managers._catalog_executor import ManagerCatalogExecutor

pytestmark = [pytest.mark.integration]


def _params(engine: str) -> dict[str, Any]:
    raw = os.environ.get(f"UTIL_BBDD_TEST_{engine.upper()}_URL")
    if not raw:
        pytest.skip(f"sin UTIL_BBDD_TEST_{engine.upper()}_URL")
    url = make_url(raw)
    params = {"host": url.host, "port": url.port, "user": url.username, "password": url.password}
    if engine == "oracle":
        return {**params, "service_name": url.query.get("service_name") or url.database}
    return {**params, "database": url.database}


def _read(engine: str) -> str:
    """Consulta para ``read_only`` que no usa la tabla: Oracle no la lee ahí recién creada (ORA-01466)."""
    return "SELECT 7 FROM dual" if engine == "oracle" else "SELECT 7"


def _run(connection: Any, sql: str) -> None:
    cursor = connection.cursor()
    try:
        cursor.execute(sql)
    finally:
        cursor.close()


@pytest.fixture
def make_table() -> Iterator[Callable[[str], str]]:
    created: list[tuple[str, str]] = []

    def execute(engine: str, sql: str) -> None:
        with SyncDatabaseManager(engine, _params(engine), use_pool=False) as manager:
            _run(manager.get_connection(), sql)
            manager.get_connection().commit()

    def make(engine: str) -> str:
        name = f"zz_rp_{uuid.uuid4().hex[:8]}"
        execute(engine, f"CREATE TABLE {name} (a INT)")
        created.append((engine, name))
        return name

    yield make
    for engine, name in created:
        with suppress(Exception):
            execute(engine, f"DROP TABLE {name}")


@pytest.mark.parametrize("engine", ["postgresql", "mysql", "oracle"])
def test_sync_rejects_only_with_pending_changes(engine: str, make_table: Callable[[str], str]) -> None:
    count = f"SELECT COUNT(*) FROM {make_table(engine)}"
    insert = count.replace("SELECT COUNT(*) FROM", "INSERT INTO") + " VALUES (1)"
    read = _read(engine)
    with SyncDatabaseManager(engine, _params(engine), use_pool=False) as manager:
        connection = manager.get_connection()
        manager.execute_custom_many(count)  # en PostgreSQL, leer ya abre una transacción
        assert manager.execute_custom_one(read, read_only=True) == (7,)
        assert manager.execute_custom_one(read, read_only=True) == (7,)

        _run(connection, insert)
        with pytest.raises(DatabaseOperationError) as raised:
            manager.execute_custom_one(read, read_only=True)
        assert raised.value.code == "READ_ONLY_PENDING_CHANGES"
        assert manager.execute_custom_one(count) == (1,)

        connection.commit()
        assert manager.execute_custom_one(read, read_only=True) == (7,)
        assert manager.execute_custom_one(count) == (1,)


@pytest.mark.parametrize("engine", ["mysql", "mariadb", "oracle"])
def test_async_rejects_only_with_pending_changes(engine: str, make_table: Callable[[str], str]) -> None:
    count = f"SELECT COUNT(*) FROM {make_table(engine)}"
    insert = count.replace("SELECT COUNT(*) FROM", "INSERT INTO") + " VALUES (1)"
    read = _read(engine)

    async def _scenario() -> None:
        async with AsyncDatabaseManager(engine, _params(engine), use_pool=False) as manager:
            connection = await manager.get_connection()
            await manager.execute_custom_many(count)
            assert await manager.execute_custom_one(read, read_only=True) == (7,)

            cursor = await maybe_await(connection.cursor())
            await cursor.execute(insert)  # como el usuario: ``execute_custom_*`` ya lo confirmaría (11.0.0)
            await maybe_await(cursor.close())
            with pytest.raises(DatabaseOperationError) as raised:
                await manager.execute_custom_one(read, read_only=True)
            assert raised.value.code == "READ_ONLY_PENDING_CHANGES"
            assert await manager.execute_custom_one(count) == (1,)

            await connection.commit()
            assert await manager.execute_custom_one(read, read_only=True) == (7,)
            assert await manager.execute_custom_one(count) == (1,)

    asyncio.run(_scenario())


def test_asyncpg_rejects_inside_a_transaction_of_the_user(make_table: Callable[[str], str]) -> None:
    table = make_table("postgresql")

    async def _scenario() -> None:
        async with AsyncDatabaseManager("postgresql", _params("postgresql"), use_pool=False) as manager:
            connection = await manager.get_connection()
            async with connection.transaction():
                await connection.execute(f"INSERT INTO {table} VALUES (1)")
                with pytest.raises(DatabaseOperationError) as raised:  # antes se aceptaba, en un SAVEPOINT
                    await manager.execute_custom_many(f"DELETE FROM {table} RETURNING a", read_only=True)
                assert raised.value.code == "READ_ONLY_PENDING_CHANGES"
            assert await manager.execute_custom_one(f"SELECT COUNT(*) FROM {table}", read_only=True) == (1,)

    asyncio.run(_scenario())


@pytest.mark.parametrize(
    ("engine", "kept"),
    [("postgresql", 0), ("mysql", 1), ("mariadb", 1), ("oracle", 1)],
)
def test_failed_catalog_read(engine: str, kept: int, make_table: Callable[[str], str]) -> None:
    """El error solo anula la transacción en PostgreSQL; en el resto, los cambios del usuario siguen ahí."""
    table = make_table(engine)
    with SyncDatabaseManager(engine, _params(engine), use_pool=False) as manager:
        connection = manager.get_connection()
        _run(connection, f"INSERT INTO {table} VALUES (1)")
        catalog = ManagerCatalogExecutor(manager.get_connection, lambda _c: None)

        with pytest.raises(MetadataError):
            catalog.fetch_all("SELECT a FROM zz_no_existe", {})

        assert manager.execute_custom_one(f"SELECT COUNT(*) FROM {table}") == (kept,)
