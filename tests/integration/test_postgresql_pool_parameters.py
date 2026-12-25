"""10.2.0 (CON-9, CON-12, CON-13): el pool de PostgreSQL recibe los mismos parámetros que la conexión directa."""

from __future__ import annotations

import asyncio
import os
import time

from typing import Any

import psycopg
import pytest

from sqlalchemy.engine import make_url

from util_bbdd import AsyncDatabaseManager, SyncDatabaseManager
from util_bbdd.connection.postgresql.async_pool_connection_postgresql import AsyncPostgreSQLPool
from util_bbdd.exceptions import ConnectionError

pytestmark = pytest.mark.integration


@pytest.fixture
def params() -> dict[str, Any]:
    url = os.environ.get("UTIL_BBDD_TEST_POSTGRESQL_URL")
    if not url:
        pytest.skip("Defina UTIL_BBDD_TEST_POSTGRESQL_URL")
    parsed = make_url(url)
    return {
        "host": parsed.host,
        "port": parsed.port,
        "user": parsed.username,
        "password": parsed.password,
        "database": parsed.database,
        "pool_size": 1,
    }


@pytest.mark.parametrize("use_pool", [True, False])
def test_two_hosts_reach_the_one_that_answers(params: dict[str, Any], use_pool: bool) -> None:
    given = {**params, "host": f"{params['host']},127.0.0.2", "connect_timeout": 3}
    with SyncDatabaseManager("postgresql", given, use_pool=use_pool) as manager:
        assert manager.execute_custom_many("SELECT 1 AS n")[0][0] == 1


def test_password_with_spaces_and_symbols(params: dict[str, Any]) -> None:
    password = " a'b\\c /#%@: "
    role = "plan_sec_espacios"
    literal = password.replace("'", "''")
    with psycopg.connect(os.environ["UTIL_BBDD_TEST_POSTGRESQL_URL"].replace("+psycopg", ""), autocommit=True) as admin:
        admin.execute(f"DROP ROLE IF EXISTS {role}")
        admin.execute(f"CREATE ROLE {role} LOGIN PASSWORD '{literal}'")
        try:
            for use_pool in (True, False):
                given = {**params, "user": role, "password": f"{password}\n"}
                with SyncDatabaseManager("postgresql", given, use_pool=use_pool) as manager:
                    assert manager.execute_custom_many("SELECT current_user")[0][0] == role
        finally:
            admin.execute(f"DROP ROLE {role}")


@pytest.mark.asyncio
async def test_async_pool_gives_up_at_connect_timeout(params: dict[str, Any]) -> None:
    """Un servidor que acepta la conexión y no contesta."""

    async def silent(_reader: asyncio.StreamReader, _writer: asyncio.StreamWriter) -> None:
        await asyncio.sleep(30)

    server = await asyncio.start_server(silent, "127.0.0.1", 0)
    try:
        port = server.sockets[0].getsockname()[1]
        started = time.perf_counter()
        with pytest.raises(ConnectionError):
            await AsyncPostgreSQLPool.create({**params, "port": port, "connect_timeout": 1, "pool_timeout": 8})
        assert time.perf_counter() - started < 6
    finally:
        server.close()


@pytest.mark.asyncio
async def test_async_zero_connect_timeout_connects(params: dict[str, Any]) -> None:
    for use_pool in (True, False):
        async with AsyncDatabaseManager("postgresql", {**params, "connect_timeout": 0}, use_pool=use_pool) as manager:
            assert (await manager.execute_custom_many("SELECT 1 AS n"))[0][0] == 1
