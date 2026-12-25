"""8.1.0 (B6): ``query_timeout``, ``lock_timeout`` y el plazo en el servidor de ``execute_custom_result`` en MySQL y
MariaDB reales, sync y async, con y sin pool.

La consulta lenta es un producto cartesiano: ``SLEEP`` y ``BENCHMARK`` cortados por el plazo devuelven un valor sin
error (comprobado con MySQL 8.4 y MariaDB 11.4). Se salta cada motor sin servidor configurado::

    UTIL_BBDD_TEST_MYSQL_URL="mysql+pymysql://usuario:clave@servidor:3306/basedatos" \\
    UTIL_BBDD_TEST_MARIADB_URL="mariadb+pymysql://usuario:clave@servidor:3306/basedatos" \\
        python -m pytest tests/integration/test_mysql_mariadb_timeouts.py
"""

from __future__ import annotations

import asyncio
import importlib.util
import os
import time

from collections.abc import Iterator
from typing import Any

import pytest

from sqlalchemy.engine import make_url

from util_bbdd import AsyncDatabaseManager, SyncDatabaseManager
from util_bbdd.exceptions import DatabaseOperationError, QueryTimeoutError

pytestmark = pytest.mark.integration

#: motor → (variable de entorno, variable del plazo, plazo de 1 s tal como lo devuelve el servidor, error del plazo)
ENGINES: dict[str, tuple[str, str, float, int]] = {
    "mysql": ("UTIL_BBDD_TEST_MYSQL_URL", "max_execution_time", 1000.0, 3024),
    "mariadb": ("UTIL_BBDD_TEST_MARIADB_URL", "max_statement_time", 1.0, 1969),
}
SLOW = (
    "SELECT COUNT(*) FROM information_schema.COLLATIONS a, information_schema.COLLATIONS b, "
    "information_schema.COLLATIONS c, information_schema.COLLATIONS d"
)
LOCK_TABLE = "zz_util_bbdd_b6_lock"


def _engine(db_type: str) -> Any:
    env = ENGINES[db_type][0]
    if not os.environ.get(env):
        pytest.skip(f"{env} no definida")
    if db_type == "mariadb" and importlib.util.find_spec("mariadb") is None:
        pytest.skip("paquete mariadb no instalado")
    return pytest.param(db_type)


def _conn_params(db_type: str, **extra: Any) -> dict[str, Any]:
    url = make_url(os.environ[ENGINES[db_type][0]])
    return {
        "host": url.host or "localhost",
        "port": url.port or 3306,
        "user": url.username,
        "password": url.password,
        "database": url.database,
        **extra,
    }


def _raw_connection(db_type: str) -> Any:
    """Conexión del driver, fuera de la librería, para retener un bloqueo."""
    params = _conn_params(db_type)
    if db_type == "mariadb":
        import mariadb

        return mariadb.connect(**params)
    import pymysql

    return pymysql.connect(**params)


def _errno(err: BaseException) -> int | None:
    cause = err.__cause__
    errno = getattr(cause, "errno", None)
    return errno if isinstance(errno, int) else (cause.args[0] if cause is not None and cause.args else None)


@pytest.fixture(params=list(ENGINES))
def db_type(request: pytest.FixtureRequest) -> str:
    _engine(request.param)
    return str(request.param)


@pytest.fixture
def locked_row(db_type: str) -> Iterator[None]:
    """Una fila bloqueada por otra sesión (``UPDATE`` sin confirmar) mientras dura el test."""
    holder = _raw_connection(db_type)
    cursor = holder.cursor()
    cursor.execute(f"DROP TABLE IF EXISTS {LOCK_TABLE}")
    cursor.execute(f"CREATE TABLE {LOCK_TABLE} (id INT PRIMARY KEY, v INT) ENGINE=InnoDB")
    cursor.execute(f"INSERT INTO {LOCK_TABLE} VALUES (1, 0)")
    holder.commit()
    cursor.execute(f"UPDATE {LOCK_TABLE} SET v = 1 WHERE id = 1")
    try:
        yield
    finally:
        holder.rollback()
        cursor.execute(f"DROP TABLE IF EXISTS {LOCK_TABLE}")
        holder.commit()
        holder.close()


def _session_limits(db_type: str) -> str:
    return f"SELECT @@SESSION.{ENGINES[db_type][1]}, @@SESSION.lock_wait_timeout, @@SESSION.innodb_lock_wait_timeout"


