"""Pool de conexiones para MariaDB (mariadb.ConnectionPool)."""

import logging
import re

from typing import Any
from uuid import uuid4

try:
    import mariadb

    HAS_MARIADB = True
except ImportError:
    mariadb = None
    HAS_MARIADB = False

from ..._core.exceptions import PoolConnectionError, PoolTimeoutError
from .._tls import unsupported_tls_mode
from ..close import (
    DEFAULT_CLOSE_TIMEOUT_SECONDS,
    FORCE_CLOSE_TIMEOUT_SECONDS,
    SyncPoolCloseMixin,
    run_close_operation_sync,
)
from ..params import ConnectionParamsManager
from .connection_mariadb import _rejected_optional_param

# Parámetros que el pool puede rechazar según versión del driver; se eliminan uno a uno si procede.
_OPTIONAL_POOL_PARAMS: frozenset[str] = frozenset({"init_command"})
#: ``SET NAMES …`` admite otra asignación delante; ``SET ROLE`` o ``SET TRANSACTION``, no.
_SET_NAMES: re.Pattern[str] = re.compile(r"\s*SET\s+(?=NAMES\b)", re.IGNORECASE)
_MARIADB_MISSING_MSG: str = "Módulo 'mariadb' no está instalado. Instale con: pip install mariadb"


