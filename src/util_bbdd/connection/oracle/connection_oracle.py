"""Conexión raw al driver Oracle."""

import logging

from typing import Any

from util_bbdd._core.exceptions import ConnectionError, InvalidArgumentError, ValidationError
from util_bbdd._core.sanitize import mask_connection_error

from ..params import ConnectionParamsManager
from ._dsn import apply_call_timeout, build_oracle_dsn, oracle_session_kwargs
from ._thick_mode import init_oracle_thick_mode


class OracleConnection:
    """Maneja la conexión raw a Oracle."""

    logger: logging.Logger = logging.getLogger(__name__)

    @staticmethod
    def connect(
        conn_params: dict[str, Any],
        db_validator: Any = None,
    ) -> Any:
        """
        Establece conexión raw a Oracle.

        Args:
            conn_params: Parámetros de conexión validados.
            db_validator: Validador de tipos de BD.

        Returns:
            Conexión a Oracle.

        Raises:
            ConnectionError: Si hay error en la conexión.
        """
        try:
            import oracledb

            sanitized_conn_params: dict[str, Any] = ConnectionParamsManager.sanitize_for_connection(
                "oracle",
                conn_params,
            )

            oracle_thick_mode: bool = sanitized_conn_params.get("oracle_thick_mode", False)
            oracle_client_path: str | None = sanitized_conn_params.get("oracle_client_path")

            if oracle_thick_mode:
                if not oracle_client_path:
                    raise InvalidArgumentError(
                        "Para usar oracle_client_mode='thick' es obligatorio especificar oracle_client_path "
                        "(ruta del Oracle Instant Client 19+, p.ej. C:\\oracle\\instantclient_19_32)",
                        code="CONNECTION_ORACLE_CLIENT_PATH_MISSING",
                        params={},
                    )
                init_oracle_thick_mode(oracle_client_path)

            # Construir parámetros efectivos para oracledb.connect
            connect_params: dict[str, Any] = {
                "user": sanitized_conn_params.get("user"),
                "password": sanitized_conn_params.get("password"),
                **oracle_session_kwargs(sanitized_conn_params),
            }

            dsn_value: str = build_oracle_dsn(oracledb, sanitized_conn_params)

            connect_params["dsn"] = dsn_value

            OracleConnection.logger.debug("🔗 Conectando a Oracle con DSN resuelto")
            conn: Any = apply_call_timeout(oracledb.connect(**connect_params), sanitized_conn_params)
            OracleConnection.logger.info("✅ Conexión Oracle establecida")
            return conn
        except ImportError as e:
            OracleConnection.logger.error("❌ Error: módulo oracledb no disponible")
            raise ConnectionError(
                "Módulo oracledb no disponible", db_type="oracle", details=str(e), category="driver"
            ) from e
        except ConnectionError:
            raise  # el Instant Client no carga: llega con su código y su familia (11.3.0)
        except ValidationError:
            raise  # un parámetro que no vale llega con su código, no como fallo de conexión
        except Exception as e:
            safe, leaks = mask_connection_error(e, conn_params.get("dsn"))  # DPY-4018 copia el dsn
            OracleConnection.logger.error(f"❌ Error conectando a Oracle: {safe}", exc_info=not leaks)
            raise ConnectionError(f"Error conectando a Oracle: {safe}", db_type="oracle", details=safe) from (
                None if leaks else e
            )
