"""Parámetros ``:nombre``, sentencias sin filas y su aviso, y cierre cancelado, en motores reales (10.8.0).

Requiere ``UTIL_BBDD_TEST_<MOTOR>_URL`` de cada motor. Crea y borra sus tablas ``zz_uc_*``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from sqlalchemy.engine import make_url

from util_bbdd import AsyncDatabaseManager, SyncDatabaseManager

pytestmark = [pytest.mark.integration]

ENGINES = ["postgresql", "mariadb", "mysql", "oracle", "sqlserver"]
ENVS = {"sqlserver": "UTIL_BBDD_TEST_MSSQL_URL"}
NOTICE = "cambios sin confirmar"


def _params(engine: str) -> dict[str, Any]:
    env = ENVS.get(engine, f"UTIL_BBDD_TEST_{engine.upper()}_URL")
    raw = os.environ.get(env)
    if not raw:
        pytest.skip(f"sin {env}")
    url = make_url(raw)
    params = {"host": url.host, "port": url.port, "user": url.username, "password": url.password}
    if engine == "oracle":
        return {**params, "service_name": url.query.get("service_name") or url.database}
    return {**params, "database": url.database}


def _commit(engine: str, sql: str) -> None:
    with SyncDatabaseManager(engine, _params(engine), use_pool=False) as manager:
        manager.execute_custom_many(sql)
        manager.get_connection().commit()


def _count(engine: str, table: str) -> int:
    with SyncDatabaseManager(engine, _params(engine), use_pool=False) as manager:
        row = manager.execute_custom_one(f"SELECT COUNT(*) FROM {table}")
    assert row is not None
    return int(row[0])


@pytest.fixture
def table(engine: str) -> Iterator[str]:
    name = f"zz_uc_{uuid.uuid4().hex[:8]}"
    _commit(engine, f"CREATE TABLE {name} (a INT)")
    yield name
    _commit(engine, f"DROP TABLE {name}")


@pytest.fixture
def notices(caplog: pytest.LogCaptureFixture) -> Callable[[], int]:
    caplog.set_level(logging.WARNING)

    def count() -> int:
        found = sum(NOTICE in record.getMessage() for record in caplog.records)
        caplog.clear()
        return found

    return count


def _queries(path: Path, engine: str, table: str) -> Path:
    file = path / "queries.json"
    file.write_text(json.dumps({engine: {"alta": f"INSERT INTO {table} VALUES (1)"}}), encoding="utf-8")
    return file


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("use_pool", [True, False])
def test_sync_insert_does_not_fail_and_warns(
    engine: str, use_pool: bool, table: str, notices: Callable[[], int], tmp_path: Path
) -> None:
    insert = f"INSERT INTO {table} VALUES (1)"
    calls: list[Callable[[SyncDatabaseManager], Any]] = [
        lambda m: m.execute_custom_many(insert),
        lambda m: m.execute_custom_one(insert),
        lambda m: m.execute_custom_result(insert).rows,
        lambda m: m.execute_query_many("alta"),
        lambda m: m.execute_query_one("alta"),
    ]
    for call, expected in zip(calls, ([], None, [], [], None), strict=True):
        notices()
        with SyncDatabaseManager(
            engine, _params(engine), use_pool=use_pool, queries_file=_queries(tmp_path, engine, table)
        ) as manager:
            manager.execute_custom_many(f"SELECT a FROM {table}")
            assert notices() == 0
            assert call(manager) == expected
            assert notices() == 1
    assert _count(engine, table) == 0


@pytest.mark.parametrize("engine", ENGINES)
def test_sync_commit_saves_and_starts_again(engine: str, table: str, notices: Callable[[], int]) -> None:
    insert = f"INSERT INTO {table} VALUES (1)"
    with SyncDatabaseManager(engine, _params(engine), use_pool=False) as manager:
        manager.execute_custom_many(insert)
        manager.execute_custom_many(insert)
        assert notices() == 1
        manager.get_connection().commit()
        if engine != "sqlserver":  # no dice si la transacción ha terminado
            manager.execute_custom_many(insert)
            assert notices() == 1
            manager.get_connection().rollback()
    assert _count(engine, table) == 2


@pytest.mark.parametrize("engine", ["postgresql", "mariadb", "mysql"])
def test_user_transaction_does_not_warn(engine: str, table: str, notices: Callable[[], int]) -> None:
    with SyncDatabaseManager(engine, _params(engine), use_pool=False) as manager:
        for sql in ("BEGIN", f"INSERT INTO {table} VALUES (1)", f"SELECT a FROM {table}", "COMMIT"):
            manager.execute_custom_many(sql)
        assert notices() == 0
    assert _count(engine, table) == 1


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("use_pool", [True, False])
@pytest.mark.asyncio
async def test_async_insert(
    engine: str, use_pool: bool, table: str, notices: Callable[[], int], tmp_path: Path
) -> None:
    insert = f"INSERT INTO {table} VALUES (1)"
    saved = 0
    for index in range(4):
        manager = AsyncDatabaseManager(
            engine, _params(engine), use_pool=use_pool, queries_file=_queries(tmp_path, engine, table)
        )
        try:
            await manager.execute_custom_many(f"SELECT a FROM {table}")
            assert notices() == 0
            if index == 0:
                assert await manager.execute_custom_many(insert) == []
            elif index == 1:
                assert await manager.execute_custom_one(insert) is None
            elif index == 2:
                assert await manager.execute_query_many("alta") == []
            else:
                assert await manager.execute_query_one("alta") is None
            # asyncpg confirma cada sentencia
            saved += engine == "postgresql"
            assert notices() == (0 if engine == "postgresql" else 1)
        finally:
            await manager.close()
    assert _count(engine, table) == saved


NAMED = {
    "postgresql": "SELECT :b::text, ':a', 7 % 4, 'x%' LIKE 'x%', :a",
    "mysql": r"SELECT :b, ':a', 7 % 4, 'it\'s :a', DATE_FORMAT('2026-03-05', '%Y-%m'), :a",
    "mariadb": r"SELECT :b, ':a', 7 % 4, 'it\'s :a', DATE_FORMAT('2026-03-05', '%Y-%m'), :a",
}
NAMED_RESULT: dict[str, tuple[Any, ...]] = {
    "postgresql": ("dos", ":a", 3, True, 1),
    "mysql": ("dos", ":a", 3, "it's :a", "2026-03", 1),
    "mariadb": ("dos", ":a", 3, "it's :a", "2026-03", 1),
}


@pytest.mark.parametrize("engine", sorted(NAMED))
@pytest.mark.parametrize("use_pool", [True, False])
@pytest.mark.asyncio
async def test_named_parameters(engine: str, use_pool: bool, tmp_path: Path) -> None:
    queries = tmp_path / "queries.json"
    queries.write_text(json.dumps({engine: {"q": NAMED[engine]}}), encoding="utf-8")
    values: dict[str, Any] = {"a": 1, "b": "dos"}
    with SyncDatabaseManager(engine, _params(engine), use_pool=use_pool, queries_file=queries) as manager:
        assert manager.execute_custom_one(NAMED[engine], values) == NAMED_RESULT[engine]
        assert manager.execute_custom_one(NAMED[engine], {**values, "sobra": 3}) == NAMED_RESULT[engine]
        assert manager.execute_custom_many(NAMED[engine], values, read_only=True) == [NAMED_RESULT[engine]]
        assert manager.execute_query_one("q", **values) == NAMED_RESULT[engine]
    if engine == "postgresql":
        return  # asyncpg pide el tipo de cada parámetro: tiene sus pruebas
    other = AsyncDatabaseManager(engine, _params(engine), use_pool=use_pool, queries_file=queries)
    try:
        assert await other.execute_custom_one(NAMED[engine], values) == NAMED_RESULT[engine]
        assert await other.execute_query_one("q", **values) == NAMED_RESULT[engine]
    finally:
        await other.close()


def test_oracle_time_format_with_a_template_parameter(tmp_path: Path) -> None:
    params = _params("oracle")
    queries = tmp_path / "queries.json"
    sql = "SELECT TO_CHAR(DATE '2026-03-05', 'HH24:MI'), :id FROM {tabla}"
    queries.write_text(json.dumps({"oracle": {"q": sql}}), encoding="utf-8")
    with SyncDatabaseManager("oracle", params, use_pool=False, queries_file=queries) as manager:
        assert manager.execute_query_one("q", tabla="dual", id=7) == ("00:00", 7)


@pytest.mark.parametrize("engine", ["postgresql", "mariadb"])
@pytest.mark.asyncio
async def test_cancelled_close_leaves_no_connections(engine: str) -> None:
    """``close("graceful")`` cancelado mientras espera a una conexión prestada."""
    manager = AsyncDatabaseManager(engine, {**_params(engine), "close_timeout": 1})
    connection = await manager.get_connection()
    sql = "SELECT pg_backend_pid()" if engine == "postgresql" else "SELECT CONNECTION_ID()"
    if engine == "postgresql":
        session = await connection.fetchval(sql)
    else:
        async with connection.cursor() as cursor:
            await cursor.execute(sql)
            session = (await cursor.fetchone())[0]
    task = asyncio.create_task(manager.close("graceful"))
    await asyncio.sleep(0.1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 15)
    await asyncio.sleep(0.5)
    alive = (
        "SELECT count(*) FROM pg_stat_activity WHERE pid = %(id)s"
        if engine == "postgresql"
        else "SELECT COUNT(*) FROM information_schema.processlist WHERE id = %(id)s"
    )
    with SyncDatabaseManager(engine, _params(engine), use_pool=False) as other:
        assert other.execute_custom_one(alive, {"id": session}) == (0,)
