"""Inicialización del modo thick de Oracle (sincróno y reversible por proceso).

El modo *thick* de ``oracledb`` requiere la inicialización de un cliente Oracle Instant Client
(versión 19 o superior para conectar con Oracle 11g; versión 21+ para 12.1+; versión 23 para 19+).
La inicialización es global por proceso e irreversible.

Esta función es thread-safe y se ejecuta solo una vez por proceso.
"""

import logging
import threading

from collections.abc import Mapping
from typing import Any

from util_bbdd._core.exceptions import ConnectionError

__all__: list[str] = ["init_oracle_thick_mode", "ORACLE_THICK_MODE_INITIALIZED", "wants_thick_mode"]

logger: logging.Logger = logging.getLogger(__name__)

# Lock global para garantizar inicialización única del modo thick
_THICK_MODE_LOCK = threading.Lock()

# Bandera global: se pone a True la primera vez que se inicializa el modo thick
ORACLE_THICK_MODE_INITIALIZED: bool = False


def wants_thick_mode(conn_params: Mapping[str, Any]) -> bool:
    """``True`` si ``conn_params`` pide el modo thick (``oracle_client_mode="thick"``, 8.0.0)."""
    return str(conn_params.get("oracle_client_mode") or "thin").strip().lower() == "thick"


def reject_async_thick_mode(conn_params: Mapping[str, Any]) -> None:
    """Error si se pide el modo thick en una conexión async: python-oracledb usaría thin sin avisar (10.2.0, CON-11).

    Raises:
        ConnectionError: Con ``oracle_client_mode="thick"``.
    """
    if wants_thick_mode(conn_params):
        raise ConnectionError(
            "Oracle async no admite oracle_client_mode='thick': python-oracledb solo es asíncrono en modo thin, que "
            "conecta con Oracle 12.1 o posterior. Para Oracle 11g, use conexiones síncronas.",
            db_type="oracle",
        )


def init_oracle_thick_mode(client_path: str) -> None:
    """Inicializa el modo thick de Oracle (una sola vez por proceso, thread-safe).

    Args:
        client_path: Ruta del Oracle Instant Client (p.ej. ``C:\\oracle\\instantclient_19_32``).

    Raises:
        ConnectionError: Si falla la inicialización (``ORACLE_CLIENT_INIT_FAILED``, familia ``driver``; 11.3.0), p. ej.
            porque faltan el Instant Client o ``libaio`` (``DPI-1047``). Una segunda llamada solo deja un aviso.

    Examples:
        >>> from util_bbdd.connection.oracle._thick_mode import init_oracle_thick_mode
        >>> init_oracle_thick_mode("C:\\oracle\\instantclient_19_32")
    """
    global ORACLE_THICK_MODE_INITIALIZED

    with _THICK_MODE_LOCK:
        if ORACLE_THICK_MODE_INITIALIZED:
            logger.warning(
                "Oracle thick mode ya ha sido inicializado en este proceso. "
                "No se puede reinicializar ni mezclar thin/thick en el mismo proceso."
            )
            return

        try:
            import oracledb

            logger.debug(f"🔧 Inicializando Oracle thick mode desde {client_path}")
            oracledb.init_oracle_client(lib_dir=client_path)
            ORACLE_THICK_MODE_INITIALIZED = True
            logger.info("✅ Oracle thick mode inicializado correctamente")

        except ImportError as e:
            logger.error("❌ Error: módulo oracledb no disponible")
            raise ConnectionError(
                "Módulo oracledb no disponible", db_type="oracle", details=str(e), category="driver"
            ) from e
        except Exception as e:
            logger.error(f"❌ Error inicializando Oracle thick mode: {e}")
            raise ConnectionError(
                f"Error inicializando Oracle thick mode desde {client_path}: {str(e)}",
                db_type="oracle",
                details=str(e),
                code="ORACLE_CLIENT_INIT_FAILED",
                params={"client_path": client_path},
                category="driver",
            ) from e
