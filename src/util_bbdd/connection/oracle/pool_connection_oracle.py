"""Pool de conexiones para Oracle (oracledb)."""

from __future__ import annotations

import logging
import sys

from typing import TYPE_CHECKING, Any

from util_bbdd._core.exceptions import InvalidArgumentError
from util_bbdd._core.sanitize import mask_connection_error

try:
    import oracledb

    HAS_ORACLEDB = True
except ImportError:
    HAS_ORACLEDB = False

from ..._core.exceptions import PoolConnectionError, PoolTimeoutError
from ..close import FORCE_CLOSE_TIMEOUT_SECONDS, SyncPoolCloseMixin, run_close_operation_sync
from ..params import ConnectionParamsManager
from ._dsn import apply_call_timeout, build_oracle_dsn, oracle_session_kwargs
from ._pool import ORACLE_POOL_IDLE_TIMEOUT_SECONDS, is_pool_wait_timeout
from ._thick_mode import init_oracle_thick_mode

if TYPE_CHECKING:
    import oracledb


def _close_if_open(pool: Any, force: bool) -> None:
    """Cierra ``pool``; si un cierre anterior que agotó su tiempo ya terminó de cerrarlo, no es un error."""
    try:
        pool.close(force=force)
    except Exception as err:
        if "DPY-1002" not in str(err):  # el pool no está abierto
            raise


