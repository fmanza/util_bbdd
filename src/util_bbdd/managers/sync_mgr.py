"""
Módulo para manejo de operaciones de base de datos.
Soporta MariaDB, Oracle, PostgreSQL, SQLite, HSQLDB y SQL Server.
"""

import logging
import sys
import threading
import time

from collections.abc import Callable, Collection
from functools import partial
from pathlib import Path
from types import TracebackType
from typing import TYPE_CHECKING, Any, Literal, Self, cast

from sqlalchemy.engine.base import Engine

from util_bbdd._core.exceptions import carried

if TYPE_CHECKING:
    from sqlalchemy.engine.base import Engine

from .._core.exceptions import (
    ConnectionError,
    DatabaseConfigurationError,
    DatabaseOperationError,
    DriverError,
    ErrorCategory,
    PoolOpeningError,
    QueryError,
    ValidationError,
)
from .._core.i18n import validate_locale
from .._drivers import (
    DatabaseTypeValidator,
    get_database_validator,
    get_db_type_info,
    get_supported_db_types,
    validate_db_type,
)
from ..connection._advisory import Purpose
from ..connection.close import DEFAULT_CLOSE_TIMEOUT_SECONDS, parse_close_timeout
from ..connection.factory import ConnectionFactory
from ..connection.params import ConnectionParamsManager
from ..connection.performance_advisor import EngineReadinessAdvisor, EngineReadinessReport
from ..connection.protocols import ConnectionPoolProtocol
from ..executors._read_only import validate_max_rows
from ..executors.sync_query_executor import SyncQueryExecutor
from ..factory.pool_factory import PoolFactory
from ..factory.sqlalchemy_engine_factory import SQLAlchemyEngineFactory
from ..metadata import (
    Rows,
)
from ..metadata.catalog_registry import get_catalog_dialect
from ..metadata.databases import ServerDatabase
from ..metadata.model import ALL_KINDS, Kind, SchemaSnapshot
from ..metadata.readiness_facts import CatalogReadinessFacts
from ..metadata.source import CatalogSource
from ..query import DatabaseQueries
from ..results import CustomQueryResult, RowOrNone
from ._catalog_executor import ManagerCatalogExecutor
from ._catalog_facade import SyncCatalogFacade
from ._manager_lifecycle import SharedOpening, SyncConnectionLifecycleManager
from ._manager_lifecycle_sync import SyncLifecycleManager
from ._manager_session import SyncSessionManager
from ._manager_shared_mixin import DatabaseManagerSharedMixin


def _is_connection_failure(error: BaseException) -> bool:
    """Si ``error`` es del driver, de la red o de un plazo, y no un fallo de programación (``TypeError``, ``KeyError``…).

    Un error de driver se reconoce por la clase ``Error`` de DB-API o por ``PoolTimeout`` (psycopg) entre sus clases base.
    """
    return isinstance(error, OSError) or any(
        base.__name__ in ("Error", "PoolTimeout") and not base.__module__.startswith("util_bbdd")
        for base in type(error).__mro__
    )