class PoolConnection(SyncPoolCloseMixin):
    """Pool de conexiones nativo para MariaDB.

    Extrae configuración del pool desde conn_params:
    - pool_size (int, default: 5): Número de conexiones en pool
    """

    def __init__(self, conn_params: dict[str, str | int]) -> None:
        """Inicializa pool nativo de MariaDB.

        Args:
            conn_params: Diccionario con parámetros de conexión más configuración:
                - user (str): Usuario de BD
                - password (str): Contraseña
                - host (str): Host de BD
                - database (str): Nombre de base de datos
                - port (int, optional): Puerto (default: 3306)
                - pool_size (int, optional): Conexiones en pool (default: 5)
                - pool_name (str, optional): Nombre del pool. Si no se indica, se genera automáticamente uno único por instancia.

        Raises:
            ValueError: Si faltan parámetros críticos.
            Exception: Si la creación del pool falla.

        Example:
            ```python
            conn_params = {
                "user": "root",
                "password": "password",
                "host": "localhost",
                "database": "mydb",
                "port": 3306,
                "pool_size": 10,
                "pool_name": "pool_app_local"
            }
            pool = PoolConnection(conn_params)
            ```
        """
        if not HAS_MARIADB:
            raise ImportError(_MARIADB_MISSING_MSG)

        self.logger: logging.Logger = logging.getLogger(__name__)
        self.pool: Any | None = None
        self._closed: bool = False
        self._pending_init_command: str | None = None
        self._session_sql: tuple[str, ...] = ()
        # Valor provisional hasta validar la config en __create_pool (lo usa __del__ si la creación falla).
        self._close_timeout_seconds: float | None = DEFAULT_CLOSE_TIMEOUT_SECONDS

        self.__create_pool(conn_params)

    def __create_pool(self, conn_params: dict[str, str | int]) -> None:
        """Crea pool nativo de MariaDB.

        Args:
            conn_params: Parámetros de conexión. Debe incluir user, password, host, database.
                         Extrae pool_size si está presente (default: 5).

        Raises:
            ValueError: Si faltan parámetros requeridos.
            Exception: Si la creación del pool falla.
        """
        if mariadb is None:
            raise ImportError(_MARIADB_MISSING_MSG)

        if str(conn_params.get("tls_mode") or "").strip().lower() == "verify-full":
            # Connector/Python no comprueba el nombre del host: verify-full solo con el driver async (aiomysql).
            raise unsupported_tls_mode("mariadb", "mariadb", "verify-full", ("disable", "require", "verify-ca"))
        try:
            pool_config = ConnectionParamsManager.get_pool_config("mariadb", conn_params)
            self._close_timeout_seconds = pool_config.close_timeout
            sanitized_conn_params: dict[str, str | int] = ConnectionParamsManager.sanitize_for_pool(
                "mariadb",
                conn_params,
            )

            pool_name: str = f"pool_{uuid4().hex[:12]}"
            sanitized_conn_params["pool_name"] = pool_name

            # Preparar pool_params
            # mariadb.ConnectionPool no admite charset (comprobado en 1.1.14, la última); lo usa el pool async (aiomysql)
            pool_params: dict[str, str | int] = {k: v for k, v in sanitized_conn_params.items() if k != "charset"}

            pool_params = self.__open_pool(pool_params)

            # El pool reinicia la sesión al reutilizar una conexión (pool_reset_connection) sin repetir init_command:
            # la sesión volvería al charset del servidor (p. ej. latin1). Se reaplica en cada get_connection().
            if self._pending_init_command is None:
                self._pending_init_command = str(pool_params.get("init_command") or "") or None
            self._session_sql = self._session_statements(bool(pool_params.get("autocommit", False)))

            self.logger.info(
                f"✅ Pool MariaDB creado: {sanitized_conn_params.get('pool_size', 5)} conexiones (pool {pool_name})"
            )
        except Exception as e:
            self.logger.error(f"❌ Error creando pool MariaDB: {e}")
            raise

    def __open_pool(self, pool_params: dict[str, str | int]) -> dict[str, str | int]:
        """Crea ``self.pool``; reintenta quitando los kwargs opcionales que rechace el driver.

        Returns:
            Los parámetros con los que se creó el pool (sin los rechazados).
        """
        if mariadb is None:
            raise ImportError(_MARIADB_MISSING_MSG)
        for _ in range(len(_OPTIONAL_POOL_PARAMS) + 1):
            try:
                self.pool = mariadb.ConnectionPool(**pool_params)
                return pool_params
            except TypeError as err:
                rejected = _rejected_optional_param(err, _OPTIONAL_POOL_PARAMS)
                if rejected is None:
                    raise
                pool_params = self.__drop_rejected(pool_params, rejected)
        raise RuntimeError("No se pudo crear el pool de MariaDB; parámetros opcionales agotados")

    def __drop_rejected(self, pool_params: dict[str, str | int], rejected: str) -> dict[str, str | int]:
        """``pool_params`` sin ``rejected``; un ``init_command`` rechazado se guarda para ``get_connection()``."""
        mariadb_version: str = str(getattr(mariadb, "__version__", "?"))
        if rejected == "init_command":
            # Si el driver rechaza init_command, se ejecuta a mano en get_connection()
            self._pending_init_command = str(pool_params.pop("init_command", "")) or None
            self.logger.warning(
                f"⚠️ mariadb.ConnectionPool() rechazó 'init_command'; "
                f"ejecutaremos manualmente en get_connection() (mariadb version={mariadb_version})"
            )
            return pool_params
        # Otros parámetros opcionales rechazados por la versión instalada del driver
        self.logger.warning(
            f"⚠️ mariadb.ConnectionPool() rechazó '{rejected}'; reintentando sin él (mariadb version={mariadb_version})"
        )
        return {k: v for k, v in pool_params.items() if k != rejected}

    def _session_statements(self, autocommit: bool) -> tuple[str, ...]:
        """Lo que se ejecuta en cada entrega: ``autocommit`` e ``init_command``, en una sentencia si se puede.

        Con SQL y no con ``conn.autocommit``: tras el reset, el driver compara con un estado que ya no es el del servidor
        y no envía nada (medido con la 1.1.14).
        """
        setting = f"SET autocommit = {int(autocommit)}"
        init = self._pending_init_command
        if init is None:
            return (setting,)
        names = _SET_NAMES.match(init)
        return (f"{setting}, {init[names.end() :]}",) if names else (setting, init)

    def get_connection(self) -> Any:
        """Obtiene conexión del pool.

        Ejecuta ``init_command`` y fija ``autocommit`` en cada entrega: el reset de sesión del pool nativo los deshace al
        reutilizar la conexión. Sin lo segundo, ``autocommit=False`` no se cumplía y ``rollback()`` no deshacía nada
        (CON-6, 10.1.0).

        Returns:
            Conexión MariaDB lista para usar.

        Raises:
            Exception: Si no hay conexiones disponibles o falla el ``autocommit`` o el ``init_command`` (la
                conexión vuelve al pool: entregarla dejaría la sesión sin configurar, p. ej. sin ``SET NAMES utf8mb4``).
        """
        if self._closed:
            raise RuntimeError("Pool MariaDB cerrado")
        if not self.pool:
            raise RuntimeError("Pool MariaDB no inicializado")
        conn = self.pool.get_connection()
        try:
            cursor = conn.cursor()
            try:
                for statement in self._session_sql:
                    cursor.execute(statement)
            finally:
                cursor.close()
        except Exception as exc:
            self.logger.error(f"❌ No se pudo preparar la sesión (autocommit o init_command); vuelve al pool: {exc}")
            conn.close()
            raise
        return conn

    def _return_to_pool(self, connection: Any) -> None:
        """Devuelve la conexión al pool nativo."""
        connection.close()

    def close(self, timeout_seconds: float | None = None, force: bool = False) -> None:
        """Cierra todas las conexiones del pool con timeout/forzado explícitos."""
        if self._closed:
            return
        self._closed = True
        if self.pool is None:
            return

        effective_timeout: float | None = self._close_timeout_seconds if timeout_seconds is None else timeout_seconds
        pool_ref: Any = self.pool
        try:
            run_close_operation_sync(
                action=lambda: pool_ref.close(),
                timeout_seconds=effective_timeout,
                action_name="cierre pool MariaDB",
                db_type="mariadb",
            )
            self.logger.info("✅ Pool MariaDB cerrado")
        except PoolTimeoutError as err:
            if force is False:
                raise
            terminate = getattr(pool_ref, "terminate", None)
            if not callable(terminate):
                raise PoolConnectionError(
                    message="Pool MariaDB no soporta cierre forzado",
                    db_type="mariadb",
                ) from err

            def _terminate_pool() -> None:
                _ = terminate()

            run_close_operation_sync(
                action=_terminate_pool,
                timeout_seconds=FORCE_CLOSE_TIMEOUT_SECONDS,
                action_name="terminación forzada pool MariaDB",
                db_type="mariadb",
            )
            self.logger.info("✅ Pool MariaDB cerrado (forzado)")
        finally:
            self.pool = None
