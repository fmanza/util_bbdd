"""10.2.0: parámetros sin valor, contraseña, tiempos de espera y cierre de los pools (CON-7, 8, 10 a 14 y 16)."""

from __future__ import annotations

import asyncio
import socket
import sys

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from util_bbdd._core.exceptions import ConnectionError, InvalidArgumentError
from util_bbdd.connection.config import (
    HSQLDBConnectionConfig,
    MariaDBConnectionConfig,
    MariaDBPoolConfig,
    MySQLConnectionConfig,
    MySQLPoolConfig,
    OraclePoolConfig,
    PostgreSQLPoolConfig,
    SQLiteConnectionConfig,
    SQLServerPoolConfig,
)
from util_bbdd.connection.mariadb.async_pool_connection_mariadb import AsyncMariaDBPool
from util_bbdd.connection.oracle import pool_connection_oracle
from util_bbdd.connection.oracle.async_connection_oracle import AsyncOracleConnection
from util_bbdd.connection.oracle.async_pool_connection_oracle import AsyncOraclePool
from util_bbdd.connection.performance_advisor import EngineReadinessAdvisor
from util_bbdd.connection.postgresql._variables import _parse_pg_memory
from util_bbdd.connection.postgresql.async_connection_postgresql import AsyncPostgreSQLConnection
from util_bbdd.connection.postgresql.async_pool_connection_postgresql import AsyncPostgreSQLPool
from util_bbdd.connection.sqlite.async_pool_connection_sqlite import AsyncSQLitePool
from util_bbdd.connection.sqlserver.async_pool_connection_sqlserver import AsyncSQLServerPool

BASE: dict[str, Any] = {"host": "h", "user": "u", "password": "p", "database": "d"}
ORACLE: dict[str, Any] = {"user": "u", "password": "p", "service_name": "s"}
CONFIGS: list[tuple[Any, dict[str, Any], tuple[str, ...]]] = [
    (MariaDBPoolConfig, BASE, ("read_timeout", "write_timeout")),
    (MySQLPoolConfig, BASE, ("read_timeout", "write_timeout", "max_overflow")),
    (PostgreSQLPoolConfig, BASE, ("keepalives", "max_idle")),
    (OraclePoolConfig, ORACLE, ("host", "query_timeout")),
    (SQLServerPoolConfig, BASE, ("use_mars", "charset")),
]
COMMON: tuple[str, ...] = ("port", "pool_size", "pool_timeout", "pool_recycle", "connect_timeout", "autocommit")


@pytest.mark.parametrize("empty", [None, "", "  "])
@pytest.mark.parametrize(("config", "params", "extra"), CONFIGS)
def test_empty_parameters_take_the_default(
    config: Any, params: dict[str, Any], extra: tuple[str, ...], empty: str | None
) -> None:
    """CON-10: un formulario o una variable de entorno sin rellenar no es un valor incorrecto."""
    given = {**params, **dict.fromkeys((*COMMON, *extra), empty)}
    assert config.from_params(given) == config.from_params(params)


@pytest.mark.parametrize("empty", [None, ""])
def test_empty_parameters_of_sqlite_and_hsqldb(empty: str | None) -> None:
    sqlite = {"database": "x.db"}
    assert SQLiteConnectionConfig.from_params({**sqlite, "lock_timeout": empty}).lock_timeout == 5
    hsqldb = {"user": "u", "jdbc_url": "jdbc:hsqldb:mem:x", "jdbc_jar": "x.jar"}
    config = HSQLDBConnectionConfig.from_params({**hsqldb, "password": empty, "jdbc_driver": empty})
    assert (config.password, config.jdbc_driver) == ("", "org.hsqldb.jdbcDriver")


def test_a_zero_is_still_a_value() -> None:
    assert PostgreSQLPoolConfig.from_params({**BASE, "connect_timeout": 0}).connection.connect_timeout == 0
    assert PostgreSQLPoolConfig.from_params({**BASE, "keepalives": False}).connection.keepalives is False
    with pytest.raises(InvalidArgumentError):
        PostgreSQLPoolConfig.from_params({**BASE, "port": "abc"})


