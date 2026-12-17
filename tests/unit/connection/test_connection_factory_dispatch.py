"""``ConnectionFactory``: a qué módulo envía cada motor, sync y async (FM4 de tech-debt, 2026-12-17)."""

from __future__ import annotations

import sys

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from util_bbdd.connection.factory import ConnectionFactory
from util_bbdd.exceptions import InvalidArgumentError, InvalidDatabaseType

_PARAMS: dict[str, Any] = {"host": "h", "database": "d"}

# motor -> (clase de conexión sync, argumentos con los que la llama la fábrica además de conn_params)
_SYNC: dict[str, tuple[str, tuple[Any, ...], dict[str, Any]]] = {
    "mariadb": ("util_bbdd.connection.mariadb.connection_mariadb.MariaDBConnection", (), {"found_rows": True}),
    "mysql": ("util_bbdd.connection.mysql.connection_mysql.MySQLConnection", (), {"found_rows": True}),
    "oracle": ("util_bbdd.connection.oracle.connection_oracle.OracleConnection", ("validador",), {}),
    "postgresql": ("util_bbdd.connection.postgresql.connection_postgresql.PostgreSQLConnection", (), {}),
    "hsqldb": ("util_bbdd.connection.hsqldb.connection_hsqldb.HSQLDBConnection", (), {}),
    "sqlserver": ("util_bbdd.connection.sqlserver.connection_sqlserver.SQLServerConnection", (), {"driver": "pyodbc"}),
    "sqlite": ("util_bbdd.connection.sqlite.connection_sqlite.SQLiteConnection", (), {}),
}

_ASYNC: dict[str, str] = {
    "postgresql": "util_bbdd.connection.postgresql.async_connection_postgresql",
    "sqlite": "util_bbdd.connection.sqlite.async_connection_sqlite",
    "mariadb": "util_bbdd.connection.mariadb.async_connection_mariadb",
    "mysql": "util_bbdd.connection.mysql.async_connection_mysql",
    "oracle": "util_bbdd.connection.oracle.async_connection_oracle",
    "sqlserver": "util_bbdd.connection.sqlserver.async_connection_sqlserver",
}
_ASYNC_CLASS: dict[str, str] = {
    "postgresql": "AsyncPostgreSQLConnection",
    "sqlite": "AsyncSQLiteConnection",
    "mariadb": "AsyncMariaDBConnection",
    "mysql": "AsyncMySQLConnection",
    "oracle": "AsyncOracleConnection",
    "sqlserver": "AsyncSQLServerConnection",
}


@pytest.fixture
def empty_async_registry(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    registry: dict[str, Any] = {}
    monkeypatch.setattr(ConnectionFactory, "_async_connection_builders", registry)
    return registry


@pytest.mark.parametrize("db_type", sorted(_SYNC))
def test_create_connection_dispatches_to_the_engine_module(db_type: str) -> None:
    target, args, kwargs = _SYNC[db_type]
    connection = MagicMock()
    with patch(f"{target}.connect", return_value=connection) as connect:
        result = ConnectionFactory.create_connection(
            f" {db_type.upper()} ", _PARAMS, db_validator="validador", sql_server_driver="pyodbc", found_rows=True
        )

    assert result is connection
    connect.assert_called_once_with(_PARAMS, *args, **kwargs)


def test_create_connection_rejects_an_unknown_engine() -> None:
    with pytest.raises(InvalidDatabaseType):
        ConnectionFactory.create_connection("db2", _PARAMS)


def test_create_connection_propagates_driver_errors() -> None:
    with (
        patch(f"{_SYNC['sqlite'][0]}.connect", side_effect=OSError("sin disco")),
        pytest.raises(OSError, match="sin disco"),
    ):
        ConnectionFactory.create_connection("sqlite", {"database": ":memory:"})


@pytest.mark.asyncio
@pytest.mark.parametrize("db_type", sorted(_ASYNC))
async def test_async_builders_are_registered_lazily(db_type: str, empty_async_registry: dict[str, Any]) -> None:
    connection = MagicMock()
    with patch(f"{_ASYNC[db_type]}.{_ASYNC_CLASS[db_type]}.connect", AsyncMock(return_value=connection)) as connect:
        result = await ConnectionFactory.create_async_connection(db_type, _PARAMS, extra=1)

    assert result is connection
    connect.assert_awaited_once_with(_PARAMS, extra=1)
    assert db_type in empty_async_registry


@pytest.mark.asyncio
async def test_registered_builder_may_return_a_plain_value(empty_async_registry: dict[str, Any]) -> None:
    ConnectionFactory.register_async_connection(" SQLite ", lambda params, **_kw: ("conexión", params))

    assert await ConnectionFactory.create_async_connection("sqlite", _PARAMS) == ("conexión", _PARAMS)
    assert "sqlite" in empty_async_registry


@pytest.mark.asyncio
async def test_async_not_supported_for_hsqldb(empty_async_registry: dict[str, Any]) -> None:
    with pytest.raises(NotImplementedError, match="hsqldb"):
        await ConnectionFactory.create_async_connection("hsqldb", _PARAMS)


@pytest.mark.asyncio
async def test_missing_async_driver_module_reports_builder_missing(
    empty_async_registry: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, _ASYNC["oracle"], None)  # el import lanza ImportError

    with pytest.raises(InvalidArgumentError) as info:
        await ConnectionFactory.create_async_connection("oracle", _PARAMS)

    assert info.value.code == "CONNECTION_ASYNC_BUILDER_MISSING"
    assert empty_async_registry == {}
