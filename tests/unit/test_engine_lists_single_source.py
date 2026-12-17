"""Las listas de motores salen de una sola fuente (FM2 de tech-debt, 2026-12-17).

Los 7 motores: ``data/database_types.json`` (``get_supported_db_types``). Los 6 con pool nativo:
``core.capabilities.NATIVE_POOL_DB_TYPES``. Lo que no puede leerse de ahí (un ``Literal``) se contrasta aquí.
"""

from __future__ import annotations

from typing import get_args, get_type_hints
from unittest.mock import MagicMock, patch

import pytest

from util_bbdd._core.errors import MotorErrorCodeEntry
from util_bbdd._drivers.validator import get_supported_db_types
from util_bbdd.core.capabilities import ENGINE_CAPABILITIES, NATIVE_POOL_DB_TYPES
from util_bbdd.exceptions import InvalidArgumentError
from util_bbdd.factory.pool_factory import PoolFactory
from util_bbdd.query.queries import DatabaseQueries

_POOL_MODULES: dict[str, str] = {
    "mariadb": "util_bbdd.connection.mariadb.pool_connection_mariadb",
    "mysql": "util_bbdd.connection.mysql.pool_connection_mysql",
    "oracle": "util_bbdd.connection.oracle.pool_connection_oracle",
    "postgresql": "util_bbdd.connection.postgresql.pool_connection_postgresql",
    "sqlserver": "util_bbdd.connection.sqlserver.pool_connection_sqlserver",
    "sqlite": "util_bbdd.connection.sqlite.pool_connection_sqlite",
}


def test_error_code_registry_literal_matches_supported_engines() -> None:
    motor = get_type_hints(MotorErrorCodeEntry)["motor"]
    assert set(get_args(motor)) == set(get_supported_db_types())


def test_capability_matrix_covers_the_supported_engines() -> None:
    assert set(ENGINE_CAPABILITIES) == set(get_supported_db_types())


def test_native_pool_engines_are_supported_engines_without_hsqldb() -> None:
    assert NATIVE_POOL_DB_TYPES == set(get_supported_db_types()) - {"hsqldb"}
    assert PoolFactory.SUPPORTED_POOL_TYPES is NATIVE_POOL_DB_TYPES


@pytest.mark.parametrize("db_type", sorted(NATIVE_POOL_DB_TYPES))
def test_pool_factory_builds_every_native_pool_engine(db_type: str) -> None:
    fake_pool = MagicMock()
    with patch(f"{_POOL_MODULES[db_type]}.PoolConnection", return_value=fake_pool) as pool_cls:
        assert PoolFactory.create_pool(db_type, {"database": "x"}) is fake_pool
    pool_cls.assert_called_once_with({"database": "x"})


def test_pool_factory_rejects_engines_without_native_pool() -> None:
    with pytest.raises(InvalidArgumentError) as info:
        PoolFactory.create_pool("hsqldb", {})
    assert info.value.code == "POOL_DB_TYPE_UNSUPPORTED"
    assert ", ".join(sorted(NATIVE_POOL_DB_TYPES)) in str(info.value)


def test_database_queries_rejects_unknown_engine_listing_the_supported_ones() -> None:
    with pytest.raises(InvalidArgumentError) as info:
        DatabaseQueries("db2")
    assert info.value.code == "QUERY_DB_TYPE_UNSUPPORTED"
    assert info.value.params["supported"] == get_supported_db_types()
