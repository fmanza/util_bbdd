"""Tests de regresión para DriverValidator [FND-02].

Verifica que `check_driver_availability` lanza `InvalidDatabaseType` (no
`ValueError`/`DriverError` genérico) para un `db_type` desconocido, unificando
el criterio con `DatabaseTypeValidator.validate_db_type`.
"""

from collections.abc import Callable
from typing import Any
from unittest.mock import patch

import pytest

from util_bbdd._core.exceptions import DriverError, InvalidDatabaseType, ValidationError
from util_bbdd._drivers.driver_validator import DriverValidator


def test_check_driver_availability_unknown_db_type_raises_invalid_database_type() -> None:
    with pytest.raises(InvalidDatabaseType) as exc_info:
        DriverValidator.check_driver_availability("db_inexistente", {})

    assert exc_info.value.db_type == "db_inexistente"


def test_check_driver_availability_unknown_db_type_message_contains_db_type() -> None:
    with pytest.raises(InvalidDatabaseType, match="db_inexistente"):
        DriverValidator.check_driver_availability("db_inexistente", {})


# --- FM4 (tech-debt 2026-12-17): drivers presentes, ausentes y elección de driver en SQL Server ---------------------

_DRIVER_MODULES: dict[str, tuple[str, str]] = {
    "mariadb": ("mariadb", "mariadb"),
    "mysql": ("pymysql", "pymysql"),
    "oracle": ("oracledb", "oracledb"),
    "postgresql": ("psycopg", "psycopg"),
    "hsqldb": ("jaydebeapi", "jaydebeapi"),
    "sqlite": ("sqlite3", "sqlite3"),
}


def _find_spec_without(*missing: str) -> Callable[[str], object | None]:
    def _find_spec(name: str) -> object | None:
        return None if name in missing else object()

    return _find_spec


@pytest.mark.parametrize("db_type", sorted(_DRIVER_MODULES))
def test_returns_the_driver_when_its_module_is_installed(db_type: str) -> None:
    module, driver = _DRIVER_MODULES[db_type]
    with patch("importlib.util.find_spec", _find_spec_without()):
        assert DriverValidator.check_driver_availability(db_type, {}) == driver


@pytest.mark.parametrize("db_type", sorted(_DRIVER_MODULES))
def test_raises_driver_error_with_install_hint_when_module_is_missing(db_type: str) -> None:
    module, _driver = _DRIVER_MODULES[db_type]
    with patch("importlib.util.find_spec", _find_spec_without(module)), pytest.raises(DriverError) as info:
        DriverValidator.check_driver_availability(db_type, {})
    assert info.value.db_type == db_type
    assert info.value.driver_name == module
    assert info.value.install_command


@pytest.mark.parametrize(
    ("conn_params", "expected"),
    [
        ({}, "pymssql"),
        ({"driver": "PYODBC"}, "pyodbc"),
        ({"driver": None}, "pymssql"),
        ({"driver": "mssql_python"}, "mssql_python"),
    ],
)
def test_sqlserver_driver_defaults_to_pymssql_and_accepts_pyodbc(conn_params: dict[str, Any], expected: str) -> None:
    with patch("importlib.util.find_spec", _find_spec_without()):
        assert DriverValidator.check_driver_availability("sqlserver", conn_params) == expected


def test_sqlserver_rejects_an_unknown_driver() -> None:
    with pytest.raises(ValidationError, match="'pymssql', 'pyodbc' o 'mssql_python'"):
        DriverValidator.check_driver_availability("sqlserver", {"driver": "odbc"})


@pytest.mark.parametrize(
    ("driver", "module"), [("pymssql", "pymssql"), ("pyodbc", "pyodbc"), ("mssql_python", "mssql_python")]
)
def test_sqlserver_raises_when_the_chosen_driver_is_missing(driver: str, module: str) -> None:
    with patch("importlib.util.find_spec", _find_spec_without(module)), pytest.raises(DriverError) as info:
        DriverValidator.check_driver_availability("sqlserver", {"driver": driver})
    assert info.value.driver_name == module


def test_unexpected_errors_are_wrapped_in_driver_error() -> None:
    with patch("importlib.util.find_spec", side_effect=RuntimeError("roto")), pytest.raises(DriverError) as info:
        DriverValidator.check_driver_availability("oracle", {})
    assert isinstance(info.value.__cause__, RuntimeError)
    assert info.value.db_type == "oracle"
