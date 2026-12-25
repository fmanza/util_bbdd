"""10.2.0 (CON-8): ``close(force=True)`` cierra el pool de Oracle aunque tenga una conexión prestada."""

from __future__ import annotations

import os

from typing import Any

import pytest

from sqlalchemy.engine import make_url

from util_bbdd.connection.oracle.pool_connection_oracle import PoolConnection
from util_bbdd.exceptions import PoolConnectionError

pytestmark = pytest.mark.integration


@pytest.fixture
def params() -> dict[str, Any]:
    url = os.environ.get("UTIL_BBDD_TEST_ORACLE_URL")
    if not url:
        pytest.skip("Defina UTIL_BBDD_TEST_ORACLE_URL")
    parsed = make_url(url)
    return {
        "host": parsed.host,
        "port": parsed.port,
        "user": parsed.username,
        "password": parsed.password,
        "service_name": parsed.query.get("service_name") or parsed.database or "FREEPDB1",
        "pool_size": 1,
    }


def test_force_closes_a_borrowed_connection(params: dict[str, Any]) -> None:
    pool = PoolConnection(params)
    borrowed = pool.get_connection()
    borrowed.ping()
    pool.close(force=True)
    with pytest.raises(Exception, match="DPY-1001"):
        borrowed.ping()


def test_without_force_a_borrowed_connection_is_an_error(params: dict[str, Any]) -> None:
    pool = PoolConnection(params)
    native = pool.pool
    assert native is not None
    borrowed = pool.get_connection()
    with pytest.raises(PoolConnectionError, match="DPY-1005"):
        pool.close()
    borrowed.ping()
    pool.close_connection(borrowed)
    pool.close()  # devuelta la conexión, se puede repetir
    with pytest.raises(Exception, match="DPY-1002"):
        native.acquire()