@pytest.mark.parametrize(("config", "params", "_extra"), CONFIGS)
def test_password_keeps_its_spaces(config: Any, params: dict[str, Any], _extra: tuple[str, ...]) -> None:
    """CON-12: solo se quitan los saltos de línea finales, propios de un fichero de secretos."""
    for given, expected in ((" ab ", " ab "), ("ab\n", "ab"), ("ab \r\n", "ab "), ("\tab", "\tab")):
        assert config.from_params({**params, "password": given}).connection.password == expected
    for missing in (None, "", "  ", "\n"):
        with pytest.raises(InvalidArgumentError, match="password"):
            config.from_params({**params, "password": missing})


@pytest.mark.asyncio
async def test_closing_the_sqlite_pool_wakes_up_everyone_waiting() -> None:
    """CON-7: quien esperaba la conexión se quedaba esperando para siempre."""
    pool = AsyncSQLitePool(SimpleNamespace(close=AsyncMock()), close_timeout_seconds=1)
    connection = await pool.acquire()
    waiting = [asyncio.create_task(pool.acquire()) for _ in range(3)]
    await asyncio.sleep(0)
    await pool.close()
    results = await asyncio.wait_for(asyncio.gather(*waiting, return_exceptions=True), 2)
    assert [str(result) for result in results] == ["Pool SQLite async cerrado"] * 3
    await pool.release(connection)
    with pytest.raises(RuntimeError, match="cerrado"):
        await pool.acquire()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "pool_class", [AsyncMariaDBPool, AsyncOraclePool, AsyncPostgreSQLPool, AsyncSQLitePool, AsyncSQLServerPool]
)
async def test_an_invalid_close_mode_does_not_leave_the_pool_half_closed(pool_class: Any) -> None:
    """CON-16: tras el error, ``close()`` no hacía nada y las conexiones seguían abiertas."""
    pool = pool_class(MagicMock(), 1)
    with pytest.raises(ValueError, match="Modo de cierre"):
        await pool.close("rapido")
    assert pool._closed is False


@pytest.mark.parametrize("force", [True, False])
def test_oracle_pool_close_passes_force(monkeypatch: pytest.MonkeyPatch, force: bool) -> None:
    """CON-8: sin ``force``, python-oracledb no cierra un pool con conexiones prestadas (DPY-1005)."""
    native = MagicMock()
    pool = object.__new__(pool_connection_oracle.PoolConnection)
    pool.logger = MagicMock()
    pool.pool = native
    pool._closed = False
    pool._close_timeout_seconds = 1
    pool.close(force=force)
    native.close.assert_called_once_with(force=force)


@pytest.mark.asyncio
@pytest.mark.parametrize("factory", [AsyncOraclePool.create, AsyncOracleConnection.connect])
async def test_oracle_async_rejects_thick_mode(factory: Any) -> None:
    """CON-11: se conectaba en modo thin sin decirlo."""
    with pytest.raises(ConnectionError, match="oracle_client_mode='thick'"):
        await factory({**ORACLE, "oracle_client_mode": " Thick ", "oracle_client_path": "x"})


@pytest.mark.asyncio
@pytest.mark.parametrize(("connect_timeout", "expected"), [(3, 3), (0, None), (None, 10)])
async def test_postgresql_async_pool_connects_with_connect_timeout(
    monkeypatch: pytest.MonkeyPatch, connect_timeout: int | None, expected: int | None
) -> None:
    """CON-13: se conectaba con ``pool_timeout``."""
    fake = SimpleNamespace(create_pool=AsyncMock(return_value=MagicMock()))
    monkeypatch.setitem(sys.modules, "asyncpg", fake)  # type: ignore[arg-type]
    pool = await AsyncPostgreSQLPool.create({**BASE, "connect_timeout": connect_timeout, "pool_timeout": 45})
    assert fake.create_pool.await_args is not None
    assert fake.create_pool.await_args.kwargs["timeout"] == expected
    assert pool._acquire_timeout_seconds == 45


