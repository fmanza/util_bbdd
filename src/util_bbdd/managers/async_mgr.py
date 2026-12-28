"""Gestor async de conexiones y ejecucion de consultas."""

from __future__ import annotations

import asyncio
import logging
import re
import time

from collections.abc import Awaitable, Callable, Collection
from pathlib import Path
from typing import Any, cast

from util_bbdd._drivers.validator import DatabaseTypeValidator

from .._core.async_cleanup import run_to_completion
from .._core.exceptions import (
    DatabaseConfigurationError,
    DatabaseOperationError,
    QueryError,
    ValidationError,
    carried,
)
from .._core.i18n import validate_locale
from .._drivers import get_database_validator, get_db_type_info, get_supported_db_types, validate_db_type
from ..async_utils import maybe_await
from ..connection._advisory import Purpose
from ..connection.close import (
    DEFAULT_CLOSE_TIMEOUT_SECONDS,
    AsyncCloseMode,
    normalize_close_mode,
    parse_close_timeout,
)
from ..connection.factory import ConnectionFactory
from ..connection.params import ConnectionParamsManager
from ..connection.performance_advisor import EngineReadinessAdvisor, EngineReadinessReport
from ..executors._read_only import validate_max_rows
from ..executors.async_query_executor import AsyncQueryExecutor
from ..factory.async_sqlalchemy_engine_factory import AsyncSQLAlchemyEngineFactory
from ..factory.pool_factory import PoolFactory
from ..metadata import (
    Rows,
)
from ..metadata.catalog_registry import get_catalog_dialect
from ..metadata.databases import ServerDatabase
from ..metadata.model import ALL_KINDS, Kind, SchemaSnapshot
from ..metadata.readiness_facts import CatalogReadinessFacts
from ..metadata.source import AsyncCatalogSource
from ..query import DatabaseQueries
from ..query.registry import PARAMETER_PATTERN
from ..results import CustomQueryResult, ResultNormalizer, RowOrNone
from ._catalog_executor import AsyncManagerCatalogExecutor
from ._catalog_facade import AsyncCatalogFacade
from ._manager_lifecycle import (
    OpenAttempt,
    SharedOpening,
    close_async_resources,
    get_async_connection,
    init_async_resources,
    release_async_connection,
)
from ._manager_shared_mixin import DatabaseManagerSharedMixin

type _Opening = SharedOpening[asyncio.Lock]


