"""Parámetros ``:nombre`` y cierre cancelado, en motores reales (10.8.0).

Requiere ``UTIL_BBDD_TEST_<MOTOR>_URL`` de cada motor.
"""

from __future__ import annotations

import asyncio
import json
import os

from pathlib import Path
from typing import Any

import pytest

from sqlalchemy.engine import make_url

from util_bbdd import AsyncDatabaseManager, SyncDatabaseManager

pytestmark = [pytest.mark.integration]


def _params(engine: str) -> dict[str, Any]:
    env = f"UTIL_BBDD_TEST_{engine.upper()}_URL"
    raw = os.environ.get(env)
    if not raw:
        pytest.skip(f"sin {env}")
    url = make_url(raw)
    params = {"host": url.host, "port": url.port, "user": url.username, "password": url.password}
    if engine == "oracle":
        return {**params, "service_name": url.query.get("service_name") or url.database}
    return {**params, "database": url.database}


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