class SyncDatabaseManager(SyncCatalogFacade, DatabaseManagerSharedMixin):
    """
    Clase para manejar conexiones y operaciones de base de datos.

    Soporta logging y manejo de excepciones propias.
    Bases de datos soportadas: MariaDB, MySQL, Oracle, PostgreSQL, SQLite, HSQLDB, SQL Server
    """

    _SYNC_QUERY_EXECUTOR_NOT_INITIALIZED = (
        "Ejecutor sync de consultas no inicializado. Verifique la conexión a la base de datos."
    )
    _query_catalog: DatabaseQueries
    sync_query_executor: SyncQueryExecutor | None
    #: Engine de ``get_sqlalchemy_engine()`` (se crea al pedirlo y se cierra en ``close()``).
    _sqlalchemy_engine: Engine | None = None

    def __init__(
        self,
        db_type: str,
        conn_params: dict[str, Any],
        queries_file: Path | None = None,
        use_pool: bool = True,
    ):
        """
        Inicializa el gestor de base de datos con soporte de pool de conexiones

        Args:
            db_type: Tipo de base de datos ('mariadb', 'mysql', 'oracle', 'postgresql', 'sqlite', 'hsqldb', 'sqlserver')
            conn_params: Parámetros de conexión (debe incluir 'database'; Oracle acepta 'oracle_client_path')
            queries_file: Ruta al archivo JSON con consultas (opcional)
            use_pool: Habilita pool de conexiones (default True)

        Raises:
            InvalidDatabaseType: Si ``db_type`` no está soportado (subclase de ``ValidationError``)
            ValidationError: Si la validación de parámetros falla
            DriverError: Si un driver requerido no está disponible
            ConnectionError: Si falla la conexión única (``use_pool=False`` o motor sin pool)
            PoolOpeningError: Si no se puede abrir el pool (servidor inalcanzable, credenciales…). Es un
                ``ConnectionError`` y, desde 11.0.0, ya no ``DatabaseConfigurationError``
            DatabaseConfigurationError: Si hay otro error inesperado al inicializar
        """
        # Turno para crear o retirar el Engine. Reentrante: un manejador de señales puede llamar a close() mientras se crea.
        self._engine_opening = SharedOpening(threading.RLock)
        # Protege solo la asignación de _sqlalchemy_engine frente a un close() que deja de esperar.
        self._engine_guard = threading.RLock()
        # Turno de la conexión única (``_shared_connection_turn``): dos hilos a la vez compartían su transacción (10.8.0).
        self._connection_turn = threading.RLock()

        # Inicializar logger
        self.logger: logging.Logger = logging.getLogger(__name__)
        self.logger.info(f"🔧 Inicializando SyncDatabaseManager para {db_type.upper()}")

        # Inicializar cachés centralizados (composición jerárquica)

        # Inicializar validador de tipos (lazy loading)
        self._db_validator: DatabaseTypeValidator | None = None

        # Normalizar tipo de BD
        normalized_db_type: str = db_type.lower().strip()
        self._default_close_timeout_seconds: float | None = parse_close_timeout(conn_params.get("close_timeout", 10))

        try:
            # Crear lifecycle manager
            self.lifecycle_manager = SyncLifecycleManager(
                db_type=normalized_db_type,
                conn_params=conn_params.copy(),
                logger=self.logger,
                validators=self.db_validator,
            )

            # Validar parámetros de conexión
            self.lifecycle_manager.validate_connection_params()

            self.db_type: str = normalized_db_type
            self.conn_params = self.lifecycle_manager.conn_params
            self.database: str = self.conn_params.get("database", "")
            self.sql_server_driver: str = self.lifecycle_manager.sql_server_driver

            self.logger.debug(f"✅ Tipo de BD validado: {self.db_type}")

            # Inicializar gestor de consultas
            queries_path: Path | None = queries_file if queries_file else None
            self._query_catalog = DatabaseQueries(self.db_type, queries_path)
            self.logger.debug("✅ Gestor de consultas inicializado")

            # Inicializar gestor de sesión
            self.session_manager = SyncSessionManager(pool_connection=None, logger=self.logger)

            # Pool de conexiones
            self.use_pool: bool = use_pool
            self.pool_connection: ConnectionPoolProtocol | None = None
            self._connection: Any = None
            self.cursor: Any = None
            self.sync_query_executor: SyncQueryExecutor | None = None

            # Determinar si usar pool
            if self.use_pool and self.lifecycle_manager.supports_pool():
                self._init_pool()
            else:
                if self.use_pool and not self.lifecycle_manager.supports_pool():
                    self.logger.warning(f"⚠️ Pool no soportado para {self.db_type}. Usando conexión única.")
                self.use_pool = False
                self._connect()

            self.logger.info(f"✅ Conexión establecida (BD: {self.db_type})")

        except ValidationError:
            self.logger.error("❌ Error de validación de parámetros")
            raise
        except DriverError:
            self.logger.error("❌ Error en disponibilidad de driver")
            raise
        except ConnectionError as e:
            self.logger.error("❌ Error al conectar a la base de datos")
            # En SQL Server, el pool ya envuelve el error del driver
            if self.use_pool and type(e) is ConnectionError and e.__cause__ and _is_connection_failure(e.__cause__):
                raise PoolOpeningError(
                    e.message, db_type=self.db_type, details=e.details, category=e.category, **carried(e)
                ) from e.__cause__
            raise
        except ValueError as e:
            self.logger.error(f"❌ Error de validación: {e}")
            raise ValidationError(str(e), db_type=self.db_type, **carried(e)) from e
        except Exception as e:
            self.logger.error(f"❌ Error inesperado inicializando SyncDatabaseManager: {e}")
            message = f"Error al inicializar SyncDatabaseManager: {str(e)}"
            if _is_connection_failure(e):
                # El código es el de DatabaseConfigurationError, la clase de antes de 11.0.0: hay quien lo compara
                raise PoolOpeningError(
                    message, db_type=self.db_type, code=DatabaseConfigurationError.default_code
                ) from e
            # db_type por nombre: el segundo argumento posicional es operation (el error quedaba en db_type)
            category: ErrorCategory | None = "driver" if isinstance(e, ImportError) else None  # pool sin su driver
            raise DatabaseConfigurationError(message, db_type=self.db_type, category=category) from e

    @property
    def db_validator(self) -> DatabaseTypeValidator:
        """Lazy loading del validador de tipos de BD."""
        if self._db_validator is None:
            self._db_validator = DatabaseTypeValidator()
            self.logger.debug("✅ DatabaseTypeValidator inicializado (lazy loading)")
        return self._db_validator

    def _filter_connection_params(self, db_type: str) -> dict:
        """Filtra parámetros de conexión válidos."""
        try:
            filtered: dict[str, Any] = ConnectionParamsManager.sanitize_for_connection(
                db_type,
                self.conn_params,
                driver=self.sql_server_driver if db_type == "sqlserver" else None,
            )
            self.logger.debug(f"✅ Parámetros filtrados para {db_type}: {len(filtered)} parámetros válidos")
            return filtered
        except Exception as e:
            self.logger.error(f"❌ Error filtrando parámetros de conexión: {e}")
            raise ValidationError(f"Error filtrando parámetros: {str(e)}", db_type=db_type, details=str(e)) from e

    def _init_pool(self) -> None:
        """Inicializa pool de conexiones (conexión única si el motor no tiene pool nativo, p. ej. HSQLDB)."""
        if self.db_type not in PoolFactory.SUPPORTED_POOL_TYPES:
            self.logger.info(f"ℹ️ {self.db_type} no tiene pool nativo: se usa conexión única")
            self.use_pool = False
            self._connect()
            return
        try:
            self.pool_connection = PoolFactory.create_pool(self.db_type, self.conn_params)

            # Verificar que el pool puede entregar conexiones
            test_conn = self.pool_connection.get_connection()
            self.pool_connection.close_connection(test_conn)
            self.logger.debug(f"✅ Conexión de prueba obtenida/devuelta al pool para {self.db_type}")
            self.logger.info(f"🔗 Pool habilitado para {self.db_type} (size: {self.conn_params.get('pool_size', 5)})")

            # Actualizar session manager con pool
            self.session_manager.pool_connection = self.pool_connection

            # Inicializar ejecutor stateless (cada operación obtiene/libera conexión; en SQLite, siempre la misma)
            self.sync_query_executor = self.session_manager.build_sync_executor(
                connection_provider=lambda: self.get_connection(),
                connection_releaser=lambda conn: self.release_connection(conn),
                registry=self._query_catalog.registry,
                resolver=self._query_catalog.resolver,
                connection_turn=self._shared_connection_turn,
            )

        except Exception as e:
            # Antes un ValueError pasaba a conexión única sin pool y ocultaba errores de configuración del pool.
            self.logger.error(f"❌ Error inicializando pool: {e}")
            raise

    def _connect(self) -> None:
        """Establece una conexión directa a la base de datos."""
        try:
            self.logger.info(f"🔗 Estableciendo conexión a {self.db_type}")

            # Valida la config; el módulo de conexión traduce él mismo conn_params a kwargs del driver (8.0.0: pasarle
            # kwargs ya traducidos perdía tls_mode, timeouts y options, cuyos nombres de driver no son parámetros).
            self._filter_connection_params(self.db_type)

            # Crear conexión usando la factory
            self._connection = ConnectionFactory.create_connection(
                self.db_type,
                self.conn_params,
                db_validator=self.db_validator,
                sql_server_driver=self.sql_server_driver,
            )
            self.logger.info("✅ Conexión establecida exitosamente")

            # Actualizar session manager
            self.session_manager._connection = self._connection

            # Inicializar ejecutor stateless
            self.sync_query_executor = self.session_manager.build_sync_executor(
                connection_provider=lambda: self._connection,
                connection_releaser=lambda _conn: None,
                registry=self._query_catalog.registry,
                resolver=self._query_catalog.resolver,
                connection_turn=self._shared_connection_turn,
            )
        except ConnectionError, ValidationError:
            raise  # un parámetro que no vale llega con su código, como con pool
        except Exception as e:
            self.logger.error(f"❌ Error en conexión: {e}")
            raise ConnectionError(
                f"Error al conectar a {self.db_type}: {str(e)}", db_type=self.db_type, details=str(e)
            ) from e

    @property
    def _shared_connection_turn(self) -> threading.RLock | None:
        """Turno de la conexión si todas las llamadas usan la misma: sin pool, y en SQLite, cuyo pool solo tiene una."""
        return self._connection_turn if not self.use_pool or self.db_type == "sqlite" else None

    @property
    def connection(self) -> Any:
        """Obtiene la conexión a la base de datos."""
        return self._connection

    @connection.setter
    def connection(self, conn: Any) -> None:
        """Establece la conexión a la base de datos (solo para conexiones directas)."""
        self._connection = conn

    def init(self) -> Self:
        """Devuelve el manager inicializado (simetría con ``AsyncDatabaseManager.init()``).

        El manager sync conecta en ``__init__``, así que no hace I/O: existe para que el mismo código de arranque sirva
        en sync y async. Es idempotente.

        Returns:
            El propio manager.
        """
        return self

    def get_connection(self) -> Any:
        """Obtiene conexión del pool o conexión única."""
        return self.session_manager.get_connection(
            connection=self._connection,
            db_type=self.db_type,
        )

    def release_connection(self, connection: Any | None = None) -> None:
        """Devuelve la conexión al pool o cierra la conexión única (mismo nombre que en ``AsyncDatabaseManager``).

        Args:
            connection: Conexión obtenida con ``get_connection()``. Con ``None`` no hay nada que liberar.
        """
        self.session_manager.close_connection(connection=connection)

    def close(self, timeout_seconds: float | None = None, force: bool = False) -> None:
        """Cierra la conexión a la base de datos y libera recursos del pool.

        Intenta cerrar todos los recursos (engine SQLAlchemy, pool, cursor y conexión) aunque alguno falle.

        Args:
            timeout_seconds: Segundos de espera al cerrar el pool; ``None`` usa ``conn_params["close_timeout"]``
                (10 por defecto).
            force: Cierra el pool sin esperar a que se devuelvan las conexiones prestadas.

        Raises:
            DatabaseOperationError: Si falla el cierre de algún recurso (se informan todos los fallos). Si el pool sigue
                abierto (Oracle con conexiones prestadas y sin ``force``), se puede volver a llamar.
        """
        effective_timeout: float | None = (
            self._default_close_timeout_seconds if timeout_seconds is None else timeout_seconds
        )
        if effective_timeout is not None and effective_timeout > threading.TIMEOUT_MAX:
            effective_timeout = threading.TIMEOUT_MAX  # p. ej. ``inf``: el sistema no admite un plazo mayor
        engine = self._detach_engine(effective_timeout)
        # En la finalización del intérprete (close() desde __del__) no se cierran las conexiones del driver: no es
        # fiable (MariaDB: InterfaceError «Invalid connection or not connected») y el proceso las libera al salir.
        dispose_engine = None if engine is None else partial(engine.dispose, close=not sys.is_finalizing())
        pool: ConnectionPoolProtocol | None = self.pool_connection
        self.pool_connection = None
        cursor = self.cursor
        self.cursor = None
        connection = self._connection
        self._connection = None

        try:
            # Usar lifecycle_manager si existe, sino usar la función directamente (para compatibilidad con tests)
            if hasattr(self, "lifecycle_manager"):
                self.lifecycle_manager.close_resources(
                    pool_connection=pool,
                    cursor=cursor,
                    connection=connection,
                    timeout_seconds=effective_timeout,
                    force=force,
                    dispose_engine=dispose_engine,
                )
            else:
                # Fallback para tests que creen el manager sin pasar __init__
                SyncConnectionLifecycleManager(self.db_type, self.logger).close_resources(
                    pool_connection=pool,
                    cursor=cursor,
                    connection=connection,
                    timeout_seconds=effective_timeout,
                    force=force,
                    dispose_engine=dispose_engine,
                )
        finally:
            if pool is not None and not getattr(pool, "_closed", True):
                self.pool_connection = pool  # el cierre falló y se puede repetir

    def _detach_engine(self, timeout_seconds: float | None) -> Engine | None:
        """Retira el Engine para cerrarlo.

        Si otro hilo lo está creando, espera como mucho ``timeout_seconds`` (10 s si no tiene límite); pasado ese plazo,
        lo cierra el hilo que lo crea.
        """
        opening = getattr(self, "_engine_opening", None)
        if opening is None:  # sin __init__ (tests)
            engine: Engine | None = getattr(self, "_sqlalchemy_engine", None)
            self._sqlalchemy_engine = None
            return engine
        limit = DEFAULT_CLOSE_TIMEOUT_SECONDS if timeout_seconds is None else max(timeout_seconds, 0)
        attempt = opening.join()
        in_turn = attempt.lock.acquire(timeout=limit)
        try:
            with self._engine_guard:
                if not in_turn:
                    opening.discard(
                        DatabaseOperationError(
                            "El manager se cerró mientras se creaba el Engine", operation="INIT", db_type=self.db_type
                        )
                    )
                engine = self._sqlalchemy_engine
                self._sqlalchemy_engine = None
                return engine
        finally:
            if in_turn:
                attempt.lock.release()

    def _get_sync_query_executor(self) -> SyncQueryExecutor:
        """Obtiene el ejecutor sync garantizando inicialización."""
        if self.sync_query_executor is None:
            raise DatabaseOperationError(self._SYNC_QUERY_EXECUTOR_NOT_INITIALIZED, db_type=self.db_type)
        return self.sync_query_executor

    def _get_query_executor(self) -> SyncQueryExecutor:
        """Alias de paridad con AsyncDatabaseManager."""
        return self._get_sync_query_executor()

    def _run_manager_operation(
        self,
        action: Callable[[], Any],
        *,
        error_message: str,
        operation: str,
        table_name: str | None = None,
    ) -> Any:
        """Ejecuta operación del manager con passthrough de errores de dominio."""
        try:
            return action()
        except DatabaseOperationError, QueryError:
            raise
        except Exception as err:
            self.logger.error(f"❌ {error_message}: {err}")
            raise DatabaseOperationError(error_message, operation, table_name, self.db_type) from err

    def _execute_registered_query(
        self,
        *,
        query_name: str,
        params: dict[str, Any],
        timeout: float | None,
        expect_one: bool,
    ) -> RowOrNone | Rows:
        executor: SyncQueryExecutor = self._get_sync_query_executor()
        mode: Literal["one"] | Literal["many"] = "one" if expect_one else "many"
        self.logger.debug(f"📄 Ejecutando consulta ({mode}): {query_name}")
        execute = executor.execute_query_one if expect_one else executor.execute_query_many
        result = self._run_manager_operation(
            action=lambda: execute(
                query_name=query_name,
                db_type=self.db_type,
                params=params,
                timeout=timeout,
            ),
            error_message=f"Error ejecutando consulta: {query_name}",
            operation="SELECT",
        )
        self.logger.info(f"✅ Consulta {query_name} ejecutada exitosamente")
        return cast(RowOrNone | Rows, result)

    def _execute_custom_sql(
        self,
        *,
        sql: str,
        params: dict[str, Any] | None,
        timeout: float | None,
        expect_one: bool,
        read_only: bool = False,
        max_rows: int | None = None,
    ) -> RowOrNone | Rows:
        executor: SyncQueryExecutor = self._get_sync_query_executor()
        mode: Literal["one"] | Literal["many"] = "one" if expect_one else "many"
        self.logger.debug(f"📝 Ejecutando consulta SQL personalizada ({mode})")
        # Solo si se piden: un ejecutor sustituido que no conozca read_only/max_rows sigue funcionando sin ellos.
        options: dict[str, Any] = {"read_only": True, "db_type": self.db_type} if read_only else {}
        if max_rows is not None:
            options["max_rows"] = max_rows
        execute = executor.execute_custom_one if expect_one else executor.execute_custom_many
        result = self._run_manager_operation(
            action=lambda: execute(sql=sql, params=params, timeout=timeout, **options),
            error_message="Error ejecutando consulta SQL",
            operation="EXECUTE",
        )
        self.logger.info("✅ Consulta SQL personalizada ejecutada exitosamente")
        return cast(RowOrNone | Rows, result)

    # ==================== MÉTODOS ADICIONALES ====================

    def execute_query_many(self, query_name: str, timeout: float | None = None, **kwargs: Any) -> Rows:
        """Ejecuta una consulta registrada y retorna múltiples filas.

        Confirma lo que escribe, salvo dentro de una transacción abierta por el usuario (11.0.0). Ver «Transacciones y
        confirmación» en ``docs/api/query_execution.md``.

        Args:
            query_name: Nombre de la consulta en el registro del motor (``get_available_queries()``).
            timeout: Timeout en segundos (opcional).
            **kwargs: Parámetros que se interpolan en la plantilla SQL de la consulta.

        Returns:
            Lista de filas resultantes.

        Raises:
            QueryNotFoundError: Si la consulta no existe para el motor.
            QueryValidationError: Si los parámetros no superan la validación del motor.
            QueryTimeoutError: Si se supera ``timeout``.
            DatabaseOperationError: Si falla la ejecución (el error original queda en ``__cause__``).

        Examples:
            La librería no trae consultas registradas: se leen de un JSON ``{motor: {nombre: SQL}}``
            (ver ``docs/examples/query_execution_example.py``).

            >>> rows = manager.execute_query_many("get_usuarios_activos", desde="2026-01-01")
        """
        result = self._execute_registered_query(
            query_name=query_name,
            params=kwargs,
            timeout=timeout,
            expect_one=False,
        )
        return cast(Rows, result)

    def execute_query_one(self, query_name: str, timeout: float | None = None, **kwargs: Any) -> RowOrNone:
        """Ejecuta una consulta registrada y retorna una única fila o None.

        Args:
            query_name: Nombre de la consulta en el registro del motor (``get_available_queries()``).
            timeout: Timeout en segundos (opcional).
            **kwargs: Parámetros que se interpolan en la plantilla SQL de la consulta.

        Returns:
            La primera fila, o ``None`` si la consulta no devuelve filas.

        Raises:
            QueryNotFoundError: Si la consulta no existe para el motor.
            QueryValidationError: Si los parámetros no superan la validación del motor.
            QueryTimeoutError: Si se supera ``timeout``.
            DatabaseOperationError: Si falla la ejecución (el error original queda en ``__cause__``).
        """
        result = self._execute_registered_query(
            query_name=query_name,
            params=kwargs,
            timeout=timeout,
            expect_one=True,
        )
        return cast(RowOrNone, result)

    def execute_custom_many(
        self,
        sql: str,
        params: dict[str, Any] | None = None,
        timeout: float | None = None,
        *,
        read_only: bool = False,
        max_rows: int | None = None,
    ) -> Rows:
        """
        Ejecuta una consulta SQL personalizada y retorna múltiples filas.

        Confirma lo que escribe, salvo dentro de una transacción abierta por el usuario (11.0.0). Ver «Transacciones y
        confirmación» en ``docs/api/query_execution.md``.

        Args:
            sql: Consulta SQL a ejecutar.
            params: Diccionario de parámetros SQL (opcional).
            timeout: Timeout en segundos (opcional).
            read_only: Si ``True`` (v4.6.0, G19 de util_bbdd_web), la consulta va en una transacción de solo lectura
                del motor que termina siempre en ``rollback``: una escritura falla en el motor (``SET TRANSACTION READ
                ONLY`` en PostgreSQL y Oracle, ``START TRANSACTION READ ONLY`` en MySQL/MariaDB, ``PRAGMA query_only``
                en SQLite, ``SET SESSION CHARACTERISTICS … READ ONLY`` en HSQLDB). SQL Server no tiene transacciones de
                solo lectura: la consulta va en una transacción explícita que se deshace al terminar, salvo que el propio
                SQL la confirme. Con SQL de terceros, ``validate_read_only`` antes y un usuario sin permisos de escritura.
                Oracle solo admite ``SELECT`` y ``WITH``; PostgreSQL, una sentencia (10.2.0).
            max_rows: Como mucho estas filas (``fetchmany``; v4.6.0, G20): el resto no llega a memoria. Para saber si
                había más, pide ``n + 1``. ``None`` (default): todas.

        Returns:
            Lista de filas resultantes.

        Raises:
            DatabaseOperationError: Si falla la ejecución (el error del driver queda en ``__cause__``); también una
                escritura con ``read_only=True``.
            QueryTimeoutError: Si se supera ``timeout``.
            ValueError: Si ``max_rows`` no es un entero ≥ 1.

        Examples:
            Ejecutar una query personalizada:

            >>> from util_bbdd import SyncDatabaseManager
            >>> manager = SyncDatabaseManager(
            ...     db_type="postgresql",
            ...     conn_params={
            ...         "host": "localhost",
            ...         "port": 5432,
            ...         "user": "postgres",
            ...         "password": "secret",
            ...         "database": "mydb"
            ...     }
            ... )
            >>> # Query simple sin parámetros
            >>> result = manager.execute_custom_many("SELECT * FROM users LIMIT 5")
            >>> print(f"Encontradas {len(result)} filas")
            >>> # Query con parámetros
            >>> result = manager.execute_custom_many(
            ...     "SELECT * FROM users WHERE age > :age",
            ...     params={"age": 18}
            ... )
            >>> manager.close()
        """
        validate_max_rows(max_rows)
        result = self._execute_custom_sql(
            sql=sql,
            params=params,
            timeout=timeout,
            expect_one=False,
            read_only=read_only,
            max_rows=max_rows,
        )
        return cast(Rows, result)

    def execute_custom_one(
        self,
        sql: str,
        params: dict[str, Any] | None = None,
        timeout: float | None = None,
        *,
        read_only: bool = False,
    ) -> RowOrNone:
        """
        Ejecuta una consulta SQL personalizada y retorna una única fila o None.

        Args:
            sql: Consulta SQL a ejecutar.
            params: Diccionario de parámetros SQL (opcional).
            timeout: Timeout en segundos (opcional).
            read_only: Como en :meth:`execute_custom_many` (v4.6.0, G19).

        Returns:
            Una tupla (fila) si encuentra resultado, None si no hay filas.

        Raises:
            DatabaseOperationError: Si falla la ejecución (el error del driver queda en ``__cause__``).
            QueryTimeoutError: Si se supera ``timeout``.

        Examples:
            Obtener un registro único:

            >>> from util_bbdd import SyncDatabaseManager
            >>> manager = SyncDatabaseManager(
            ...     db_type="postgresql",
            ...     conn_params={
            ...         "host": "localhost",
            ...         "port": 5432,
            ...         "user": "postgres",
            ...         "password": "secret",
            ...         "database": "mydb"
            ...     }
            ... )
            >>> # Buscar usuario por ID
            >>> user = manager.execute_custom_one(
            ...     "SELECT id, name, email FROM users WHERE id = :id",
            ...     params={"id": 123}
            ... )
            >>> if user:
            ...     print(f"Usuario encontrado: {user[1]} ({user[2]})")
            ... else:
            ...     print("Usuario no encontrado")
            >>> manager.close()
        """
        result = self._execute_custom_sql(
            sql=sql,
            params=params,
            timeout=timeout,
            expect_one=True,
            read_only=read_only,
        )
        return cast(RowOrNone, result)

    def execute_custom_result(
        self,
        sql: str,
        params: dict[str, Any] | None = None,
        timeout: float | None = None,
        *,
        read_only: bool = False,
        max_rows: int | None = None,
    ) -> CustomQueryResult:
        """Ejecuta una consulta SQL personalizada y devuelve sus columnas y filas (5.0.0, G42 de util_bbdd_web).

        Como :meth:`execute_custom_many`, que no cambia, pero con los nombres de columna: también sin filas y con
        nombres repetidos, en el orden del ``SELECT``.

        Args:
            sql: Consulta SQL a ejecutar.
            params: Diccionario de parámetros SQL (opcional).
            timeout: Plazo en segundos (opcional), comprobado en el cliente. Con ``read_only=True`` en PostgreSQL,
                MySQL y MariaDB también corta la consulta en el servidor (``statement_timeout``, D8-4;
                ``max_execution_time`` y ``max_statement_time``, 8.1.0); en el resto de motores la consulta sigue en
                el servidor hasta terminar.
            read_only: Como en :meth:`execute_custom_many` (transacción de solo lectura que termina en ``rollback``).
            max_rows: Como en :meth:`execute_custom_many` (``fetchmany``; para saber si había más, pide ``n + 1``).

        Returns:
            ``CustomQueryResult`` con ``columns`` (tupla de nombres; vacía si la sentencia no devuelve un conjunto de
            resultados) y ``rows``.

        Raises:
            DatabaseOperationError: Si falla la ejecución (el error del driver queda en ``__cause__``); también una
                escritura con ``read_only=True``.
            QueryTimeoutError: Si se supera ``timeout`` (en PostgreSQL con ``read_only``, también en el servidor; el
                error del driver queda en ``__cause__``).
            ValueError: Si ``max_rows`` no es un entero ≥ 1.

        Examples:
            >>> result = manager.execute_custom_result(
            ...     "SELECT id, nombre FROM clientes WHERE alta > :desde",
            ...     params={"desde": "2026-01-01"},
            ...     timeout=30,
            ...     read_only=True,
            ...     max_rows=101,
            ... )
            >>> result.columns
            ('id', 'nombre')
            >>> truncated = len(result.rows) > 100
        """
        validate_max_rows(max_rows)
        executor: SyncQueryExecutor = self._get_sync_query_executor()
        self.logger.debug("📝 Ejecutando consulta SQL personalizada (con columnas)")
        result = self._run_manager_operation(
            action=lambda: executor.execute_custom_result(
                sql=sql, params=params, timeout=timeout, read_only=read_only, max_rows=max_rows, db_type=self.db_type
            ),
            error_message="Error ejecutando consulta SQL",
            operation="EXECUTE",
        )
        self.logger.info("✅ Consulta SQL personalizada ejecutada exitosamente")
        return cast(CustomQueryResult, result)

    def resolve_query(self, query_name: str, **params: Any) -> Any:
        """Resuelve una query registrada y devuelve SQL final + metadatos, sin ejecutarla.

        Args:
            query_name: Nombre de la consulta en el registro del motor.
            **params: Parámetros que se interpolan en la plantilla SQL.

        Returns:
            ``ResolvedQuery`` con ``final_sql``, ``validated``, ``warnings`` y ``metadata``.

        Raises:
            QueryNotFoundError: Si la consulta no existe para el motor.
            QueryValidationError: Si los parámetros no superan la validación del motor.
            QueryParameterError: Si falla la interpolación de parámetros.
        """
        return self._query_catalog.resolver.resolve(query_name, params)

    def get_query_info(self) -> dict[str, Any]:
        """
        Obtiene información sobre las consultas disponibles

        Returns:
            Diccionario con información de las consultas
        """
        return self._query_catalog.get_query_info()

    def get_available_queries(self) -> list[str]:
        """
        Obtiene los nombres de las consultas disponibles

        Returns:
            Lista de nombres de consultas disponibles
        """
        return self._query_catalog.get_available_query_names()

    # ==================== MÉTODOS DE INFORMACIÓN DE TIPO BD ====================

    def get_database_type_info(self) -> dict[str, Any]:
        """
        Obtiene información completa del tipo de base de datos

        Returns:
            Diccionario con información del tipo de base de datos
        """
        return self.db_validator.get_db_type_info(self.db_type)

    def get_database_type_name(self) -> str:
        """
        Obtiene el nombre descriptivo del tipo de base de datos

        Returns:
            Nombre descriptivo del tipo de base de datos
        """
        return self.db_validator.get_db_type_name(self.db_type)

    def get_database_type_description(self) -> str:
        """
        Obtiene la descripción del tipo de base de datos

        Returns:
            Descripción del tipo de base de datos
        """
        return self.db_validator.get_db_type_description(self.db_type)

    def get_database_type_features(self) -> list[str]:
        """
        Obtiene las características soportadas del tipo de base de datos

        Returns:
            Lista de características soportadas
        """
        return self.db_validator.get_db_type_features(self.db_type)

    def get_database_type_driver_info(self) -> dict[str, Any]:
        """
        Obtiene información del driver del tipo de base de datos

        Returns:
            Diccionario con información del driver
        """
        return self.db_validator.get_db_type_driver_info(self.db_type)

    def get_database_type_examples(self) -> dict[str, Any]:
        """
        Obtiene ejemplos de configuración para el tipo de base de datos

        Returns:
            Diccionario con ejemplos de configuración
        """
        return self.db_validator.get_db_type_examples(self.db_type)

    def get_default_port(self) -> int:
        """
        Obtiene el puerto por defecto del tipo de base de datos

        Returns:
            Puerto por defecto
        """
        return self.db_validator.get_db_type_default_port(self.db_type)

    def get_database_info(self) -> dict[str, Any]:
        """
        Obtiene información básica de la base de datos

        Returns:
            Diccionario con información de la conexión y base de datos. Desde v4.6.0 (G11 de util_bbdd_web),
            ``connection_params`` lleva los secretos enmascarados (``"***"``,
            ``ConnectionParamsManager.redact_secrets``): el resultado se puede registrar o serializar.
        """
        return {
            "db_type": self.db_type,
            "db_type_name": self.get_database_type_name(),
            "db_type_description": self.get_database_type_description(),
            "database": self.database,
            "connection_params": ConnectionParamsManager.redact_secrets(self.db_type, self.conn_params),
            "default_port": self.get_default_port(),
            "supported_features": self.get_database_type_features(),
            "driver_info": self.get_database_type_driver_info(),
            "available_queries": self.get_available_queries(),
            "connection_status": "connected"
            if (self.pool_connection is not None or self._connection is not None)
            else "disconnected",
        }

    @property
    def metadata_source(self) -> CatalogSource:
        """Lectura del catálogo por lotes sobre las conexiones de este manager (ADR-003).

        Una consulta por schema y tipo de objeto con el driver nativo, en la caché del manager (``clear_cache()`` la
        invalida). Ver :meth:`get_schema_metadata`.
        """
        source: CatalogSource | None = self.__dict__.get("_catalog_source")
        if source is None:
            source = CatalogSource(
                get_catalog_dialect(self.db_type),
                ManagerCatalogExecutor(
                    lambda: self._get_sync_query_executor().connection_provider(),
                    lambda conn: self._get_sync_query_executor().connection_releaser(conn),
                    connection_params=self.conn_params,
                    charset_mode=str(self.conn_params.get("catalog_charset_mode") or "auto").lower(),
                    connection_turn=self._shared_connection_turn,
                ),
                source_id=self._catalog_source_id(),
                cache=self._catalog_cache(),
                default_schema=self._catalog_default_schema(),
            )
            self.__dict__["_catalog_source"] = source
        return source

    def get_schema_metadata(
        self,
        schema: str | None = None,
        *,
        kinds: Collection[Kind] = ALL_KINDS,
        tables: Collection[str] | None = None,
    ) -> SchemaSnapshot:
        """Metadatos de un schema con una consulta por tipo de objeto (tablas, columnas, claves, índices, routines…).

        Sustituye a recorrer el schema con ``get_columns(t)``, ``get_indices(t)``…: con 500 tablas en PostgreSQL,
        12 consultas en lugar de 2503 (ADR-003).

        Args:
            schema: Schema, owner o base de datos; por defecto el contexto de metadatos del manager (``main`` en SQLite).
            kinds: Tipos de objeto a leer; pedir después uno no leído lanza ``KindNotLoadedError``.
            tables: Limita la lectura a estas tablas (hasta 50; con más, se lee el schema completo).

        Returns:
            ``SchemaSnapshot`` inmutable con modelos neutros (``TableMeta``, ``ColumnMeta``, ``ForeignKeyMeta``…).

        Examples:
            >>> snapshot = manager.get_schema_metadata(kinds={Kind.TABLES, Kind.FOREIGN_KEYS})
            >>> [(fk.table, fk.ref_table) for fk in snapshot.all_foreign_keys()]
        """
        return self.metadata_source.snapshot(schema, kinds=kinds, tables=tables)

    def ping(self) -> float:
        """Comprueba que la conexión responde y devuelve el tiempo de ida y vuelta en segundos (v4.6.0, G13).

        Ejecuta una consulta trivial del catálogo con el driver nativo (también en HSQLDB, sin SQLAlchemy).

        Raises:
            Exception: La del driver o el pool si la base de datos no responde.

        Examples:
            >>> manager.ping() < 1.0
            True
        """
        start: float = time.perf_counter()
        self.metadata_source.ping()
        return time.perf_counter() - start

    def get_server_version(self) -> str | None:
        """Versión del servidor tal como la informa (``16.4``, ``11.4.2-MariaDB``, ``19.0.0.0.0``…; v4.6.0, G13).

        En SQLite, la de la biblioteca SQLite; en HSQLDB, ``DATABASE_VERSION()``. ``None`` si el servidor no la da.
        """
        return self.metadata_source.server_version()

    def get_server_version_info(self) -> tuple[int, ...] | None:
        """Versión del servidor como números, sin sufijos de distribución (5.0.0, G43 de util_bbdd_web).

        Los números del principio de :meth:`get_server_version`: ``(11, 4, 2)`` de ``11.4.2-MariaDB-1:11.4.2+maria~…``,
        ``(16, 4)`` de ``16.4 (Debian 16.4-1.pgdg120+1)``, ``(23, 26, 3, 0, 0)`` en Oracle 23ai. ``None`` si el servidor
        no da versión o no empieza por un número.

        Examples:
            >>> manager.get_server_version_info() >= (8, 0)
            True
        """
        return self.metadata_source.server_version_info()

    def get_schema_names(self) -> list[str]:
        """Schemas visibles para el usuario, ordenados, con el nombre que guarda el catálogo (v4.6.0, G17).

        En Oracle, el usuario en mayúsculas (``BENCH``; SQLAlchemy lo normaliza a ``bench``); en MySQL/MariaDB, las
        bases de datos; en SQLite, ``main`` y las adjuntas; en PostgreSQL, sin ``pg_*`` (como SQLAlchemy).
        """
        return self.metadata_source.schema_names()

    def get_databases(self) -> list[ServerDatabase]:
        """Bases de datos del servidor a las que puede entrar esta conexión, ordenadas por nombre (10.0.0).

        De cada una dice si es la actual, si es del sistema y si el usuario puede crear tablas en ella (``None`` si no
        se puede saber sin intentarlo). Se leen cada vez. En Oracle, SQLite y HSQLDB, donde una conexión no elige entre
        bases del mismo servidor, devuelve ``[]``.

        Examples:
            >>> [db.name for db in manager.get_databases() if not db.system and db.can_create is not False]
            ['ventas', 'ventas_pruebas']
        """
        return self.metadata_source.databases()

    # ==================== MÉTODO PARA SQLALCHEMY ====================

    def get_sqlalchemy_engine(self) -> Engine:
        """
        Obtiene el Engine de SQLAlchemy del manager (se crea en la primera llamada y se reutiliza).

        Este método es útil para usar SyncDatabaseManager con librerías que requieren
        una Engine de SQLAlchemy, como bulk_crud. ``close()`` cierra el Engine (``dispose``);
        una llamada posterior crea uno nuevo.

        Returns:
            Engine de SQLAlchemy configurado con la base de datos actual.

        Raises:
            ImportError: Si SQLAlchemy no está instalado.
            ConnectionError: Si hay error creando la Engine.

        Ejemplo:
            db_mgr = SyncDatabaseManager("oracle", {"user": "hr", "password": "pass", "service_name": "ORCL"})
            engine = db_mgr.get_sqlalchemy_engine()

            # Usar con bulk_crud
            from util_bbdd.bulk import bulk_crud
            bcm = bulk_crud(engine)
        """
        engine: Engine | None = self._sqlalchemy_engine
        if engine is not None:
            return engine
        attempt = self._engine_opening.join()
        with attempt.lock:
            engine = self._sqlalchemy_engine
            if engine is None:
                # Antes cada llamada creaba un Engine (pool propio + SELECT 1) que nadie cerraba.
                with self._engine_opening.run(attempt):
                    engine = SQLAlchemyEngineFactory.create_engine(
                        self.db_type,
                        self.conn_params,
                        self.database,
                        sql_server_driver=self.sql_server_driver,
                    )
                    with self._engine_guard:
                        discarded = attempt.error  # close() dejó de esperar
                        if discarded is None:
                            self._sqlalchemy_engine = engine
                    if discarded is not None:
                        engine.dispose()
                        raise discarded
        return engine

    def get_engine_readiness(self, *, locale: str = "es", purpose: Purpose | None = None) -> EngineReadinessReport:
        """Verifica las condiciones de ejecución del motor (``EngineReadinessAdvisor.assess``).

        Los checks estáticos usan los ``conn_params`` del manager; los dinámicos, una conexión de
        :meth:`get_sqlalchemy_engine`. Si no se puede crear el engine o conectar, solo se hacen los estáticos y el
        motivo queda en ``error``. ``DatabaseDocumentation`` lo usa para la sección «Condiciones del motor».

        Args:
            locale: Idioma de las recomendaciones y de ``error`` (``es`` o ``en``; 8.0.0).
            purpose: Solo los hallazgos que importan para ``read``, ``write`` o ``bulk`` (8.0.0); ``None``, todos.
                Los privilegios y el espacio se leen del catálogo (``CatalogReadinessFacts``).

        Returns:
            Hallazgos y condiciones de la verificación.

        Raises:
            InvalidArgumentError: Si el idioma no está soportado (``LOCALE_UNSUPPORTED``).

        Examples:
            >>> with SyncDatabaseManager("sqlite", {"database": ":memory:"}) as manager:
            ...     report = manager.get_engine_readiness()
            >>> report.supported
            True
        """
        validate_locale(locale)
        advisor = EngineReadinessAdvisor()
        try:
            engine = self.get_sqlalchemy_engine()
        except Exception as exc:
            return self._readiness_without_engine(advisor, exc, locale=locale, purpose=purpose)
        return advisor.assess(
            self.db_type,
            self.conn_params,
            engine=engine,
            locale=locale,
            purpose=purpose,
            facts=CatalogReadinessFacts,
        )

    # ==================== CONTEXT MANAGER ====================

    def __enter__(self) -> SyncDatabaseManager:
        """Context manager entry"""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        """Context manager exit - cierra la conexión"""
        self.close(timeout_seconds=self._default_close_timeout_seconds, force=False)

    def __del__(self) -> None:
        """Destructor - cierra la conexión"""
        try:
            self.close(timeout_seconds=self._default_close_timeout_seconds, force=True)
        except Exception:
            pass  # No propagar excepciones desde destructor

    # ==================== MÉTODOS ESTÁTICOS PARA VALIDACIÓN ====================

    @staticmethod
    def get_supported_db_types() -> list[str]:
        """
        Obtiene la lista de tipos de bases de datos soportados

        Returns:
            Lista de tipos de bases de datos soportados
        """
        return get_supported_db_types()

    @staticmethod
    def is_db_type_supported(db_type: str) -> bool:
        """
        Verifica si un tipo de base de datos está soportado

        Args:
            db_type: Tipo de base de datos a verificar

        Returns:
            True si está soportado, False en caso contrario
        """
        validator: DatabaseTypeValidator = get_database_validator()
        return validator.is_db_type_supported(db_type)

    @staticmethod
    def validate_db_type_static(db_type: str) -> bool:
        """
        Método estático para validar un tipo de base de datos

        Args:
            db_type: Tipo de base de datos a validar

        Returns:
            True si es válido

        Raises:
            InvalidDatabaseType: Si el tipo no es válido (es un ``ValidationError``, no un ``ValueError``).
        """
        return validate_db_type(db_type)

    @staticmethod
    def get_db_type_info_static(db_type: str) -> dict[str, Any]:
        """
        Método estático para obtener información de un tipo de base de datos

        Args:
            db_type: Tipo de base de datos

        Returns:
            Información del tipo de base de datos
        """
        return get_db_type_info(db_type)
