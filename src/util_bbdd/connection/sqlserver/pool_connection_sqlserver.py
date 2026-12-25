"""Pool de conexiones para SQL Server (pymssql/pyodbc/mssql_python)."""

import logging
import time

from queue import Empty, Full, LifoQueue
from threading import Lock
from typing import Any, Final

from ..._core.exceptions import PoolConnectionError, PoolTimeoutError
from ..close import FORCE_CLOSE_TIMEOUT_SECONDS, SyncPoolCloseMixin, run_close_operation_sync
from ..params import ConnectionParamsManager
from ..sqlserver.connection_sqlserver import SQLServerConnection

#: Segundos sin usar a partir de los que se comprueba una conexión antes de prestarla. Comprobarla siempre triplica el
#: tiempo de una consulta corta; así, como mucho falla una consulta si el servidor la cortó hace menos.
_IDLE_CHECK_SECONDS: Final[float] = 5.0
#: Hueco de una conexión rota: sigue contando en ``_total_connections`` y se rellena al prestarlo. Va en la cola, y no
#: descontado del total, para que despierte a quien espera una conexión.
_EMPTY_SLOT: Final[object] = object()


class PoolConnection(SyncPoolCloseMixin):
    """Pool de conexiones nativo para SQL Server (pymssql/pyodbc/mssql_python).

    Extrae configuración del pool desde conn_params:
    - driver (str, default: 'pymssql'): Driver a usar
    - pool_size (int, default: 5): Número mínimo de conexiones
    - max_overflow (int, default: 10): Conexiones adicionales permitidas
    - pool_timeout (int, default: 30): Timeout en segundos
    - pool_recycle (int, default: 3600): Segundos de vida máxima de una conexión (-1: sin límite)

    Al devolverla, una conexión queda sin transacción abierta (``rollback()``); si está rota, se sustituye al volver a
    prestarla (10.2.0, CON-1). No se deshacen las opciones ``SET`` ni las tablas temporales de la sesión.
    """

    def __init__(self, conn_params: dict[str, str | int]) -> None:
        """Inicializa pool nativo para SQL Server.

        Args:
            conn_params: Diccionario con parámetros de conexión más configuración:
                - host (str): Host de BD
                - user (str): Usuario de BD
                - password (str): Contraseña
                - database (str): Nombre de base de datos
                - port (int, optional): Puerto (default: 1433)
                - driver (str, optional): 'pymssql', 'pyodbc' o 'mssql_python' (default: pymssql)
                - driver_name (str, optional): Driver ODBC si usa pyodbc (default desde 5.7.0: el «ODBC Driver NN for
                  SQL Server» más reciente instalado; si no hay ninguno, ODBC Driver 17 for SQL Server)
                - pool_size (int, optional): Min conexiones en pool (default: 5)
                - max_overflow (int, optional): Conexiones adicionales (default: 10)
                - pool_timeout (int, optional): Timeout en segundos (default: 30)

        Raises:
            ValueError: Si el driver no es válido o faltan parámetros críticos.
            Exception: Si la creación del pool falla.
        """
        self.logger: logging.Logger = logging.getLogger(__name__)
        pool_config = ConnectionParamsManager.get_pool_config("sqlserver", conn_params)
        self.driver: str = pool_config.connection.driver
        self.conn_params: dict[str, str | int | bool] = pool_config.to_driver_kwargs()
        #: Parámetros de usuario para ``SQLServerConnection.connect``, que los traduce él mismo (8.0.0).
        self._connect_params: dict[str, Any] = dict(conn_params)

        self.pool_size: int = pool_config.pool_size
        self.max_overflow: int = pool_config.max_overflow
        self.pool_timeout: int = pool_config.pool_timeout
        self.pool_recycle: int = pool_config.pool_recycle

        self._available: LifoQueue[Any] = LifoQueue(maxsize=self.pool_size)
        self._lock: Lock = Lock()
        self._total_connections: int = 0
        self._leased_connections: dict[int, Any] = {}
        #: Por ``id`` de conexión abierta: cuándo se creó y desde cuándo está sin usar (``time.monotonic``).
        self._created_at: dict[int, float] = {}
        self._idle_since: dict[int, float] = {}
        self._closed: bool = False
        self._close_timeout_seconds: float | None = pool_config.close_timeout

        self.__create_pool()

    def _create_connection(self) -> Any:
        """Crea una conexión raw SQL Server usando el driver configurado."""
        return SQLServerConnection.connect(self._connect_params, self.driver)

    def _open_connection(self) -> Any:
        """Conexión nueva, con su hora de creación (para ``pool_recycle``)."""
        connection = self._create_connection()
        self._created_at[id(connection)] = self._idle_since[id(connection)] = time.monotonic()
        return connection

    def __create_pool(self) -> None:
        """Crea pool nativo de conexiones SQL Server.

        Raises:
            Exception: Si la creación del pool falla.
        """
        try:
            created: int = 0
            while created < self.pool_size:
                self._available.put_nowait(self._open_connection())
                created += 1

            self._total_connections = created
            self.logger.info(
                f"✅ Pool SQL Server ({self.driver}) creado: {self.pool_size} conexiones iniciales + {self.max_overflow} overflow"
            )
        except Exception as e:
            self.logger.error(f"❌ Error creando pool SQL Server: {e}")
            self.close(timeout_seconds=self._close_timeout_seconds, force=True)
            raise

    def get_connection(self) -> Any:
        """Obtiene conexión del pool.

        Returns:
            Conexión SQL Server lista para usar.

        Raises:
            RuntimeError: Si el pool fue cerrado.
            PoolTimeoutError: Si no hay conexión libre en ``pool_timeout`` segundos.
        """
        if self._closed:
            raise RuntimeError("Pool SQL Server cerrado")

        try:
            return self._lease(self._available.get_nowait())
        except Empty:
            pass

        max_connections: int = self.pool_size + self.max_overflow

        # Se reserva el hueco con el lock y se conecta fuera: abrir la conexión de red con el lock cogido bloqueaba
        # a todos los que pedían conexión mientras durara el login.
        with self._lock:
            if self._closed:
                raise RuntimeError("Pool SQL Server cerrado")
            reserved: bool = self._total_connections < max_connections
            if reserved:
                self._total_connections += 1

        if reserved:
            try:
                connection = self._open_connection()
            except Exception:
                with self._lock:
                    self._total_connections -= 1
                raise
            with self._lock:
                self._leased_connections[id(connection)] = connection
            return connection

        # Esperar devolución de conexión cuando ya alcanzó límite total
        try:
            available = self._available.get(timeout=self.pool_timeout)
        except Empty as e:
            raise PoolTimeoutError(
                timeout_seconds=float(self.pool_timeout),
                operation="get_connection",
                db_type="sqlserver",
            ) from e
        return self._lease(available)

    def _lease(self, available: Any) -> Any:
        """Presta lo que había en la cola; si es un hueco o una conexión que ya no sirve, abre otra en su lugar."""
        connection = available
        if connection is not _EMPTY_SLOT and self._needs_replacing(connection):
            self._discard(connection)
            connection = _EMPTY_SLOT
        if connection is _EMPTY_SLOT:
            try:
                connection = self._open_connection()
            except Exception:
                self._put_back(_EMPTY_SLOT)  # el hueco sigue ahí para el siguiente intento
                raise
        with self._lock:
            self._leased_connections[id(connection)] = connection
        return connection

    def _needs_replacing(self, connection: Any) -> bool:
        """``True`` si pasa de ``pool_recycle`` o si, tras un rato sin usar, el servidor ya no responde por ella."""
        now = time.monotonic()
        if self.pool_recycle > -1 and now - self._created_at.get(id(connection), now) > self.pool_recycle:
            return True
        if now - self._idle_since.get(id(connection), now) < _IDLE_CHECK_SECONDS:
            return False
        try:
            cursor = connection.cursor()
            cursor.execute("SELECT 1")
            cursor.fetchall()
            cursor.close()
            connection.rollback()  # los drivers abren transacción también con un SELECT
        except Exception as error:
            self.logger.info(
                "Conexión SQL Server cortada mientras estaba en el pool; se abre otra (%s)", type(error).__name__
            )
            return True
        return False

    def _discard(self, connection: Any) -> None:
        """Cierra una conexión que no vuelve a prestarse, sin propagar errores."""
        self._forget_times(connection)
        try:
            connection.close()
        except Exception:
            self.logger.debug("La conexión descartada no se pudo cerrar", exc_info=True)

    def _forget_times(self, connection: Any) -> None:
        self._created_at.pop(id(connection), None)
        self._idle_since.pop(id(connection), None)

    def _forget_connection(self, connection: Any) -> None:
        """Saca la conexión del registro de prestadas (también si el pool ya está cerrado)."""
        with self._lock:
            self._leased_connections.pop(id(connection), None)

    def _return_to_pool(self, connection: Any) -> None:
        """Deshace lo que quede sin confirmar y devuelve la conexión a la cola, o la cierra si es de desbordamiento.

        Sin el ``rollback()``, la transacción seguía abierta (con sus bloqueos) y la confirmaba el ``commit()`` de quien
        recibiera después la conexión. Si falla, la conexión está rota: deja su hueco en la cola.
        """
        returned: Any = connection
        try:
            connection.rollback()
            self._idle_since[id(connection)] = time.monotonic()
        except Exception:
            self.logger.warning("Conexión SQL Server rota al devolverla al pool; se sustituirá", exc_info=True)
            self._discard(connection)
            returned = _EMPTY_SLOT
        self._put_back(returned)

    def _put_back(self, item: Any) -> None:
        """Deja la conexión (o el hueco de una rota) en la cola; si está llena, sobra: se cierra y se descuenta."""
        try:
            self._available.put_nowait(item)
        except Full:
            with self._lock:
                if self._total_connections > 0:
                    self._total_connections -= 1
            if item is not _EMPTY_SLOT:
                self._discard(item)
        if self._closed:
            # close() vació la cola mientras esta conexión hacía su rollback(): nadie más la cerraría
            for connection in self._collect_available_connections():
                self._discard(connection)

    def _collect_available_connections(self) -> list[Any]:
        available_connections: list[Any] = []
        while True:
            try:
                available = self._available.get_nowait()
            except Empty:
                return available_connections
            if available is not _EMPTY_SLOT:
                available_connections.append(available)

    def _collect_and_reset_leased_connections(self) -> list[Any]:
        with self._lock:
            leased_connections = list(self._leased_connections.values())
            self._leased_connections.clear()
            self._created_at.clear()
            self._idle_since.clear()
            self._total_connections = 0
        return leased_connections

    def _close_with_timeout(self, connection: Any, timeout_seconds: float | None, action_name: str) -> None:
        def _close_connection() -> None:
            connection.close()

        run_close_operation_sync(
            action=_close_connection,
            timeout_seconds=timeout_seconds,
            action_name=action_name,
            db_type="sqlserver",
        )

    def _handle_close_timeout(self, connection: Any, force: bool, err: PoolTimeoutError) -> str | None:
        if force is False:
            return str(err)
        try:
            self._close_with_timeout(
                connection=connection,
                timeout_seconds=FORCE_CLOSE_TIMEOUT_SECONDS,
                action_name="reintento forzado conexión pool SQL Server",
            )
            return None
        except Exception as force_err:
            return str(force_err)

    def _close_single_connection(self, connection: Any, timeout_seconds: float | None, force: bool) -> str | None:
        try:
            self._close_with_timeout(
                connection=connection,
                timeout_seconds=timeout_seconds,
                action_name="cierre conexión pool SQL Server",
            )
            return None
        except PoolTimeoutError as err:
            return self._handle_close_timeout(connection=connection, force=force, err=err)
        except Exception as err:
            return str(err)

    def close(self, timeout_seconds: float | None = None, force: bool = False) -> None:
        """Cierra todas las conexiones (disponibles y prestadas) con timeout/forzado explícitos."""
        if self._closed:
            return

        self._closed = True
        effective_timeout: float | None = self._close_timeout_seconds if timeout_seconds is None else timeout_seconds
        errors: list[str] = []

        all_connections = self._collect_available_connections() + self._collect_and_reset_leased_connections()

        for connection in all_connections:
            error: str | None = self._close_single_connection(
                connection=connection,
                timeout_seconds=effective_timeout,
                force=force,
            )
            if error is not None:
                errors.append(error)

        if errors:
            raise PoolConnectionError(
                message="Errores cerrando pool SQL Server",
                db_type="sqlserver",
                details=" | ".join(errors),
            )

        self.logger.info("✅ Pool SQL Server cerrado")