def test_postgresql_async_connection_zero_means_no_limit() -> None:
    assert AsyncPostgreSQLConnection._map_connect_kwargs({"host": "h", "connect_timeout": 0})["timeout"] is None


@pytest.mark.asyncio
async def test_sqlserver_async_pool_connects_with_connect_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    """CON-13."""
    fake = SimpleNamespace(create_pool=AsyncMock(return_value=MagicMock()))
    monkeypatch.setitem(sys.modules, "aioodbc", fake)  # type: ignore[arg-type]
    pool = await AsyncSQLServerPool.create({**BASE, "connect_timeout": 3, "pool_timeout": 45})
    assert fake.create_pool.await_args is not None
    assert fake.create_pool.await_args.kwargs["timeout"] == 3
    assert pool._acquire_timeout_seconds == 45


@pytest.mark.parametrize(
    ("text", "expected"), [("1TB", 1024**4), ("512B", 512), ("8192kB", 1024 * 8192), ("4GB", 4 * 1024**3), ("7", 7)]
)
def test_postgresql_memory_units(text: str, expected: int) -> None:
    """CON-14: ``1TB`` se leía como 0 y daba un aviso de memoria baja."""
    assert _parse_pg_memory(text) == expected


@pytest.mark.parametrize(
    ("engine", "params", "param", "present"),
    [
        ("sqlserver", {"use_mars": False}, "use_mars", False),
        ("sqlserver", {"use_mars": False, "driver": "pyodbc"}, "use_mars", True),
        ("sqlite", {"database": "x.db"}, "lock_timeout", False),
        ("sqlite", {"database": "x.db", "lock_timeout": 1}, "lock_timeout", True),
    ],
)
def test_the_advisor_only_judges_what_it_knows(engine: str, params: dict[str, Any], param: str, present: bool) -> None:
    """CON-14."""
    assert (param in {finding.param for finding in EngineReadinessAdvisor().check(engine, params)}) is present


@pytest.mark.parametrize("db_type", ["mysql", "mariadb"])
def test_zero_timeouts_mean_no_limit_in_aiomysql(db_type: str) -> None:
    """``connect_timeout=0`` llegaba a aiomysql como un plazo de 0 s y nunca conectaba."""
    aiomysql = pytest.importorskip("aiomysql")
    from util_bbdd.connection._aiomysql import build_aiomysql_connect_kwargs

    params = {"host": "h", "user": "u", "password": "p", "database": "d"}
    config = {"mysql": MySQLConnectionConfig, "mariadb": MariaDBConnectionConfig}[db_type]
    zero = config.from_params({**params, "connect_timeout": 0}).to_driver_kwargs()
    assert "connect_timeout" not in build_aiomysql_connect_kwargs(zero, aiomysql.connect)
    default = config.from_params(params).to_driver_kwargs()
    assert build_aiomysql_connect_kwargs(default, aiomysql.connect)["connect_timeout"] == 10


def test_zero_timeouts_mean_no_limit_in_pymysql() -> None:
    """PyMySQL rechaza el 0; en lectura y escritura «sin límite» es ``None`` y al conectar, su máximo."""
    pymysql = pytest.importorskip("pymysql")
    from util_bbdd.connection.mysql.connection_mysql import build_pymysql_connect_kwargs

    params = {"host": "h", "user": "u", "password": "p", "database": "d"}
    zeros = {"connect_timeout": 0, "read_timeout": 0, "write_timeout": 0}
    kwargs = build_pymysql_connect_kwargs(MySQLConnectionConfig.from_params({**params, **zeros}).to_driver_kwargs())
    assert (kwargs["read_timeout"], kwargs["write_timeout"]) == (None, None)
    pymysql.connect(**kwargs, defer_connect=True)  # valida los tiempos sin conectar
    with socket.socket() as sock:
        sock.settimeout(kwargs["connect_timeout"])  # cabe en el del sistema
    kwargs = build_pymysql_connect_kwargs(MySQLConnectionConfig.from_params(params).to_driver_kwargs())
    assert (kwargs["connect_timeout"], kwargs["read_timeout"], kwargs["write_timeout"]) == (10, 30, 60)
