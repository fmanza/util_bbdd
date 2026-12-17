"""Pools que crecen hasta ``pool_size + max_overflow`` (9.0.0) contra motores reales (FM5 de tech-debt, 2026-12-17).

Cada caso se salta si no está definida la URL de su motor::

    UTIL_BBDD_TEST_POSTGRESQL_URL="postgresql+psycopg://usuario:clave@servidor:5432/basedatos"
    UTIL_BBDD_TEST_MYSQL_URL="mysql+pymysql://usuario:clave@servidor:3306/basedatos"
    UTIL_BBDD_TEST_ORACLE_URL="oracle+oracledb://usuario:clave@servidor:1521/?service_name=FREEPDB1"

Con ``pool_size=1`` y ``max_overflow=1`` deben poder tenerse dos conexiones prestadas a la vez. La tercera:

``PoolTimeoutError`` tras ``pool_timeout``, sync y async. Hasta el hotfix B2 (2026-12-17), Oracle sync y los pools
async esperaban sin límite; los casos async llevan un ``asyncio.wait_for`` de seguridad para que una regresión no
cuelgue el CI.

No se prueba la reducción por inactividad (``max_idle`` de 300 s en PostgreSQL async y Oracle): tardaría demasiado.
"""

from __future__ import annotations

import asyncio
import os
import time

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from sqlalchemy.engine import make_url

from util_bbdd import AsyncDatabaseManager, SyncDatabaseManager
from util_bbdd.exceptions import PoolTimeoutError

pytestmark = pytest.mark.integration

_POOL: dict[str, Any] = {"pool_size": 1, "max_overflow": 1, "pool_timeout": 1}


def _url_or_skip(env: str) -> Any:
    raw = os.environ.get(env)
    if not raw:
        pytest.skip(f"{env} no definida")
    return make_url(raw)


def _server_params(env: str, default_port: int) -> dict[str, Any]:
    url = _url_or_skip(env)
    return {
        "host": url.host or "localhost",
        "port": url.port or default_port,
        "user": url.username,
        "password": url.password,
        "database": url.database,
        **_POOL,
    }


def _oracle_params() -> dict[str, Any]:
    url = _url_or_skip("UTIL_BBDD_TEST_ORACLE_URL")
    return {
        "host": url.host,
        "port": url.port or 1521,
        "user": url.username,
        "password": url.password,
        "service_name": url.query.get("service_name"),
        **_POOL,
    }


def _caused_by(error: BaseException, cls: type[BaseException]) -> bool:
    current: BaseException | None = error
    while current is not None:
        if isinstance(current, cls):
            return True
        current = current.__cause__ or current.__context__
    return False


@contextmanager
def _borrow(manager: SyncDatabaseManager, count: int) -> Iterator[list[Any]]:
    connections = [manager.get_connection() for _ in range(count)]
    try:
        yield connections
    finally:
        for connection in connections:
            manager.release_connection(connection)


def _params(db_type: str) -> dict[str, Any]:
    if db_type == "oracle":
        return _oracle_params()
    env, port = {"postgresql": ("UTIL_BBDD_TEST_POSTGRESQL_URL", 5432), "mysql": ("UTIL_BBDD_TEST_MYSQL_URL", 3306)}[
        db_type
    ]
    return _server_params(env, port)


@pytest.mark.parametrize("db_type", ["postgresql", "mysql", "oracle"])
def test_sync_pool_grows_to_overflow_and_then_times_out(db_type: str) -> None:
    with SyncDatabaseManager(db_type, _params(db_type)) as manager:
        with _borrow(manager, 2) as connections:
            assert len({id(c) for c in connections}) == 2
            with pytest.raises(Exception) as info:
                manager.get_connection()
            assert _caused_by(info.value, PoolTimeoutError), repr(info.value)

        # devueltas las dos, el pool vuelve a dar conexiones
        with _borrow(manager, 1) as again:
            assert again


@pytest.mark.asyncio
@pytest.mark.parametrize("db_type", ["postgresql", "oracle"])
async def test_async_pool_grows_to_overflow_and_then_times_out(db_type: str) -> None:
    async with AsyncDatabaseManager(db_type, _params(db_type)) as manager:
        first = await manager.get_connection()
        second = await manager.get_connection()
        try:
            assert first is not second
            start = time.monotonic()
            with pytest.raises(PoolTimeoutError):
                await asyncio.wait_for(manager.get_connection(), timeout=10)  # seguridad: pool_timeout es 1
            assert time.monotonic() - start < 5
        finally:
            await manager.release_connection(first)
            await manager.release_connection(second)

        third = await asyncio.wait_for(manager.get_connection(), timeout=10)
        await manager.release_connection(third)
