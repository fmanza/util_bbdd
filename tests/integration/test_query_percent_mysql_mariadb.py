"""COR-02: el ``%`` literal de una consulta con nombre llega igual a MySQL y MariaDB reales, sync y async.

MariaDB recibía ``DATE_FORMAT(d, '%%Y-%%m')`` y devolvía ``%Y-%m``. Se salta cada motor sin ``UTIL_BBDD_TEST_MYSQL_URL`` o
``UTIL_BBDD_TEST_MARIADB_URL``. No crea nada.
"""

from __future__ import annotations

import json
import os

from pathlib import Path
from typing import Any

import pytest

from sqlalchemy.engine import make_url

from util_bbdd import AsyncDatabaseManager, SyncDatabaseManager

ENVS = {"mysql": "UTIL_BBDD_TEST_MYSQL_URL", "mariadb": "UTIL_BBDD_TEST_MARIADB_URL"}
DATE = "TIMESTAMP '2026-03-05 10:20:30'"

#: nombre → (SQL, parámetros, resultado)
QUERIES: dict[str, tuple[str, dict[str, Any], tuple[Any, ...]]] = {
    "format": (f"SELECT DATE_FORMAT({DATE}, '%Y-%m')", {}, ("2026-03",)),
    "seconds": (f"SELECT DATE_FORMAT({DATE}, '%H:%i:%s')", {}, ("10:20:30",)),
    "modulo": ("SELECT 7 % 4", {}, (3,)),
    "like": ("SELECT 'abc' LIKE 'a%'", {}, (1,)),
    "template": (f"SELECT DATE_FORMAT({DATE}, '%Y-%m') AS {{alias}}", {"alias": "mes"}, ("2026-03",)),
    "bind": (f"SELECT DATE_FORMAT({DATE}, '%Y-%m'), 'abc' LIKE 'a%', %(id)s", {"id": 7}, ("2026-03", 1, 7)),
    "bind_seconds": (f"SELECT DATE_FORMAT({DATE}, '%H:%i:%s'), 7 % 4, %(id)s", {"id": 7}, ("10:20:30", 3, 7)),
}
EXPECTED = {name: result for name, (_, _, result) in QUERIES.items()}


@pytest.fixture(params=sorted(ENVS))
def manager_args(request: pytest.FixtureRequest, tmp_path: Path) -> tuple[str, dict[str, Any], Path]:
    db_type: str = request.param
    if not os.environ.get(ENVS[db_type]):
        pytest.skip(f"{ENVS[db_type]} no definida")
    url = make_url(os.environ[ENVS[db_type]])
    queries = tmp_path / "queries.json"
    queries.write_text(json.dumps({db_type: {name: sql for name, (sql, _, _) in QUERIES.items()}}), encoding="utf-8")
    params = {"host": url.host, "port": url.port, "user": url.username, "password": url.password}
    return db_type, {**params, "database": url.database}, queries


@pytest.mark.integration
def test_sync_literal_percent(manager_args: tuple[str, dict[str, Any], Path]) -> None:
    db_type, params, queries = manager_args
    with SyncDatabaseManager(db_type, params, use_pool=False, queries_file=queries) as manager:
        rows = {name: manager.execute_query_one(name, **values) for name, (_, values, _) in QUERIES.items()}
    assert rows == EXPECTED


@pytest.mark.integration
@pytest.mark.asyncio
async def test_async_literal_percent(manager_args: tuple[str, dict[str, Any], Path]) -> None:
    db_type, params, queries = manager_args
    async with AsyncDatabaseManager(db_type, params, queries_file=queries) as manager:
        rows = {name: await manager.execute_query_one(name, **values) for name, (_, values, _) in QUERIES.items()}
    assert rows == EXPECTED