@pytest.mark.parametrize("use_pool", [False, True])
def test_sync_connection_timeouts(db_type: str, use_pool: bool, locked_row: None) -> None:
    _, _, one_second, timeout_errno = ENGINES[db_type]
    params = _conn_params(db_type, query_timeout=1, lock_timeout=2)
    with SyncDatabaseManager(db_type, params, use_pool=use_pool) as mgr:
        for _ in range(3):  # con pool, la conexión reutilizada conserva los tiempos
            (row,) = mgr.execute_custom_result(_session_limits(db_type)).rows
            assert tuple(float(value) for value in row) == (one_second, 2.0, 2.0)

        start = time.monotonic()
        with pytest.raises(QueryTimeoutError) as slow:  # el plazo de la conexión también es un QueryTimeoutError
            mgr.execute_custom_result(SLOW)
        assert time.monotonic() - start < 5
        assert _errno(slow.value) == timeout_errno

    # MariaDB también corta escrituras con query_timeout: el de 1 s cortaría el UPDATE antes que el bloqueo
    with SyncDatabaseManager(db_type, {**params, "query_timeout": 10}, use_pool=use_pool) as mgr:
        start = time.monotonic()
        with pytest.raises(DatabaseOperationError) as locked:
            mgr.execute_custom_result(f"UPDATE {LOCK_TABLE} SET v = 2 WHERE id = 1")
        assert 1.5 < time.monotonic() - start < 6
        assert _errno(locked.value) == 1205


@pytest.mark.parametrize("use_pool", [False, True])
def test_sync_custom_result_timeout_is_cut_in_the_server(db_type: str, use_pool: bool) -> None:
    variable, one_second = ENGINES[db_type][1], ENGINES[db_type][2]
    params = _conn_params(db_type, query_timeout=100)
    with SyncDatabaseManager(db_type, params, use_pool=use_pool) as mgr:
        start = time.monotonic()
        with pytest.raises(QueryTimeoutError):
            mgr.execute_custom_result(SLOW, timeout=1, read_only=True)
        assert time.monotonic() - start < 5

        running = mgr.execute_custom_result(
            "SELECT COUNT(*) FROM information_schema.PROCESSLIST "
            "WHERE INFO LIKE '%COLLATIONS d%' AND ID <> CONNECTION_ID()"
        ).rows
        assert running == [(0,)]  # la consulta ya no sigue en el servidor
        # la sesión vuelve al plazo de la conexión (query_timeout = 100 s)
        (row,) = mgr.execute_custom_result(f"SELECT @@SESSION.{variable}").rows
        assert float(row[0]) == one_second * 100


def test_async_timeouts(db_type: str) -> None:
    variable, one_second = ENGINES[db_type][1], ENGINES[db_type][2]

    async def run() -> None:
        params = _conn_params(db_type, query_timeout=100, lock_timeout=2)
        async with AsyncDatabaseManager(db_type, params, use_pool=True) as mgr:
            for _ in range(3):
                (row,) = (await mgr.execute_custom_result(_session_limits(db_type))).rows
                assert tuple(float(value) for value in row) == (one_second * 100, 2.0, 2.0)

            start = time.monotonic()
            with pytest.raises(QueryTimeoutError):
                await mgr.execute_custom_result(SLOW, timeout=1, read_only=True)
            assert time.monotonic() - start < 5
            (row,) = (await mgr.execute_custom_result(f"SELECT @@SESSION.{variable}")).rows
            assert float(row[0]) == one_second * 100

    asyncio.run(run())


@pytest.mark.parametrize("use_pool", [False, True])
def test_zero_timeouts_mean_no_limit(db_type: str, use_pool: bool) -> None:
    """Con 0, PyMySQL daba error y aiomysql nunca conectaba."""
    params = _conn_params(db_type, connect_timeout=0, read_timeout=0, write_timeout=0)
    with SyncDatabaseManager(db_type, params, use_pool=use_pool) as mgr:
        assert mgr.execute_custom_result("SELECT 1").rows == [(1,)]

    async def run() -> None:
        async with AsyncDatabaseManager(db_type, params, use_pool=use_pool) as mgr:
            assert (await mgr.execute_custom_result("SELECT 1")).rows == [(1,)]

    asyncio.run(run())
