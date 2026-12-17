"""``SyncLifecycleManager``: validación de parámetros y soporte de pool (FM4 de tech-debt, 2026-12-17)."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from util_bbdd.core.capabilities import NATIVE_POOL_DB_TYPES
from util_bbdd.exceptions import DriverError, ValidationError
from util_bbdd.managers._manager_lifecycle_sync import SyncLifecycleManager

_SQLSERVER: dict[str, Any] = {"host": "h", "user": "u", "password": "p", "database": "d", "driver": "pyodbc"}


def _lifecycle(db_type: str, conn_params: dict[str, Any]) -> SyncLifecycleManager:
    return SyncLifecycleManager(db_type, dict(conn_params), MagicMock(), MagicMock())


def test_sqlserver_keeps_the_driver_chosen_by_the_driver_validator() -> None:
    lifecycle = _lifecycle("sqlserver", _SQLSERVER)
    with (
        patch("util_bbdd._drivers.driver_validator.DriverValidator.check_driver_availability", return_value="pyodbc"),
        patch(
            "util_bbdd.managers._manager_lifecycle_sync.ConnectionParamsManager.prepare_and_validate",
            side_effect=lambda _db, params, _v: {**params, "validated": True},
        ),
    ):
        lifecycle.validate_connection_params()

    assert lifecycle.sql_server_driver == "pyodbc"
    assert lifecycle.conn_params["validated"] is True


def test_validation_errors_pass_through_unchanged() -> None:
    lifecycle = _lifecycle("sqlite", {"database": ":memory:"})
    original = ValidationError("parámetro inválido", db_type="sqlite")
    lifecycle.validators.validate_db_type.side_effect = original

    with pytest.raises(ValidationError) as info:
        lifecycle.validate_connection_params()

    assert info.value is original


def test_other_errors_become_validation_errors_keeping_their_code() -> None:
    lifecycle = _lifecycle("oracle", {"host": "h"})
    driver_error = DriverError("Oracle driver no disponible", "oracledb", "pip install oracledb", "oracle")
    with (
        patch(
            "util_bbdd._drivers.driver_validator.DriverValidator.check_driver_availability",
            side_effect=driver_error,
        ),
        pytest.raises(ValidationError) as info,
    ):
        lifecycle.validate_connection_params()

    assert info.value.__cause__ is driver_error
    assert info.value.db_type == "oracle"
    assert info.value.code == driver_error.code
    lifecycle.logger.error.assert_called_once()


@pytest.mark.parametrize("db_type", ["mariadb", "mysql", "oracle", "postgresql", "sqlserver", "sqlite", "hsqldb"])
def test_supports_pool_follows_the_native_pool_engines(db_type: str) -> None:
    assert _lifecycle(db_type, {}).supports_pool() is (db_type in NATIVE_POOL_DB_TYPES)
    assert _lifecycle("hsqldb", {}).supports_pool() is False
