"""Gestor de lifecycle para operaciones sync."""

from __future__ import annotations

import logging

from collections.abc import Callable
from typing import Any

from .._core.exceptions import ValidationError, carried
from .._drivers import DatabaseTypeValidator
from ..connection.params import ConnectionParamsManager
from ..connection.protocols import ConnectionPoolProtocol
from ..core.capabilities import NATIVE_POOL_DB_TYPES
from ._manager_lifecycle import SyncConnectionLifecycleManager


class SyncLifecycleManager:
    """Gestor de ciclo de vida sync para conexiones y recursos."""

    def __init__(
        self,
        db_type: str,
        conn_params: dict[str, Any],
        logger: logging.Logger,
        validators: DatabaseTypeValidator,
    ) -> None:
        """
        Inicializa el gestor de lifecycle sync.

        Args:
            db_type: Tipo de base de datos.
            conn_params: Parámetros de conexión.
            logger: Logger para mensajes.
            validators: Validador de tipos de base de datos.
        """
        self.db_type: str = db_type
        self.conn_params: dict[str, Any] = conn_params
        self.logger: logging.Logger = logger
        self.validators: DatabaseTypeValidator = validators
        self.sql_server_driver: str = "pymssql"

    def validate_connection_params(self) -> None:
        """
        Valida y normaliza parámetros de conexión.

        Raises:
            ValidationError: Si la validación falla.
        """
        try:
            from .._drivers.driver_validator import DriverValidator

            self.validators.validate_db_type(self.db_type)

            if self.db_type == "sqlserver":
                self.sql_server_driver = DriverValidator.check_driver_availability(self.db_type, self.conn_params)
            else:
                DriverValidator.check_driver_availability(self.db_type, self.conn_params)

            self.conn_params = ConnectionParamsManager.prepare_and_validate(
                self.db_type,
                self.conn_params,
                self.validators,
            )
            self.logger.debug(f"✅ Parámetros validados para {self.db_type}")
        except ValidationError:
            raise
        except Exception as e:
            self.logger.error(f"❌ Error validando parámetros: {e}")
            raise ValidationError(str(e), db_type=self.db_type, **carried(e)) from e

    def close_resources(
        self,
        pool_connection: ConnectionPoolProtocol | None,
        cursor: Any,
        connection: Any,
        timeout_seconds: float | None = None,
        force: bool = False,
        dispose_engine: Callable[[], None] | None = None,
    ) -> None:
        """
        Cierra todos los recursos sync.

        Args:
            pool_connection: Pool a cerrar (opcional).
            cursor: Cursor a cerrar (opcional).
            connection: Conexión a cerrar (opcional).
            timeout_seconds: Timeout para cierre.
            force: Fuerza cierre inmediato.
            dispose_engine: Cierra el Engine de SQLAlchemy (opcional).
        """
        SyncConnectionLifecycleManager(self.db_type, self.logger).close_resources(
            pool_connection=pool_connection,
            cursor=cursor,
            connection=connection,
            timeout_seconds=timeout_seconds,
            force=force,
            dispose_engine=dispose_engine,
        )
        self.logger.info("✅ Recursos sync cerrados")

    def supports_pool(self) -> bool:
        """Indica si el motor soporta pool de conexiones."""
        return self.db_type in NATIVE_POOL_DB_TYPES


__all__: list[str] = ["SyncLifecycleManager"]
