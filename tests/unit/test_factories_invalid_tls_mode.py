"""Un ``tls_mode`` que el motor no admite conserva su código al llamar directamente a las factorías."""

from __future__ import annotations

import asyncio

from collections.abc import Callable
from typing import Any

import pytest

from util_bbdd.exceptions import ConnectionError, InvalidArgumentError
from util_bbdd.factory import AsyncSQLAlchemyEngineFactory, ConnectionFactory, PoolFactory, SQLAlchemyEngineFactory

_CASES = [
    ("mariadb", "prefer"),
    ("mysql", "otro"),
    ("oracle", "prefer"),
    ("postgresql", "otro"),
    ("sqlserver", "verify-ca"),
]


def _params(db_type: str, mode: str) -> dict[str, Any]:
    where = {"service_name": "s"} if db_type == "oracle" else {"database": "d"}
    return {"host": "127.0.0.1", "port": 1, "user": "u", "password": "p", "tls_mode": mode, **where}


_OPENERS: dict[str, Callable[[str, dict[str, Any]], Any]] = {
    "engine": lambda db_type, params: SQLAlchemyEngineFactory.create_engine(db_type, params, "d"),
    "async_engine": lambda db_type, params: asyncio.run(AsyncSQLAlchemyEngineFactory.create_engine(db_type, params)),
    "connection": ConnectionFactory.create_connection,
    "async_connection": lambda db_type, params: asyncio.run(ConnectionFactory.create_async_connection(db_type, params)),
    "async_pool": lambda db_type, params: asyncio.run(PoolFactory.create_async_pool(db_type, params)),
}


@pytest.mark.parametrize("opener", _OPENERS)
@pytest.mark.parametrize(("db_type", "mode"), _CASES)
def test_code_and_params_survive(opener: str, db_type: str, mode: str) -> None:
    with pytest.raises((ConnectionError, InvalidArgumentError)) as caught:
        _OPENERS[opener](db_type, _params(db_type, mode))
    assert caught.value.code == "CONNECTION_PARAM_INVALID"
    assert caught.value.params["param"] == "tls_mode"
    assert caught.value.params["value"] == mode


@pytest.mark.parametrize("opener", ["engine", "async_engine"])
def test_engine_error_is_still_a_connection_error(opener: str) -> None:
    with pytest.raises(ConnectionError):
        _OPENERS[opener]("postgresql", _params("postgresql", "otro"))


def test_server_failure_keeps_the_generic_code() -> None:
    with pytest.raises(ConnectionError) as caught:
        ConnectionFactory.create_connection("mysql", {**_params("mysql", "disable"), "connect_timeout": 1})
    assert caught.value.code == "CONNECTION_ERROR"
