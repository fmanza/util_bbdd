"""MariaDB: el pool cumple ``autocommit`` en todos los usos de una conexión (CON-6, 10.1.0)."""

from __future__ import annotations

import os
import uuid

from collections.abc import Iterator
from contextlib import suppress
from typing import Any

import pytest

from sqlalchemy.engine import make_url

from util_bbdd import SyncDatabaseManager
from util_bbdd.connection.mariadb.pool_connection_mariadb import PoolConnection
from util_bbdd.exceptions import DatabaseOperationError

pytestmark = [pytest.mark.integration]


@pytest.fixture
def params() -> dict[str, Any]:
    raw = os.environ.get("UTIL_BBDD_TEST_MARIADB_URL")
    if not raw:
        pytest.skip("sin UTIL_BBDD_TEST_MARIADB_URL")
    url = make_url(raw)
    return {"host": url.host, "port": url.port, "user": url.username, "password": url.password,
            "database": url.database, "pool_size": 1}  # fmt: skip


@pytest.fixture
def table(params: dict[str, Any]) -> Iterator[str]:
    name = f"zz_ac_{uuid.uuid4().hex[:8]}"
    pool = PoolConnection(params)
    try:
        _run(pool, f"CREATE TABLE {name} (id INT)")
        yield name
        _run(pool, f"DROP TABLE {name}")
    finally:
        pool.close()


def _run(pool: PoolConnection, *statements: str, rollback: bool = False) -> Any:
    conn = pool.get_connection()
    try:
        cursor = conn.cursor()
        for statement in statements:
            cursor.execute(statement)
        row = cursor.fetchone() if cursor.description else None
        cursor.close()
        if rollback:
            conn.rollback()
        return row and row[0]
    finally:
        conn.close()


@pytest.mark.parametrize("autocommit", [False, True])
def test_every_checkout_keeps_the_setting(params: dict[str, Any], table: str, autocommit: bool) -> None:
    pool = PoolConnection({**params, "autocommit": autocommit})
    try:
        for _ in range(3):
            assert _run(pool, "SELECT @@autocommit") == int(autocommit)
            _run(pool, f"INSERT INTO {table} VALUES (1)", rollback=True)
        assert _run(pool, f"SELECT count(*) FROM {table}") == (3 if autocommit else 0)
        assert _run(pool, "SELECT @@character_set_client") == "utf8mb4"
    finally:
        pool.close()


@pytest.mark.parametrize("autocommit", [False, True])
def test_manager_writes_follow_the_setting(params: dict[str, Any], table: str, autocommit: bool) -> None:
    with SyncDatabaseManager(db_type="mariadb", conn_params={**params, "autocommit": autocommit}) as manager:
        with suppress(DatabaseOperationError):  # el driver no devuelve filas de un INSERT; la sentencia sí se ejecuta
            manager.execute_custom_many(f"INSERT INTO {table} VALUES (7)")
        rows = manager.execute_custom_many(f"SELECT id FROM {table}")
    assert len(rows) == int(autocommit)
