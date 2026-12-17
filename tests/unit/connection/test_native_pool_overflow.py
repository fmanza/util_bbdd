"""``max_overflow`` en los pools nativos (9.0.0, opción C).

Solo lo usan los pools que cierran las conexiones extra tras el pico: Oracle (``timeout``) y PostgreSQL (``max_idle``),
sync y async. SQL Server async (aioodbc) no las cierra al devolverlas: tamaño fijo ``pool_size``. Sin servidores: los
drivers se sustituyen por dobles que capturan los kwargs del pool.
"""

from __future__ import annotations

import asyncio
import logging
import sys

from typing import Any

import pytest

from util_bbdd.connection.oracle._pool import ORACLE_POOL_IDLE_TIMEOUT_SECONDS
from util_bbdd.connection.oracle.async_pool_connection_oracle import AsyncOraclePool
from util_bbdd.connection.params import ConnectionParamsManager
from util_bbdd.connection.postgresql import pool_connection_postgresql
from util_bbdd.connection.postgresql.async_pool_connection_postgresql import AsyncPostgreSQLPool
from util_bbdd.connection.sqlserver.async_pool_connection_sqlserver import AsyncSQLServerPool

NET = {"host": "localhost", "user": "u", "password": "p", "database": "db"}
ORACLE = {"host": "localhost", "port": 1521, "user": "u", "password": "p", "service_name": "XE"}


# --- PostgreSQL ------------------------------------------------------------------------------------------------------


def test_postgresql_pool_payload_carries_max_overflow() -> None:
    payload = ConnectionParamsManager.get_pool_config("postgresql", {**NET, "max_overflow": 3}).to_driver_kwargs()
    assert payload["max_overflow"] == 3


def test_postgresql_async_pool_grows_to_pool_size_plus_overflow() -> None:
    payload = ConnectionParamsManager.get_pool_config(
        "postgresql", {**NET, "pool_size": 5, "max_overflow": 3}
    ).to_driver_kwargs()
    _conn_kwargs, pool_kwargs = AsyncPostgreSQLPool._split_pool_kwargs(payload)
    assert (pool_kwargs["min_size"], pool_kwargs["max_size"]) == (5, 8)
    assert pool_kwargs["max_inactive_connection_lifetime"] == 300  # cierra las extra tras el pico


def test_postgresql_sync_pool_grows_to_pool_size_plus_overflow(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    class _FakePsycopgPool:
        def __init__(self, **kwargs: Any) -> None:
            captured.update(kwargs)

        def wait(self, timeout: float | None = None) -> None:
            return None

    monkeypatch.setattr(pool_connection_postgresql, "PsycopgConnectionPool", _FakePsycopgPool)
    pool = object.__new__(pool_connection_postgresql.PoolConnection)
    pool.logger = logging.getLogger(__name__)
    pool.pool_size = 5
    pool.max_overflow = 3
    pool.pool_timeout = 30
    pool.max_idle = 300
    pool.conn_params = {**NET, "port": 5432, "max_overflow": 3}

    pool._PoolConnection__create_pool()  # type: ignore[attr-defined]

    assert (captured["min_size"], captured["max_size"], captured["max_idle"]) == (5, 8, 300)
    assert "max_overflow" not in captured["conninfo"]  # no va como parámetro libpq


# --- Oracle ----------------------------------------------------------------------------------------------------------


class _FakeOracleModule:
    POOL_GETMODE_WAIT = 1

    def makedsn(self, host: str, port: int, service_name: str | None = None, sid: str | None = None) -> str:
        return f"{host}:{port}/{service_name or sid}"


def test_oracle_pool_payload_carries_max_overflow() -> None:
    payload = ConnectionParamsManager.get_pool_config("oracle", {**ORACLE, "max_overflow": 3}).to_driver_kwargs()
    assert payload["max_overflow"] == 3


def test_oracle_async_pool_grows_to_pool_size_plus_overflow_and_shrinks() -> None:
    payload = ConnectionParamsManager.get_pool_config(
        "oracle", {**ORACLE, "pool_size": 5, "max_overflow": 3}
    ).to_driver_kwargs()
    params = AsyncOraclePool._build_pool_params(_FakeOracleModule(), payload)
    assert (params["min"], params["max"], params["increment"]) == (1, 8, 1)
    assert params["timeout"] == ORACLE_POOL_IDLE_TIMEOUT_SECONDS


def test_oracle_sync_pool_grows_to_pool_size_plus_overflow_and_shrinks(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("oracledb")
    from util_bbdd.connection.oracle import pool_connection_oracle

    captured: dict[str, Any] = {}

    def _create_pool(**kwargs: Any) -> object:
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(pool_connection_oracle.oracledb, "create_pool", _create_pool)
    pool = pool_connection_oracle.PoolConnection({**ORACLE, "pool_size": 2, "max_overflow": 3})
    pool._closed = True  # sin pool real que cerrar en __del__

    assert (captured["min"], captured["max"]) == (1, 5)
    assert captured["timeout"] == ORACLE_POOL_IDLE_TIMEOUT_SECONDS


# --- SQL Server async ------------------------------------------------------------------------------------------------


def test_sqlserver_async_pool_has_fixed_size(monkeypatch: pytest.MonkeyPatch) -> None:
    """aioodbc guarda las conexiones devueltas: con ``max_overflow`` el pool quedaría en ``pool_size + max_overflow``."""
    captured: dict[str, Any] = {}

    class _FakeAioodbc:
        async def create_pool(self, **kwargs: Any) -> object:
            captured.update(kwargs)
            return object()

    monkeypatch.setitem(sys.modules, "aioodbc", _FakeAioodbc())
    params = {**NET, "port": 1433, "driver": "pyodbc", "pool_size": 2, "max_overflow": 4}

    asyncio.run(AsyncSQLServerPool.create(params))

    assert (captured["minsize"], captured["maxsize"]) == (2, 2)