class PoolConnection(SyncPoolCloseMixin):
    """Pool de conexiones nativo para Oracle (oracledb).

    Extrae configuración del pool desde conn_params:
    - pool_size (int, default: 5): Número de conexiones en pool
    """

    def __init__(self, conn_params: dict[str, str]) -> None:
        """Inicializa pool nativo de oracledb.

        Args:
            conn_params: Diccionario con parámetros de conexión más configuración:
                - user (str): Usuario de BD
                - password (str): Contraseña
                - dsn (str, optional): DSN connection string O
                - host (str, optional): Host de BD (default: localhost)
                - port (int, optional): Puerto (default: 1521)
                - database (str, optional): SID (default: orcl)
                - oracle_client_path (str, optional): Ruta al cliente Oracle
                - pool_size (int, optional): Conexiones en pool (default: 5)

        Raises:
            ImportError: Si el módulo 'oracledb' no está instalado.
            ValueError: Si faltan parámetros críticos.
            Exception: Si la creación del pool falla.

        Example:
            ```python
            conn_params = {
                "user": "scott",
                "password": "tiger",
                "host": "localhost",
                "port": 1521,
                "database": "orcl",
                "pool_size": 10
            }
            pool = PoolConnection(conn_params)
            ```
        """
        if not HAS_ORACLEDB:
            raise ImportError("Módulo 'oracledb' no está instalado. Instale con: pip install \"util_bbdd[oracle]\"")

        self.logger: logging.Logger = logging.getLogger(__name__)
        self.pool: oracledb.ConnectionPool | None = None
        self._closed: bool = False
        pool_config = ConnectionParamsManager.get_pool_config("oracle", conn_params)
        self._close_timeout_seconds: float | None = pool_config.close_timeout
        self.pool_size: int = pool_config.pool_size
        self.max_overflow: int = pool_config.max_overflow
        #: Segundos de espera de una conexión con el pool agotado (``wait_timeout`` de ``POOL_GETMODE_TIMEDWAIT``).
        self.pool_timeout: int = pool_config.pool_timeout
        self.max_lifetime: int = pool_config.max_lifetime_session
        self.conn_params: dict[str, Any] = pool_config.to_driver_kwargs()
        self.__create_pool()

    def __del__(self) -> None:
        """Limpia recursos al destruir el objeto.

        Durante shutdown del intérprete, se omite timeout para evitar
        errores de threading (puede haber carrera de destrucción).

        Si ``__init__`` falló antes de inicializar el objeto (p.ej. ``ImportError`` sin
        ``oracledb``), no hay nada que cerrar: sin esta salida, ``__del__`` lanzaba
        ``AttributeError`` y Python lo emitía como excepción ignorada en el destructor.
        """
        if "_close_timeout_seconds" not in self.__dict__:
            return
        try:
            # Detectar si estamos en shutdown
            is_shutdown = sys.is_finalizing()
            timeout = None if is_shutdown else self._close_timeout_seconds

            self.close(timeout_seconds=timeout, force=is_shutdown)
        except Exception as e:
            # No propagar excepciones desde destructor
            if not sys.is_finalizing():
                self.logger.debug(f"Excepción en __del__: {e}")

    def __create_pool(self) -> None:
        """Crea pool nativo de oracledb.

        Raises:
            Exception: Si la creación del pool falla.
        """
        try:
            # Inicializar cliente Oracle (thick) si se proporciona path: una sola vez por proceso y bajo el lock de
            # _thick_mode, igual que OracleConnection.connect y el engine de SQLAlchemy.
            oracle_path: str | None = self.conn_params.get("oracle_client_path")
            if self.conn_params.get("oracle_thick_mode") and not oracle_path:
                raise InvalidArgumentError(
                    "Para usar oracle_client_mode='thick' es obligatorio especificar oracle_client_path "
                    "(ruta del Oracle Instant Client 19+)",
                    code="CONNECTION_ORACLE_CLIENT_PATH_MISSING",
                    params={},
                )
            if self.conn_params.get("oracle_thick_mode") and oracle_path:
                init_oracle_thick_mode(oracle_path)

            # Construir DSN si no existe
            dsn_value: str = build_oracle_dsn(oracledb, self.conn_params)

            # Oracle requiere parámetros de sesiones válidos para el pool.
            # Pool escalable de 1..pool_size + max_overflow (9.0.0) para evitar ORA-24413; ``timeout`` cierra las
            # sesiones inactivas por encima de ``min``.
            min_sessions: int = 1
            max_sessions: int = self.pool_size + self.max_overflow
            increment_sessions: int = 1

            self.pool = oracledb.create_pool(
                user=self.conn_params.get("user"),
                password=self.conn_params.get("password"),
                dsn=dsn_value,
                min=min_sessions,
                max=max_sessions,
                increment=increment_sessions,
                # Hotfix B2: con POOL_GETMODE_WAIT, sin wait_timeout, la espera con el pool agotado no tenía límite.
                getmode=oracledb.POOL_GETMODE_TIMEDWAIT,
                wait_timeout=self.pool_timeout * 1000,  # milisegundos
                timeout=ORACLE_POOL_IDLE_TIMEOUT_SECONDS,
                max_lifetime_session=self.max_lifetime,
                **oracle_session_kwargs(self.conn_params),
            )

            self.logger.info(f"✅ Pool Oracle creado: hasta {max_sessions} conexiones")
        except Exception as e:
            safe, leaks = mask_connection_error(e, self.conn_params.get("dsn"))  # DPY-4018 copia el dsn
            self.logger.error(f"❌ Error creando pool Oracle: {safe}", exc_info=not leaks)
            if leaks:
                raise PoolConnectionError(
                    f"Error creando pool Oracle: {safe}", db_type="oracle", details=safe
                ) from None
            raise

    def get_connection(self) -> Any:
        """Obtiene conexión del pool.

        Returns:
            Conexión Oracle lista para usar.

        Raises:
            Exception: Si no hay conexiones disponibles.
        """
        if self._closed:
            raise RuntimeError("Pool Oracle cerrado")
        if not self.pool:
            raise RuntimeError("Pool Oracle no inicializado")
        try:
            connection = self.pool.acquire()
        except Exception as err:
            if is_pool_wait_timeout(err):
                raise PoolTimeoutError(
                    f"Timeout esperando conexión del pool Oracle ({self.pool_timeout}s)",
                    timeout_seconds=float(self.pool_timeout),
                    operation="get_connection",
                    db_type="oracle",
                ) from err
            raise
        return apply_call_timeout(connection, self.conn_params)

    def _return_to_pool(self, connection: Any) -> None:
        """Devuelve la conexión al pool nativo."""
        if self.pool:
            self.pool.release(connection)

    def close(self, timeout_seconds: float | None = None, force: bool = False) -> None:
        """Cierra todas las conexiones del pool con timeout/forzado explícitos.

        Durante shutdown, timeout es None para evitar crear threads (prohibido).

        Si falla sin ``force`` (el driver no cierra un pool con conexiones prestadas), el pool sigue abierto y se puede
        repetir: con ``force=True`` o después de devolverlas.
        """
        if self._closed:
            return
        self._closed = True
        if self.pool is None:
            return

        effective_timeout: float | None = self._close_timeout_seconds if timeout_seconds is None else timeout_seconds
        try:
            self._close_native(self.pool, effective_timeout, force)
        except Exception:
            if force:
                self.pool = None
            else:
                self._closed = False
            raise
        self.pool = None

    def _close_native(self, pool: oracledb.ConnectionPool, timeout_seconds: float | None, force: bool) -> None:
        """Cierra ``pool``; con ``force``, si se agota el tiempo lo repite forzado."""
        try:
            # Si estamos en shutdown, usar timeout=None para evitar threading
            if sys.is_finalizing():
                self.logger.debug("Cierre durante shutdown (sin timeout)")
                pool.close(force=force)
            else:
                self.logger.info(f"Cerrando pool Oracle (timeout={timeout_seconds}s)")
                run_close_operation_sync(
                    action=lambda: _close_if_open(pool, force),
                    timeout_seconds=timeout_seconds,
                    action_name="cierre pool Oracle",
                    db_type="oracle",
                )

            self.logger.info("✅ Pool Oracle cerrado")
        except PoolTimeoutError:
            if force is False:
                raise

            def _force_close() -> None:
                try:
                    _close_if_open(pool, True)  # el primer cierre puede haber terminado ya
                except TypeError:
                    pool.close()

            run_close_operation_sync(
                action=_force_close,
                timeout_seconds=FORCE_CLOSE_TIMEOUT_SECONDS,
                action_name="cierre forzado pool Oracle",
                db_type="oracle",
            )
            self.logger.info("✅ Pool Oracle cerrado (forzado)")
        except Exception as err:
            raise PoolConnectionError(
                message="Error cerrando pool Oracle",
                db_type="oracle",
                details=str(err),
            ) from err
