"""8.1.0 (B6): ``query_timeout`` y ``lock_timeout`` de MySQL y MariaDB, y el plazo en el servidor de ``execute_custom_*``.

Los tiempos van en el ``init_command`` que compone la librería (un solo ``SET``, enteros validados); MariaDB no los
combina con un ``init_command`` propio y su camino async no envía el ``SET NAMES utf8mb4`` por defecto. Los valores y
errores se comprobaron en el banco con MySQL 8.4 y MariaDB 11.4 (``tests/integration/test_mysql_mariadb_timeouts.py``).
"""

from __future__ import annotations

from typing import Any

import pytest

from util_bbdd.connection.config import MariaDBConnectionConfig, MySQLConnectionConfig, MySQLPoolConfig
from util_bbdd.connection.mariadb._readiness import MySQLReadinessValidator
from util_bbdd.connection.mariadb.async_connection_mariadb import AsyncMariaDBConnection, mariadb_aiomysql_init_command
from util_bbdd.connection.params import ConnectionParamsManager
from util_bbdd.exceptions import InvalidArgumentError
from util_bbdd.executors._read_only import is_server_timeout, server_timeout_restore, server_timeout_statements

pytestmark = pytest.mark.unit

_BASE: dict[str, Any] = {"host": "db", "user": "app", "password": "pwd", "database": "ventas"}
_LOCKS = "SESSION lock_wait_timeout = 7, SESSION innodb_lock_wait_timeout = 7"


@pytest.mark.parametrize(
    ("extra", "expected"),
    [
        ({}, "SET NAMES utf8mb4"),
        ({"query_timeout": 0, "lock_timeout": "0"}, "SET NAMES utf8mb4"),
        ({"query_timeout": 30}, "SET NAMES utf8mb4, SESSION max_statement_time = 30"),
        ({"lock_timeout": "7"}, f"SET NAMES utf8mb4, {_LOCKS}"),
        ({"query_timeout": 30, "lock_timeout": 7}, f"SET NAMES utf8mb4, SESSION max_statement_time = 30, {_LOCKS}"),
        # el init_command por defecto escrito a mano no es «propio»
        (
            {"query_timeout": 30, "init_command": "SET NAMES utf8mb4"},
            "SET NAMES utf8mb4, SESSION max_statement_time = 30",
        ),
    ],
)
def test_mariadb_init_command_carries_the_timeouts(extra: dict[str, Any], expected: str) -> None:
    kwargs = MariaDBConnectionConfig.from_params({**_BASE, **extra}).to_driver_kwargs()
    assert kwargs["init_command"] == expected
    assert "query_timeout" not in kwargs and "lock_timeout" not in kwargs


@pytest.mark.parametrize(
    ("extra", "expected"),
    [
        ({}, None),
        ({"query_timeout": 0}, None),
        ({"query_timeout": 30}, "SET SESSION max_execution_time = 30000"),
        ({"query_timeout": 30, "lock_timeout": 7}, f"SET SESSION max_execution_time = 30000, {_LOCKS}"),
    ],
)
def test_mysql_init_command_only_with_timeouts(extra: dict[str, Any], expected: str | None) -> None:
    kwargs = MySQLConnectionConfig.from_params({**_BASE, **extra}).to_driver_kwargs()
    assert kwargs.get("init_command") == expected
    assert "query_timeout" not in kwargs and "lock_timeout" not in kwargs


def test_mysql_pool_and_sanitized_kwargs_keep_the_timeouts() -> None:
    params = {**_BASE, "query_timeout": 5, "lock_timeout": 7}
    expected = f"SET SESSION max_execution_time = 5000, {_LOCKS}"
    assert MySQLPoolConfig.from_params(params).to_driver_kwargs()["init_command"] == expected
    assert ConnectionParamsManager.sanitize_for_connection("mysql", params)["init_command"] == expected


@pytest.mark.parametrize("db_type", ["mysql", "mariadb"])
@pytest.mark.parametrize(("name", "value"), [("query_timeout", -1), ("lock_timeout", "x"), ("lock_timeout", "1.5")])
def test_invalid_timeouts_are_rejected(db_type: str, name: str, value: object) -> None:
    with pytest.raises(InvalidArgumentError):
        ConnectionParamsManager.get_connection_config(db_type, {**_BASE, name: value})