class AsyncDatabaseManager(AsyncCatalogFacade, DatabaseManagerSharedMixin):
    """Manager async-first para conexiones directas o con pool."""

    _ERROR_EXECUTOR_NOT_INITIALIZED = "AsyncQueryExecutor no inicializado"

    #: Bucle de eventos y sus dos aperturas (ver ``_openings``).
    _loop_openings: tuple[asyncio.AbstractEventLoop, _Opening, _Opening] | None = None

    def __init__(
        self,
        db_type: str,
        conn_params: dict[str, Any],
        use_pool: bool = True,
        connection_factory: Callable[..., Awaitable[Any]] | None = None,
        pool_factory: Callable[..., Awaitable[Any]] | None = None,
        queries_file: Path | None = None,
    ) -> None:
        """Inicializa el gestor async de base de datos.

        Args:
            db_type: Tipo de base de datos (los mismos que el manager sync).
            conn_params: Parámetros de conexión.
            use_pool: Habilita pool de conexiones (default True).
            connection_factory: Factoría async de conexiones directas; ``None`` = la de la librería.
            pool_factory: Factoría async de pools; ``None`` = la de la librería.
            queries_file: JSON con las consultas con nombre de ``execute_query_many``/``execute_query_one``, con el
                mismo formato que en ``SyncDatabaseManager`` (``{db_type: {nombre: sql}}``). ``None`` = el catálogo
                empaquetado (9.0.0; antes no había forma de cargar consultas con nombre en async).

        Raises:
            InvalidDatabaseType: Si ``db_type`` no está soportado (subclase de ``ValidationError``).
            ValidationError: Si la validación de parámetros falla o ``queries_file`` no es un JSON válido.
            DatabaseConfigurationError: Si ``queries_file`` no se puede leer (p. ej. no existe).
        """
        self.logger: logging.Logger = logging.getLogger(__name__)
        self.logger.info(f"🔧 Inicializando AsyncDatabaseManager para {db_type.upper()}")

        # Validar tipo de BD
        normalized_db_type: str = db_type.lower().strip()
        validator: DatabaseTypeValidator = get_database_validator()
        validator.validate_db_type(normalized_db_type)

        self.db_type: str = normalized_db_type
        # Misma validación que el manager sync (claves, requeridos y valores), sin inyectar los defaults del camino sync
        # (``driver="pymssql"``…): las configs los aplican al conectar. No se comprueban los drivers sync
        # (``DriverValidator``): el async usa otros (aiomysql, asyncpg, aioodbc…) y su ausencia falla al conectar.
        try:
            self.conn_params: dict[str, Any] = ConnectionParamsManager.prepare_and_validate(
                normalized_db_type,
                conn_params,
                validator,
                inject_defaults=False,
            )
        except ValidationError:
            raise
        except Exception as e:
            self.logger.error(f"❌ Error validando parámetros: {e}")
            raise ValidationError(str(e), db_type=normalized_db_type, **carried(e)) from e
        # De los conn_params validados (alias normalizados, p. ej. ``filepath`` en SQLite), como el manager sync.
        self.database: str = str(self.conn_params.get("database", "") or "").strip()
        self.use_pool: bool = use_pool
        self._query_catalog: DatabaseQueries = self._load_query_catalog(normalized_db_type, queries_file)

        # Inicializar cachés centralizados

        # Factories para conexión
        self._connection_factory: Callable[..., Awaitable[Any]] = (
            connection_factory or ConnectionFactory.create_async_connection
        )
        self._pool_factory: Callable[..., Awaitable[Any]] = pool_factory or PoolFactory.create_async_pool

        # Estado de conexión
        self._initialized: bool = False
        #: Engines que un ``close()`` cancelado dejó sin cerrar.
        self._undisposed_engines: list[Any] = []
        self._connection: Any = None
        self.pool_connection: Any = None
        self.query_executor: AsyncQueryExecutor | None = None
        self.result_normalizer = ResultNormalizer()

        self.logger.debug("✅ AsyncDatabaseManager pre-inicializado")

    def _load_query_catalog(self, db_type: str, queries_file: Path | None) -> DatabaseQueries:
        """Catálogo de consultas con nombre, con los mismos errores que el manager sync."""
        try:
            return DatabaseQueries(db_type, queries_file)
        except ValidationError:
            raise
        except ValueError as e:
            self.logger.error(f"❌ Fichero de consultas inválido: {e}")
            raise ValidationError(str(e), db_type=db_type, **carried(e)) from e
        except Exception as e:
            self.logger.error(f"❌ Error cargando el fichero de consultas: {e}")
            raise DatabaseConfigurationError(
                f"Error al inicializar AsyncDatabaseManager: {str(e)}", db_type=db_type
            ) from e

    async def init(self) -> AsyncDatabaseManager:
        """Inicializa recursos async una única vez, también si varias tareas lo piden a la vez."""
        if self._initialized:
            return self
        opening, _ = self._openings()
        attempt = opening.join()
        async with attempt.lock:
            if not self._initialized:
                with opening.run(attempt):
                    await self._open_resources(attempt)
        return self

    def _openings(self) -> tuple[_Opening, _Opening]:
        """Apertura del pool o la conexión, y apertura del Engine, cada una con su turno.

        Son dos porque ``close("graceful")`` tiene el primer turno mientras espera a que se devuelvan las conexiones:
        quien tiene una puede pedir el Engine antes de devolverla. Van por bucle de eventos: tras ``close()``, el manager
        se puede reutilizar en otro ``asyncio.run()``, y un ``asyncio.Lock`` que ha tenido tareas en espera no sirve ahí.
        """
        loop = asyncio.get_running_loop()
        if self._loop_openings is None or self._loop_openings[0] is not loop:
            self._loop_openings = (loop, SharedOpening(asyncio.Lock), SharedOpening(asyncio.Lock))
        return self._loop_openings[1], self._loop_openings[2]

    async def _open_resources(self, attempt: OpenAttempt[asyncio.Lock]) -> None:
        use_pool, pool_connection, connection = await init_async_resources(
            use_pool=self.use_pool,
            create_pool=lambda: self._pool_factory(self.db_type, self.conn_params),
            create_connection=lambda: self._connection_factory(self.db_type, self.conn_params),
        )
        if attempt.error is not None:  # close() dejó de esperar
            await run_to_completion(
                close_async_resources(
                    pool_connection=pool_connection,
                    connection=connection,
                    close_mode="immediate",
                    db_type=self.db_type,
                    logger=self.logger,
                )
            )
            raise attempt.error
        self.use_pool, self.pool_connection, self._connection = use_pool, pool_connection, connection

        # Construir executor
        self.query_executor = AsyncQueryExecutor(
            connection_provider=self.get_connection,
            connection_releaser=self.release_connection,
            registry=self._query_catalog.registry,
            resolver=self._query_catalog.resolver,
            pooled=self.pool_connection is not None,
        )
        self._initialized = True
        self.logger.info("✅ AsyncDatabaseManager inicializado")

    def _closed_while_opening(self) -> DatabaseOperationError:
        return DatabaseOperationError(
            "El manager se cerró mientras se abría la conexión", operation="INIT", db_type=self.db_type
        )

    async def __aenter__(self) -> AsyncDatabaseManager:
        return await self.init()

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.close(mode="immediate")

    async def get_connection(self) -> Any:
        """Obtiene conexión del pool o directa."""
        await self._ensure_initialized()
        return await get_async_connection(
            initialized=self._initialized,
            ensure_initialized=self._noop_init,
            pool_connection=self.pool_connection,
            connection=self._connection,
        )

    async def _noop_init(self) -> None:
        """Inicialización no-op (ya está hecha en init())."""
        pass

    async def release_connection(self, connection: Any) -> None:
        """Libera conexión al pool o no-op en conexión directa.

        Args:
            connection: Conexión obtenida con ``get_connection()``.
        """
        await release_async_connection(pool_connection=self.pool_connection, connection=connection)

    async def _ensure_initialized(self) -> None:
        """Garantiza inicialización perezosa del manager."""
        if not self._initialized:
            await self.init()

    async def _get_query_executor(self) -> AsyncQueryExecutor:
        """Retorna el executor async o lanza error de dominio."""
        await self._ensure_initialized()
        executor: AsyncQueryExecutor | None = self.query_executor
        if executor is None:
            self.logger.error("❌ AsyncQueryExecutor no inicializado")
            raise DatabaseOperationError(
                self._ERROR_EXECUTOR_NOT_INITIALIZED,
                operation="INIT",
                db_type=self.db_type,
            )
        return executor

    async def _run_manager_operation_async(
        self,
        action: Callable[[], Any | Awaitable[Any]],
        *,
        error_message: str,
        operation: str,
        table_name: str | None = None,
    ) -> Any:
        """Ejecuta operación del manager con passthrough de errores de dominio."""
        try:
            return await maybe_await(action())
        except DatabaseOperationError, QueryError:
            raise
        except Exception as err:
            self.logger.error(f"❌ {error_message}: {err}")
            raise DatabaseOperationError(error_message, operation, table_name, self.db_type) from err

    async def _execute_registered_query(
        self,
        *,
        query_name: str,
        params: dict[str, Any],
        expect_one: bool,
    ) -> RowOrNone | Rows:
        executor: AsyncQueryExecutor = await self._get_query_executor()
        execute = executor.execute_query_one if expect_one else executor.execute_query_many
        result = await self._run_manager_operation_async(
            action=lambda: execute(
                query_name=query_name,
                db_type=self.db_type,
                params=params,
            ),
            error_message=f"Error ejecutando consulta: {query_name}",
            operation="SELECT",
        )
        return cast(RowOrNone | Rows, result)

    async def _execute_custom_sql(
        self,
        *,
        sql: str,
        params: Any | None,
        expect_one: bool,
        read_only: bool = False,
        max_rows: int | None = None,
    ) -> RowOrNone | Rows:
        executor: AsyncQueryExecutor = await self._get_query_executor()
        # Solo si se piden: un ejecutor sustituido que no conozca read_only/max_rows sigue funcionando sin ellos.
        options: dict[str, Any] = {"read_only": True, "db_type": self.db_type} if read_only else {}
        if max_rows is not None:
            options["max_rows"] = max_rows
        execute = executor.execute_custom_one if expect_one else executor.execute_custom_many
        result = await self._run_manager_operation_async(
            action=lambda: execute(sql=sql, params=params, **options),
            error_message="Error ejecutando consulta SQL",
            operation="CUSTOM",
        )
        return cast(RowOrNone | Rows, result)

    async def execute_custom_many(
        self,
        sql: str,
        params: Any | None = None,
        *,
        read_only: bool = False,
        max_rows: int | None = None,
    ) -> Rows:
        """
        Ejecuta SQL custom y retorna múltiples filas.

        Confirma lo que escribe, salvo dentro de una transacción abierta por el usuario (11.0.0). Ver «Transacciones y
        confirmación» en ``docs/api/query_execution.md``.

        Args:
            sql: Consulta SQL a ejecutar.
            params: Diccionario de parámetros SQL (opcional).
            read_only: Como en ``SyncDatabaseManager.execute_custom_many`` (v4.6.0, G19); con asyncpg,
                ``conn.transaction(readonly=True)`` que se deshace al terminar.
            max_rows: Como en ``SyncDatabaseManager.execute_custom_many`` (v4.6.0, G20).

        Returns:
            Lista de filas resultantes.

        Raises:
            DatabaseOperationError: Si falla la ejecución (el error del driver queda en ``__cause__``); también una
                escritura con ``read_only=True``.
            QueryTimeoutError: Si se supera el plazo.
            ValueError: Si ``max_rows`` no es un entero ≥ 1.

        Examples:
            Ejecutar una query personalizada (async):

            >>> import asyncio
            >>> from util_bbdd import AsyncDatabaseManager
            >>> async def main():
            ...     manager = AsyncDatabaseManager(
            ...         db_type="postgresql",
            ...         conn_params={
            ...             "host": "localhost",
            ...             "port": 5432,
            ...             "user": "postgres",
            ...             "password": "secret",
            ...             "database": "mydb"
            ...         }
            ...     )
            ...     await manager.init()
            ...     result = await manager.execute_custom_many("SELECT * FROM users LIMIT 5")
            ...     print(f"Encontradas {len(result)} filas")
            ...     await manager.close()
            >>> asyncio.run(main())
        """
        validate_max_rows(max_rows)
        result = await self._execute_custom_sql(
            sql=sql,
            params=params,
            expect_one=False,
            read_only=read_only,
            max_rows=max_rows,
        )
        return cast(Rows, result)

    async def execute_custom_one(
        self,
        sql: str,
        params: Any | None = None,
        *,
        read_only: bool = False,
    ) -> RowOrNone:
        """
        Ejecuta SQL custom y retorna una única fila o None.

        Args:
            sql: Consulta SQL a ejecutar.
            params: Diccionario de parámetros SQL (opcional).
            read_only: Como en :meth:`execute_custom_many` (v4.6.0, G19).

        Returns:
            Una tupla (fila) si encuentra resultado, None si no hay filas.

        Raises:
            DatabaseOperationError: Si falla la ejecución (el error del driver queda en ``__cause__``).
            QueryTimeoutError: Si se supera el plazo.

        Examples:
            Obtener un registro único (async):

            >>> import asyncio
            >>> from util_bbdd import AsyncDatabaseManager
            >>> async def main():
            ...     manager = AsyncDatabaseManager(
            ...         db_type="postgresql",
            ...         conn_params={
            ...             "host": "localhost",
            ...             "port": 5432,
            ...             "user": "postgres",
            ...             "password": "secret",
            ...             "database": "mydb"
            ...         }
            ...     )
            ...     await manager.init()
            ...     user = await manager.execute_custom_one(
            ...         "SELECT id, name, email FROM users WHERE id = :id",
            ...         params={"id": 123}
            ...     )
            ...     if user:
            ...         print(f"Usuario encontrado: {user[1]} ({user[2]})")
            ...     else:
            ...         print("Usuario no encontrado")
            ...     await manager.close()
            >>> asyncio.run(main())
        """
        result = await self._execute_custom_sql(
            sql=sql,
            params=params,
            expect_one=True,
            read_only=read_only,
        )
        return cast(RowOrNone, result)

    async def execute_custom_result(
        self,
        sql: str,
        params: Any | None = None,
        timeout: float | None = None,
        *,
        read_only: bool = False,
        max_rows: int | None = None,
    ) -> CustomQueryResult:
        """Ejecuta SQL custom y devuelve sus columnas y filas (5.0.0, G42 de util_bbdd_web).

        Como ``SyncDatabaseManager.execute_custom_result``. Con asyncpg, la transacción de solo lectura es
        ``conn.transaction(readonly=True)`` y las columnas salen de la sentencia preparada (también sin filas).

        Args:
            sql: Consulta SQL a ejecutar.
            params: Diccionario de parámetros SQL (opcional).
            timeout: Plazo en segundos (opcional). Con ``read_only=True`` en PostgreSQL, MySQL y MariaDB también corta
                la consulta en el servidor (``statement_timeout``, D8-4; ``max_execution_time`` y
                ``max_statement_time``, 8.1.0).
            read_only: Como en :meth:`execute_custom_many`.
            max_rows: Como en :meth:`execute_custom_many`.

        Returns:
            ``CustomQueryResult`` con ``columns`` y ``rows``.

        Raises:
            DatabaseOperationError: Si falla la ejecución (el error del driver queda en ``__cause__``); también una
                escritura con ``read_only=True``.
            QueryTimeoutError: Si se supera ``timeout``.
            ValueError: Si ``max_rows`` no es un entero ≥ 1.

        Examples:
            >>> result = await manager.execute_custom_result("SELECT 1 AS a, 2 AS a", read_only=True)
            >>> result.columns
            ('a', 'a')
        """
        validate_max_rows(max_rows)
        executor: AsyncQueryExecutor = await self._get_query_executor()
        result = await self._run_manager_operation_async(
            action=lambda: executor.execute_custom_result(
                sql=sql,
                params=params,
                deadline_seconds=timeout,
                read_only=read_only,
                max_rows=max_rows,
                db_type=self.db_type,
            ),
            error_message="Error ejecutando consulta SQL",
            operation="CUSTOM",
        )
        return cast(CustomQueryResult, result)

    async def execute_query_many(
        self,
        query_name: str,
        **params: Any,
    ) -> Rows:
        """Ejecuta query registrada por nombre y retorna múltiples filas.

        Confirma lo que escribe, salvo dentro de una transacción abierta por el usuario (11.0.0). Ver «Transacciones y
        confirmación» en ``docs/api/query_execution.md``.

        Args:
            query_name: Nombre de la query registrada
            **params: Parámetros para la query

        Returns:
            Lista materializada de filas.

        Raises:
            QueryNotFoundError: Si la query no existe
            QueryValidationError: Si validación de parámetros falla
            DatabaseOperationError: Si falla la capa de manager/infraestructura.
        """
        result = await self._execute_registered_query(
            query_name=query_name,
            params=params,
            expect_one=False,
        )
        return cast(Rows, result)

    async def execute_query_one(
        self,
        query_name: str,
        **params: Any,
    ) -> RowOrNone:
        """Ejecuta query registrada por nombre y retorna una única fila o None.

        Args:
            query_name: Nombre de la query registrada
            **params: Parámetros para la query

        Returns:
            La primera fila, o ``None`` si la consulta no devuelve filas.

        Raises:
            QueryNotFoundError: Si la query no existe
            QueryValidationError: Si validación de parámetros falla
            DatabaseOperationError: Si falla la capa de manager/infraestructura.
        """
        result = await self._execute_registered_query(
            query_name=query_name,
            params=params,
            expect_one=True,
        )
        return cast(RowOrNone, result)

    async def resolve_query(self, query_name: str, **params: Any) -> Any:
        """Resuelve una query registrada y devuelve su SQL final y metadatos, sin ejecutarla.

        Args:
            query_name: Nombre de la consulta en el registro del motor.
            **params: Parámetros que se interpolan en la plantilla SQL.

        Returns:
            ``ResolvedQuery`` con ``final_sql``, ``validated``, ``warnings`` y ``metadata``.

        Raises:
            QueryNotFoundError: Si la consulta no existe para el motor.
            QueryValidationError: Si los parámetros no superan la validación del motor.
            DatabaseOperationError: Si falla la interpolación u otro error de la capa de manager.
        """
        executor: AsyncQueryExecutor = await self._get_query_executor()
        return await self._run_manager_operation_async(
            action=lambda: executor.resolver.bind(self.db_type).resolve(query_name, params),
            error_message=f"Error resolviendo consulta: {query_name}",
            operation="SELECT",
        )

    async def close(self, mode: AsyncCloseMode | str = "immediate") -> None:
        """Cierra pool o conexión directa con política explícita.

        Si otra tarea está abriendo el manager, espera a que termine y después cierra. No espera más de
        ``close_timeout`` (10 s si no tiene límite): pasado ese plazo vuelve, y lo que se estaba abriendo se cierra en
        cuanto se abra, con ``DatabaseOperationError`` para quien lo pidió.

        Args:
            mode: ``"immediate"`` termina el pool sin esperar; ``"graceful"`` espera a que se devuelvan las
                conexiones hasta ``close_timeout`` y, si no llegan, fuerza el cierre.

        Raises:
            ValueError: Si ``mode`` no es ``"immediate"`` ni ``"graceful"``.
            DatabaseOperationError: Si falla el cierre del Engine, del pool o de la conexión (se intentan todos).
        """
        close_mode: AsyncCloseMode = normalize_close_mode(mode)
        limit = parse_close_timeout(self.conn_params.get("close_timeout")) or DEFAULT_CLOSE_TIMEOUT_SECONDS
        deadline = asyncio.get_running_loop().time() + limit
        opening, _ = self._openings()
        attempt = await self._take_turn(opening, deadline)
        try:
            await self._close_resources(close_mode, deadline)
        finally:
            attempt.lock.release()

    async def _take_turn(self, opening: _Opening, deadline: float) -> OpenAttempt[asyncio.Lock]:
        """Coge el turno de ``opening``; si no llega antes de ``deadline``, descarta la apertura en curso."""
        attempt = opening.join()
        try:
            async with asyncio.timeout_at(deadline):
                await attempt.lock.acquire()
        except TimeoutError:
            self.logger.warning(f"[{self.db_type}] La apertura sigue en curso al cerrar: se descartará cuando termine")
            attempt = opening.discard(self._closed_while_opening())
            await attempt.lock.acquire()  # está libre: no espera
        return attempt

    async def _close_resources(self, close_mode: AsyncCloseMode, deadline: float) -> None:
        pool_connection = self.pool_connection
        connection = self._connection
        try:
            await close_async_resources(
                pool_connection=pool_connection,
                connection=connection,
                close_mode=close_mode,
                db_type=self.db_type,
                logger=self.logger,
                dispose_engine=lambda: self._dispose_engine(deadline),
            )
        finally:
            # Si otro close() dejó de esperar a este, el manager puede tener ya recursos nuevos
            if self.pool_connection is pool_connection and self._connection is connection:
                self.pool_connection = None
                self._connection = None
                self._initialized = False

    async def _dispose_engine(self, deadline: float) -> None:
        _, opening = self._openings()
        attempt = await self._take_turn(opening, deadline)
        engine: Any = getattr(self, "_sqlalchemy_engine", None)
        self._sqlalchemy_engine = None
        attempt.lock.release()
        if engine is not None:
            self._undisposed_engines.append(engine)
        # Un Engine sale de la lista solo si se ha cerrado: si se cancela, lo cierra el siguiente close(), también cuando
        # otra tarea ya ha creado uno nuevo.
        errors: list[Exception] = []
        for pending in list(self._undisposed_engines):
            try:
                await pending.dispose()
            except Exception as error:
                errors.append(error)
            if pending in self._undisposed_engines:
                self._undisposed_engines.remove(pending)
        if errors:
            raise errors[0]

    async def get_query_info(self) -> dict[str, Any]:
        """Obtiene información sobre las consultas disponibles para el motor.

        Returns:
            Diccionario con ``db_type``, ``total_queries``, ``query_names`` y ``queries`` (detalle por consulta).
        """
        executor: AsyncQueryExecutor = await self._get_query_executor()

        def _build_query_info() -> dict[str, Any]:
            queries: dict[str, str] = executor.registry.queries.get(self.db_type, {})
            info: dict[str, Any] = {
                "db_type": self.db_type,
                "total_queries": len(queries),
                "query_names": list(queries.keys()),
                "queries": {},
            }
            for name, query in queries.items():
                required_params: list[str] = list(set(re.findall(PARAMETER_PATTERN, query)))
                info["queries"][name] = {
                    "template": query,
                    "required_parameters": required_params,
                    "parameter_count": len(required_params),
                }
            return info

        result = await self._run_manager_operation_async(
            action=_build_query_info,
            error_message="Error obteniendo información de consultas",
            operation="SELECT",
        )
        return cast(dict[str, Any], result)

    def get_database_type_description(self) -> str:
        """Devuelve la descripción del tipo de base de datos configurado."""
        return get_database_validator().get_db_type_description(self.db_type)

    def get_database_type_info(self) -> dict[str, Any]:
        """Obtiene información completa del tipo de base de datos."""
        return get_database_validator().get_db_type_info(self.db_type)

    def get_database_type_name(self) -> str:
        """Obtiene el nombre descriptivo del tipo de base de datos."""
        return get_database_validator().get_db_type_name(self.db_type)

    def get_database_type_features(self) -> list[str]:
        """Obtiene las características soportadas del tipo de base de datos."""
        return get_database_validator().get_db_type_features(self.db_type)

    def get_database_type_driver_info(self) -> dict[str, Any]:
        """Obtiene información del driver del tipo de base de datos."""
        return get_database_validator().get_db_type_driver_info(self.db_type)

    def get_database_type_examples(self) -> dict[str, Any]:
        """Obtiene ejemplos de configuración para el tipo de base de datos."""
        return get_database_validator().get_db_type_examples(self.db_type)

    def get_default_port(self) -> int:
        """Obtiene el puerto por defecto del tipo de base de datos."""
        return get_database_validator().get_db_type_default_port(self.db_type)

    async def get_database_info(self) -> dict[str, Any]:
        """Obtiene información básica de la base de datos y su configuración.

        Desde v4.6.0 (G11 de util_bbdd_web), ``connection_params`` lleva los secretos enmascarados (``"***"``,
        ``ConnectionParamsManager.redact_secrets``), como en ``SyncDatabaseManager.get_database_info``.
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
            "available_queries": await self.get_available_queries(),
            "connection_status": "connected"
            if (self.pool_connection is not None or self._connection is not None)
            else "disconnected",
        }

    @property
    def metadata_source(self) -> AsyncCatalogSource:
        """Lectura async del catálogo por lotes sobre las conexiones de este manager (ADR-003).

        Ver :meth:`get_schema_metadata`; ``clear_cache()`` invalida su caché.
        """
        source: AsyncCatalogSource | None = self.__dict__.get("_catalog_source")
        if source is None:
            source = AsyncCatalogSource(
                get_catalog_dialect(self.db_type),
                AsyncManagerCatalogExecutor(
                    self.get_connection,
                    self.release_connection,
                    charset_mode=str(self.conn_params.get("catalog_charset_mode") or "auto").lower(),
                ),
                source_id=self._catalog_source_id(),
                cache=self._catalog_cache(),
                default_schema=self._catalog_default_schema(),
            )
            self.__dict__["_catalog_source"] = source
        return source

    async def get_schema_metadata(
        self,
        schema: str | None = None,
        *,
        kinds: Collection[Kind] = ALL_KINDS,
        tables: Collection[str] | None = None,
    ) -> SchemaSnapshot:
        """Metadatos de un schema con una consulta por tipo de objeto (ver ``SyncDatabaseManager.get_schema_metadata``).

        Args:
            schema: Schema, owner o base de datos; por defecto el contexto de metadatos del manager.
            kinds: Tipos de objeto a leer; pedir después uno no leído lanza ``KindNotLoadedError``.
            tables: Limita la lectura a estas tablas (hasta 50; con más, se lee el schema completo).

        Returns:
            ``SchemaSnapshot`` inmutable con modelos neutros.

        Examples:
            >>> snapshot = await manager.get_schema_metadata(kinds={Kind.TABLES, Kind.COLUMNS})
        """
        return await self.metadata_source.snapshot(schema, kinds=kinds, tables=tables)

    async def ping(self) -> float:
        """Como ``SyncDatabaseManager.ping``: tiempo de ida y vuelta en segundos (v4.6.0, G13)."""
        start: float = time.perf_counter()
        await self.metadata_source.ping()
        return time.perf_counter() - start

    async def get_server_version(self) -> str | None:
        """Como ``SyncDatabaseManager.get_server_version`` (v4.6.0, G13)."""
        return await self.metadata_source.server_version()

    async def get_server_version_info(self) -> tuple[int, ...] | None:
        """Como ``SyncDatabaseManager.get_server_version_info`` (5.0.0, G43)."""
        return await self.metadata_source.server_version_info()

    async def get_schema_names(self) -> list[str]:
        """Como ``SyncDatabaseManager.get_schema_names`` (v4.6.0, G17)."""
        return await self.metadata_source.schema_names()

    async def get_databases(self) -> list[ServerDatabase]:
        """Como ``SyncDatabaseManager.get_databases`` (10.0.0)."""
        return await self.metadata_source.databases()

    async def get_sqlalchemy_engine(self) -> Any:
        """AsyncEngine de SQLAlchemy del manager: se crea en la primera llamada, se reutiliza y ``close()`` lo cierra."""
        engine: Any = getattr(self, "_sqlalchemy_engine", None)
        if engine is not None:
            return engine
        _, opening = self._openings()
        attempt = opening.join()
        async with attempt.lock:
            engine = getattr(self, "_sqlalchemy_engine", None)
            if engine is None:
                with opening.run(attempt):
                    engine = await AsyncSQLAlchemyEngineFactory.create_engine(
                        self.db_type,
                        self.conn_params,
                        self.database,
                        use_pool=self.use_pool,
                        sql_server_driver="aioodbc",  # el camino async de SQL Server siempre usa aioodbc
                    )
                    if attempt.error is not None:  # close() dejó de esperar
                        await run_to_completion(engine.dispose())
                        raise attempt.error
                self._sqlalchemy_engine = engine
        return engine

    async def get_engine_readiness(
        self, *, locale: str = "es", purpose: Purpose | None = None
    ) -> EngineReadinessReport:
        """Verifica las condiciones de ejecución del motor (``EngineReadinessAdvisor.assess_async``).

        Equivalente async de ``SyncDatabaseManager.get_engine_readiness`` (T-10, 2026-10-16): los checks estáticos usan
        los ``conn_params`` del manager; los dinámicos, una conexión de :meth:`get_sqlalchemy_engine` (el
        ``AsyncEngine``, vía ``run_sync``). Si no se puede crear el engine o conectar, solo se hacen los estáticos y el
        motivo queda en ``error``.

        Args:
            locale: Idioma de las recomendaciones y de ``error`` (``es`` o ``en``; 8.0.0).
            purpose: Solo los hallazgos que importan para ``read``, ``write`` o ``bulk`` (8.0.0); ``None``, todos.
                Los privilegios y el espacio se leen del catálogo (``CatalogReadinessFacts``).

        Returns:
            Hallazgos y condiciones de la verificación.

        Raises:
            InvalidArgumentError: Si el idioma no está soportado (``LOCALE_UNSUPPORTED``).

        Examples:
            >>> async with AsyncDatabaseManager("sqlite", {"database": ":memory:"}) as manager:
            ...     report = await manager.get_engine_readiness()
            >>> report.supported
            True
        """
        validate_locale(locale)
        advisor = EngineReadinessAdvisor()
        try:
            engine = await self.get_sqlalchemy_engine()
        except Exception as exc:
            return self._readiness_without_engine(advisor, exc, locale=locale, purpose=purpose)
        return await advisor.assess_async(
            self.db_type,
            self.conn_params,
            engine=engine,
            locale=locale,
            purpose=purpose,
            facts=CatalogReadinessFacts,
        )

    @staticmethod
    def get_supported_db_types() -> list[str]:
        """Obtiene lista de tipos de bases de datos soportados."""
        return get_supported_db_types()

    @staticmethod
    def get_db_type_info_static(db_type: str) -> dict[str, Any]:
        """Obtiene información de un tipo de base de datos (método estático).

        Args:
            db_type: Tipo de base de datos.

        Returns:
            Información del tipo de base de datos.
        """
        return get_db_type_info(db_type)

    @staticmethod
    def is_db_type_supported(db_type: str) -> bool:
        """Indica si el tipo de base de datos está soportado (mismo contrato que en ``SyncDatabaseManager``).

        Args:
            db_type: Tipo de base de datos a verificar.

        Returns:
            ``True`` si está soportado.
        """
        validator: DatabaseTypeValidator = get_database_validator()
        return validator.is_db_type_supported(db_type)

    @staticmethod
    def validate_db_type_static(db_type: str) -> bool:
        """Valida un tipo de base de datos (mismo contrato que en ``SyncDatabaseManager``).

        Args:
            db_type: Tipo de base de datos a validar.

        Returns:
            ``True`` si es válido.

        Raises:
            InvalidDatabaseType: Si el tipo no es válido (es un ``ValidationError``, no un ``ValueError``).
        """
        return validate_db_type(db_type)

    async def get_available_queries(self) -> list[str]:
        """Obtiene los nombres de las consultas disponibles para el motor.

        Returns:
            Lista de nombres de consultas registradas.
        """
        executor: AsyncQueryExecutor = await self._get_query_executor()
        result = await self._run_manager_operation_async(
            action=lambda: executor.registry.get_available_queries(self.db_type),
            error_message="Error obteniendo listado de consultas disponibles",
            operation="SELECT",
        )
        return cast(list[str], result)
