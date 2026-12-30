"""Conexión async para MariaDB basada en aiomysql."""

from __future__ import annotations

import logging

from typing import Any

from util_bbdd._core.exceptions import ConnectionError, carried_argument

from .._aiomysql import build_aiomysql_connect_kwargs, open_within_connect_timeout
from ..config import MariaDBConnectionConfig
from ..params import ConnectionParamsManager

_DEFAULT_INIT_COMMAND: str = MariaDBConnectionConfig.init_command


def mariadb_aiomysql_init_command(driver_kwargs: dict[str, Any]) -> str | None:
    """``init_command`` de la config de MariaDB para aiomysql, sin el ``SET NAMES utf8mb4`` por defecto.

    Ese ``SET NAMES`` es del conector sync y en async pisaría ``charset`` (v0.39.2): con él solo, ``None``; seguido de
    más asignaciones (``query_timeout`` y ``lock_timeout``, 8.1.0), un ``SET`` con ellas. Uno propio se envía tal cual.
    """
    command: str | None = driver_kwargs.get("init_command")
    if command is None or command == _DEFAULT_INIT_COMMAND:
        return None
    prefix: str = f"{_DEFAULT_INIT_COMMAND}, "
    return f"SET {command[len(prefix) :]}" if command.startswith(prefix) else command


def mariadb_aiomysql_kwargs(driver_kwargs: dict[str, Any], connect: Any) -> dict[str, Any]:
    """kwargs de ``aiomysql.connect`` (o ``create_pool``) para MariaDB, con ``mariadb_aiomysql_init_command``."""
    kwargs: dict[str, Any] = build_aiomysql_connect_kwargs(driver_kwargs, connect, exclude=frozenset({"init_command"}))
    if (command := mariadb_aiomysql_init_command(driver_kwargs)) is not None:
        kwargs["init_command"] = command
    return kwargs


class AsyncMariaDBConnection:
    """Maneja la conexión async a MariaDB."""

    logger: logging.Logger = logging.getLogger(__name__)

    @staticmethod
    def _map_connect_kwargs(conn_params: dict[str, Any]) -> dict[str, Any]:
        """kwargs de ``aiomysql.connect`` para MariaDB (``init_command``: ver ``mariadb_aiomysql_init_command``)."""
        import aiomysql

        return mariadb_aiomysql_kwargs(conn_params, aiomysql.connect)

    @staticmethod
    async def connect(conn_params: dict[str, Any], found_rows: bool = False) -> Any:
        """Establece conexión async a MariaDB.

        ``found_rows`` activa ``CLIENT.FOUND_ROWS`` como hace SQLAlchemy (``async_creator`` de los AsyncEngine).
        """
        try:
            import aiomysql

            sanitized_conn_params: dict[str, Any] = ConnectionParamsManager.sanitize_for_connection(
                "mariadb",
                conn_params,
            )
            connect_kwargs: dict[str, Any] = AsyncMariaDBConnection._map_connect_kwargs(sanitized_conn_params)
            if found_rows:
                from pymysql.constants import CLIENT

                connect_kwargs["client_flag"] = CLIENT.FOUND_ROWS

            AsyncMariaDBConnection.logger.debug(
                f"🔗 Conectando a MariaDB async con parámetros: {list(connect_kwargs.keys())}"
            )
            conn: Any = await open_within_connect_timeout(aiomysql.connect(**connect_kwargs), connect_kwargs)
            AsyncMariaDBConnection.logger.info("✅ Conexión MariaDB async establecida")
            return conn
        except ImportError as err:
            AsyncMariaDBConnection.logger.error("❌ Error: módulo aiomysql no disponible")
            raise ConnectionError(
                "Módulo aiomysql no disponible", db_type="mariadb", details=str(err), category="driver"
            ) from err
        except Exception as err:
            AsyncMariaDBConnection.logger.exception(f"❌ Error conectando a MariaDB async: {err}")
            raise ConnectionError(
                f"Error conectando a MariaDB async: {str(err)}",
                db_type="mariadb",
                details=str(err),
                **carried_argument(err),
            ) from err