@pytest.mark.parametrize("name", ["query_timeout", "lock_timeout"])
def test_mariadb_own_init_command_and_timeouts_conflict(name: str) -> None:
    with pytest.raises(InvalidArgumentError) as caught:
        MariaDBConnectionConfig.from_params({**_BASE, "init_command": "SET time_zone = '+00:00'", name: 5})
    assert caught.value.code == "CONNECTION_INIT_COMMAND_CONFLICT"
    # sin tiempos (o con 0) el propio sigue valiendo
    config = MariaDBConnectionConfig.from_params({**_BASE, "init_command": "SET time_zone = '+00:00'", name: 0})
    assert config.to_driver_kwargs()["init_command"] == "SET time_zone = '+00:00'"


@pytest.mark.parametrize(
    ("extra", "expected"),
    [
        ({}, None),
        ({"query_timeout": 30}, "SET SESSION max_statement_time = 30"),
        ({"lock_timeout": 7}, f"SET {_LOCKS}"),
        ({"init_command": "SET time_zone = '+00:00'"}, "SET time_zone = '+00:00'"),
    ],
)
def test_mariadb_async_init_command_has_no_default_set_names(extra: dict[str, Any], expected: str | None) -> None:
    sanitized = ConnectionParamsManager.sanitize_for_connection("mariadb", {**_BASE, "charset": "latin1", **extra})
    assert mariadb_aiomysql_init_command(sanitized) == expected
    kwargs = AsyncMariaDBConnection._map_connect_kwargs(sanitized)
    assert kwargs.get("init_command") == expected
    assert kwargs["charset"] == "latin1"


def test_mysql_family_server_timeout_saves_and_restores_the_session_value() -> None:
    assert server_timeout_statements("MySQL", 1.5) == (
        "SET @util_bbdd_saved_timeout = @@SESSION.max_execution_time, SESSION max_execution_time = 1500",
    )
    assert server_timeout_statements("mariadb", 0.0001) == (
        "SET @util_bbdd_saved_timeout = @@SESSION.max_statement_time, SESSION max_statement_time = 0.001",
    )
    assert server_timeout_restore("mariadb", 2) == (
        "SET SESSION max_statement_time = COALESCE(@util_bbdd_saved_timeout, @@SESSION.max_statement_time), "
        "@util_bbdd_saved_timeout = NULL",
    )
    for db_type in ("mysql", "mariadb", "postgresql", "sqlserver"):
        assert server_timeout_statements(db_type, None) == ()
        assert server_timeout_restore(db_type, float("inf")) == ()
    assert server_timeout_restore("postgresql", 2) == ()  # SET LOCAL acaba con la transacción


def test_is_server_timeout_recognises_mysql_and_mariadb_errors() -> None:
    class _PyMySQLError(Exception):  # PyMySQL y aiomysql: (errno, mensaje) en args
        pass

    class _MariaDBError(Exception):  # MariaDB Connector/Python: errno
        errno = 1969

    class _Wrapper(Exception):
        def __init__(self, orig: BaseException) -> None:
            super().__init__("wrapped")
            self.orig = orig

    assert is_server_timeout(_PyMySQLError(3024, "maximum statement execution time exceeded"))
    assert is_server_timeout(_Wrapper(_MariaDBError("max_statement_time exceeded")))
    assert not is_server_timeout(_PyMySQLError(1205, "Lock wait timeout exceeded"))
    assert not is_server_timeout(_PyMySQLError("3024"))  # un texto no es un código


def test_readiness_names_the_connection_lock_timeout() -> None:
    values = {"innodb_lock_wait_timeout": "7"}
    findings = MySQLReadinessValidator._write_findings(values, {**_BASE, "lock_timeout": 7})
    from_connection = next(f for f in findings if f.param == "innodb_lock_wait_timeout")
    assert (from_connection.level, from_connection.code) == ("INFO", "mysql_session_lock_timeout_info")
    assert "lock_timeout" in from_connection.recommendation
    from_server = next(f for f in MySQLReadinessValidator._write_findings(values, _BASE) if f.param in values)
    assert (from_server.level, from_server.code) == ("INFO", "mysql_session_timeout_info")
