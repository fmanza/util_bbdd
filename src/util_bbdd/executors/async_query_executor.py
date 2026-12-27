"""Ejecutor de queries async."""

import asyncio
import logging
import re
import time

from collections.abc import AsyncGenerator, Awaitable, Callable, Coroutine
from contextlib import asynccontextmanager
from typing import Any

from .._core.async_cleanup import CLEANUP_TIMEOUT_SECONDS, run_to_completion
from .._core.exceptions import (
    DatabaseOperationError,
    QueryNotFoundError,
    QueryTimeoutError,
    QueryValidationError,
)
from ..async_utils import maybe_await
from ..query.registry import QueryRegistry
from ..query.resolver import QueryResolver
from ..results import CustomQueryResult, ResultNormalizer, RowOrNone, Rows
from ._oracle_numbers import prepare_query_cursor
from ._read_only import (
    is_server_timeout,
    read_only_statements,
    require_query,
    server_timeout_restore,
    server_timeout_statements,
    set_multi_statements,
    validate_max_rows,
)
from ._shared import UNCONFIRMED_WARNING, QueryExecutorSharedMixin
from ._transaction import PENDING_CHANGES_CODE, CallTransaction, reject_pending_changes

# ``%`` literales en SQL para drivers pyformat (PyMySQL/aiomysql): todo ``%`` que no sea marcador (``%(nombre)s``) ni esté
# ya escapado (``%%``) se duplica. ``%s`` no es marcador: los parámetros van por nombre (``DATE_FORMAT(d, '%H:%i:%s')``).
_PYFORMAT_LITERAL_PERCENT: re.Pattern[str] = re.compile(r"%%|%(?!\([A-Za-z_]\w*\)s)")

# asyncpg no es DB-API: se ejecuta con ``fetch``/``fetchrow`` y parámetros ``$n``. Se traducen los dos estilos con nombre
# que ya reconoce el ejecutor (``%(nombre)s``, el de psycopg en sync, y ``:nombre``); ``::`` (cast) y ``'10:30'`` no son
# parámetros. Hotfix A-02 (audit-code 2026-10-15b): literales ``'...'``, identificadores ``"..."`` y comentarios se
# reconocen antes y se dejan tal cual; sin ello ``SELECT ':id', :id`` enviaba ``'$1'`` y cambiaba el literal.
_ASYNCPG_PARAM: re.Pattern[str] = re.compile(
    r"""(?P<skip>'(?:[^']|'')*'|"(?:[^"]|"")*"|--[^\n]*|/\*.*?\*/)"""
    r"|%\((?P<pyformat>[A-Za-z_]\w*)\)s|(?<![:\w]):(?P<named>[A-Za-z_]\w*)",
    re.DOTALL,
)


class AsyncQueryExecutor(QueryExecutorSharedMixin):
    """Ejecuta queries SQL de forma asincrónica."""

    def __init__(
        self,
        connection_provider: Callable[[], Awaitable[Any]],
        connection_releaser: Callable[[Any], Awaitable[None]],
        registry: QueryRegistry | None = None,
        resolver: QueryResolver | None = None,
        *,
        pooled: bool = False,
    ) -> None:
        """``pooled``: cada llamada recibe una conexión solo para ella (11.0.0, :class:`CallTransaction`)."""
        self.pooled: bool = pooled
        self.logger: logging.Logger = logging.getLogger(__name__)
        self.connection_provider: Callable[[], Awaitable[Any]] = connection_provider
        self.connection_releaser: Callable[[Any], Awaitable[None]] = connection_releaser
        self.registry: QueryRegistry = registry or QueryRegistry()
        self.resolver: QueryResolver = resolver or QueryResolver(self.registry)
        self._bound_resolvers: dict[str, QueryResolver] = {}
        self.result_normalizer = ResultNormalizer()

    @asynccontextmanager
    async def _timeout_context(self, timeout_message: str, deadline_seconds: float | None) -> AsyncGenerator[None]:
        if deadline_seconds is None:
            yield
            return
        try:
            async with asyncio.timeout(deadline_seconds):
                yield
        except TimeoutError as err:
            raise QueryTimeoutError(timeout_message) from err

    async def _materialize_lob_value(self, value: Any) -> Any:
        """Materializa LOB/CLOB/BLOB mientras la conexión sigue abierta.

        Con ``oracledb`` async, ``AsyncLOB.read()`` es una corrutina: hay que esperarla (antes se devolvía la corrutina en
        lugar del contenido). Primero se buscan los LOB sin ``await``, así un resultado sin LOB no paga una corrutina
        por celda; solo si hay alguno se leen (en orden, la conexión no admite lecturas concurrentes) y se sustituyen.
        Si uno no se puede leer, el error sigue: devolver ``""`` lo haría pasar por vacío.
        """
        lobs: list[Any] = []
        self._collect_lobs(value, lobs)
        if not lobs:
            return value
        contents: dict[int, Any] = {}
        for lob in lobs:
            if id(lob) in contents:
                continue
            contents[id(lob)] = await maybe_await(lob.read())
        return self._replace_lobs(value, contents)

    @staticmethod
    def _normalize_sql_for_db(sql: str, db_type: str, params: dict[str, Any] | None = None) -> str:
        """Escapa ``%`` literales para aiomysql, que en async sirve a MySQL y a MariaDB.

        Solo formatea si recibe parámetros (ver ``SyncQueryExecutor._normalize_sql_for_db``).
        """
        if db_type in ("mariadb", "mysql") and params and AsyncQueryExecutor._sql_uses_bind_params(sql, params):
            return _PYFORMAT_LITERAL_PERCENT.sub("%%", sql)
        return sql

    def _resolve_execute_params(self, sql: str, params: dict[str, Any]) -> dict[str, Any] | None:
        if self._sql_uses_bind_params(sql, params):
            return params
        return None

    @staticmethod
    def _is_asyncpg(conn: Any) -> bool:
        """``True`` con una conexión de asyncpg (también el proxy de su pool): no tiene cursores DB-API."""
        return type(conn).__module__.startswith("asyncpg")

    @staticmethod
    def _to_asyncpg(sql: str, params: dict[str, Any] | None) -> tuple[str, list[Any]]:
        """``sql`` con ``%(nombre)s``/``:nombre`` como ``$n`` (en orden de primera aparición) y sus valores."""
        if not params:
            return sql, []
        names: list[str] = []
        pyformat: bool = False

        def replace(match: re.Match[str]) -> str:
            nonlocal pyformat
            if match.group("skip") is not None:
                return match.group(0)
            name: str = match.group("pyformat") or match.group("named")
            if name not in params:
                return match.group(0)
            pyformat = pyformat or match.group("pyformat") is not None
            if name not in names:
                names.append(name)
            return f"${names.index(name) + 1}"

        translated: str = _ASYNCPG_PARAM.sub(replace, sql)
        if pyformat:
            translated = translated.replace("%%", "%")  # escape de psycopg; con ``$n`` el ``%`` es literal
        return translated, [params[name] for name in names]

    async def _fetch_asyncpg(
        self, conn: Any, sql: str, params: dict[str, Any] | None, expect_one: bool, max_rows: int | None = None
    ) -> tuple[RowOrNone | Rows, int]:
        """Ejecuta ``sql`` con asyncpg (``fetchrow``/``fetch``) y normaliza como la vía de cursor."""
        driver_sql, args = self._to_asyncpg(sql, params)
        if expect_one:
            record = await conn.fetchrow(driver_sql, *args)
            result_one = self.result_normalizer.normalize_one(None if record is None else tuple(record))
            return result_one, 0 if result_one is None else 1
        if max_rows is not None:
            # G20: un cursor de servidor (necesita transacción) para no traer más de max_rows filas.
            async with conn.transaction():
                records = await (await conn.cursor(driver_sql, *args)).fetch(max_rows)
        else:
            records = await conn.fetch(driver_sql, *args)
        result_many = self.result_normalizer.normalize_many([tuple(record) for record in records])
        return result_many, len(result_many)

    async def _fetch_asyncpg_described(
        self, conn: Any, sql: str, params: dict[str, Any] | None, max_rows: int | None, columns: list[str]
    ) -> tuple[Rows, int]:
        """Como :meth:`_fetch_asyncpg` (varias filas), con los nombres de columna en ``columns`` (G42, 5.0.0).

        Los ``Record`` de asyncpg no dan las columnas si no hay filas: se sacan de la sentencia preparada.
        """
        driver_sql, args = self._to_asyncpg(sql, params)
        statement = await conn.prepare(driver_sql)
        columns.extend(str(attribute.name) for attribute in statement.get_attributes())
        if max_rows is not None:
            async with conn.transaction():
                records = await (await statement.cursor(*args)).fetch(max_rows)
        else:
            records = await statement.fetch(*args)
        result_many = self.result_normalizer.normalize_many([tuple(record) for record in records])
        return result_many, len(result_many)

    async def _get_cursor(self, conn: Any) -> tuple[Any, bool]:
        if hasattr(conn, "cursor"):
            cursor = await maybe_await(conn.cursor())
            return cursor, cursor is not conn
        return conn, False

    async def _execute_sql_with_optional_params(self, cursor: Any, sql: str, params: dict[str, Any] | None) -> None:
        if params:
            await maybe_await(cursor.execute(sql, params))
            return
        await maybe_await(cursor.execute(sql))

    async def _fetch_and_normalize(
        self, cursor: Any, expect_one: bool, max_rows: int | None = None
    ) -> tuple[RowOrNone | Rows, int]:
        if expect_one:
            fetched_one = await maybe_await(cursor.fetchone())
            materialized_one = await self._materialize_lob_value(fetched_one)
            result_one = self.result_normalizer.normalize_one(materialized_one)
            result_rows = 1 if result_one is not None else 0
            return result_one, result_rows

        # G20 (v4.6.0): con max_rows, solo esas filas llegan a memoria (fetchmany).
        fetch = cursor.fetchall() if max_rows is None else cursor.fetchmany(max_rows)
        fetched_many = await maybe_await(fetch)
        materialized_many = await self._materialize_lob_value(fetched_many)
        result_many = self.result_normalizer.normalize_many(materialized_many)
        return result_many, len(result_many)

    async def _cleanup_cursor_and_connection(self, owns_cursor: bool, cursor: Any, conn: Any) -> None:
        if owns_cursor and cursor and hasattr(cursor, "close"):
            try:
                await maybe_await(cursor.close())
            except Exception:
                self.logger.debug("No se pudo cerrar cursor async", exc_info=True)
        if conn:
            await self.connection_releaser(conn)

    async def _execute_resolved(
        self,
        query_name: str,
        db_type: str,
        params: dict[str, Any],
        deadline_seconds: float | None,
        expect_one: bool,
    ) -> RowOrNone | Rows:
        conn = None
        cursor = None
        owns_cursor = False
        call = CallTransaction()
        start_time: float = time.perf_counter()  # monotónico (T1)
        result: RowOrNone | Rows

        try:
            async with self._timeout_context(
                f"Query execution exceeded timeout: {query_name}",
                deadline_seconds=deadline_seconds,
            ):
                resolved = self._get_bound_resolver(db_type).resolve(query_name=query_name, params=params)
                final_sql: str = self._normalize_sql_for_db(resolved.final_sql, db_type, params)
                self.logger.debug(f"SQL final: {final_sql}")

                conn = await self.connection_provider()
                call = CallTransaction.start(conn, final_sql, pooled=self.pooled)
                execute_params = self._resolve_execute_params(final_sql, params)
                if self._is_asyncpg(conn):
                    result, result_rows = await self._fetch_asyncpg(conn, final_sql, execute_params, expect_one)
                else:
                    cursor, owns_cursor = await self._get_cursor(conn)
                    prepare_query_cursor(conn, cursor)
                    await self._execute_sql_with_optional_params(cursor, final_sql, execute_params)
                    if getattr(cursor, "description", ()) is None:  # sin conjunto de resultados (p. ej. un DML)
                        result, result_rows = (None if expect_one else []), 0
                    else:
                        result, result_rows = await self._fetch_and_normalize(cursor, expect_one)
                    await self._read_more_results(call, cursor)

            await self._commit_own(call, conn)
            elapsed_ms: float = (time.perf_counter() - start_time) * 1000
            self.logger.debug(
                f"✅ Query executed: query_name={query_name}, db_type={db_type}, "
                f"elapsed_ms={elapsed_ms:.2f}, result_rows={result_rows}"
            )
            return result

        except QueryNotFoundError, QueryValidationError, QueryTimeoutError:
            raise
        except Exception as err:
            msg = f"Error executing query {query_name}: {self._describe(call, err)}"
            self.logger.error(msg, exc_info=True)
            raise DatabaseOperationError(msg, "SELECT", db_type=db_type) from err
        finally:
            await run_to_completion(self._finish(owns_cursor, cursor, conn, self._rollback_own(call, conn)))

    async def _execute_custom(
        self,
        sql: str,
        params: dict[str, Any] | None,
        deadline_seconds: float | None,
        expect_one: bool,
        *,
        read_only: bool = False,
        max_rows: int | None = None,
        db_type: str | None = None,
        columns: list[str] | None = None,
        server_timeout: bool = False,
    ) -> RowOrNone | Rows:
        """Como ``SyncQueryExecutor._execute_custom``: ``columns`` y ``server_timeout`` para ``execute_custom_result``."""
        conn = None
        cursor = None
        owns_cursor = False
        start_time: float = time.perf_counter()  # monotónico (T1)
        validate_max_rows(max_rows)
        prelude, epilogue = read_only_statements(db_type) if read_only else ((), ())
        if read_only:
            require_query(db_type, sql)
        timeout_statements = (
            server_timeout_statements(db_type, deadline_seconds) if read_only and server_timeout else ()
        )
        if read_only and server_timeout:
            epilogue += server_timeout_restore(db_type, deadline_seconds)
        asyncpg_transaction: Any = None
        started = False
        finished = False
        call = CallTransaction()
        result: RowOrNone | Rows

        try:
            async with self._timeout_context(
                "Custom query execution exceeded timeout",
                deadline_seconds=deadline_seconds,
            ):
                conn = await self.connection_provider()
                if read_only:
                    reject_pending_changes(conn)
                    started = True
                else:
                    call = CallTransaction.start(conn, sql, pooled=self.pooled)
                if self._is_asyncpg(conn):
                    if read_only:
                        asyncpg_transaction = conn.transaction(readonly=True)
                        await asyncpg_transaction.start()
                        for statement in timeout_statements:
                            await conn.execute(statement)
                    if columns is not None:
                        result, result_rows = await self._fetch_asyncpg_described(conn, sql, params, max_rows, columns)
                    else:
                        result, result_rows = await self._fetch_asyncpg(conn, sql, params, expect_one, max_rows)
                else:
                    if read_only:
                        await self._start_read_only(conn, prelude + timeout_statements)
                    cursor, owns_cursor = await self._get_cursor(conn)
                    prepare_query_cursor(conn, cursor)
                    await self._execute_sql_with_optional_params(cursor, sql, params)
                    description = getattr(cursor, "description", None)
                    if columns is not None:
                        columns.extend(str(item[0]) for item in description or ())
                    # Sin conjunto de resultados (p. ej. un DML) no hay filas: como ``SyncQueryExecutor``.
                    if getattr(cursor, "description", ()) is None and (columns is not None or not read_only):
                        result, result_rows = (None if expect_one else []), 0
                    else:
                        result, result_rows = await self._fetch_and_normalize(cursor, expect_one, max_rows)
                    await self._read_more_results(call, cursor)

            await self._commit_own(call, conn)
            finished = True
            elapsed_ms: float = (time.perf_counter() - start_time) * 1000
            self.logger.debug(f"✅ Custom query executed: elapsed_ms={elapsed_ms:.2f}, result_rows={result_rows}")
            return result

        except QueryTimeoutError:
            raise
        except Exception as err:
            if getattr(err, "code", None) == PENDING_CHANGES_CODE:
                raise
            if server_timeout and is_server_timeout(err):
                raise QueryTimeoutError("Custom query execution exceeded timeout") from err
            msg = f"Error executing custom query: {self._describe(call, err)}"
            self.logger.error(msg, exc_info=True)
            raise DatabaseOperationError(msg, "CUSTOM", db_type="unknown") from err
        finally:
            restore = self._rollback_own(call, conn)
            if asyncpg_transaction is not None:
                restore = self._quietly(asyncpg_transaction.rollback())
            elif started:  # si no llegó a empezar, un rollback se llevaría los cambios del usuario
                restore = self._end_read_only(conn, epilogue, None if finished else cursor)
            await run_to_completion(self._finish(owns_cursor, cursor, conn, restore))

    async def _commit_own(self, call: CallTransaction, conn: Any) -> None:
        """Como ``SyncQueryExecutor._commit_own``: fuera del plazo, y termina aunque se cancele la tarea.

        Interrumpir un ``commit()`` no dice si ha guardado. Tras una cancelación se espera como mucho
        ``CLEANUP_TIMEOUT_SECONDS``, por si se ha perdido la conexión.
        """
        if call.unconfirmed:
            self.logger.warning(UNCONFIRMED_WARNING)
        if not call.owned:
            return
        call.committing = True
        task = asyncio.ensure_future(self._commit(call, conn))
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            await run_to_completion(asyncio.wait({task}, timeout=CLEANUP_TIMEOUT_SECONDS))
            if not task.done():
                task.cancel()
            elif not task.cancelled():
                task.exception()  # se da por leído: manda la cancelación
            raise

    async def _read_more_results(self, call: CallTransaction, cursor: Any) -> None:
        """Dentro del plazo: aquí se espera a las demás sentencias del texto y aparecen sus errores."""
        if call.has_more_results(cursor):
            while await maybe_await(cursor.nextset()):
                pass

    async def _commit(self, call: CallTransaction, conn: Any) -> None:
        if call.pending(conn):
            await maybe_await(conn.commit())
        call.owned = False

    def _rollback_own(self, call: CallTransaction, conn: Any) -> Coroutine[Any, Any, None] | None:
        """``rollback()`` de la transacción que ha abierto la llamada, para ``_finish``; ``None`` si no queda ninguna.

        Con aioodbc lo hace el pool al recibir la conexión, y la cierra si no puede.
        """
        if not call.owned or call.root == "aioodbc":
            return None
        return self._quietly(self._rollback(conn))

    async def _rollback(self, conn: Any) -> None:
        await maybe_await(conn.rollback())

    async def _finish(
        self, owns_cursor: bool, cursor: Any, conn: Any, restore: Coroutine[Any, Any, None] | None = None
    ) -> None:
        """Cierra la transacción de la llamada (``restore``) y devuelve la conexión, en un único paso.

        Va en ``run_to_completion``: si la cancelación llegaba durante la limpieza, la conexión no volvía al pool y el
        manager se quedaba sin ella (10.2.0, COR-03).
        """
        try:
            if restore is not None:
                await restore
        finally:
            await self._cleanup_cursor_and_connection(owns_cursor, cursor, conn)

    async def _quietly(self, awaitable: Any) -> None:
        """Espera ``awaitable`` y solo registra su fallo (cierre de la transacción de la llamada)."""
        try:
            await asyncio.wait_for(maybe_await(awaitable), CLEANUP_TIMEOUT_SECONDS)
        except Exception:
            self.logger.debug("Cierre de la transacción no aplicable", exc_info=True)

    async def _run_statements(self, conn: Any, statements: tuple[str, ...]) -> None:
        cursor, owns_cursor = await self._get_cursor(conn)
        try:
            for statement in statements:
                await maybe_await(cursor.execute(statement))
        finally:
            if owns_cursor and hasattr(cursor, "close"):
                await maybe_await(cursor.close())

    async def _start_read_only(self, conn: Any, prelude: tuple[str, ...]) -> None:
        """Como ``SyncQueryExecutor._start_read_only`` (G19)."""
        if hasattr(conn, "rollback"):
            await self._quietly(conn.rollback())
        await set_multi_statements(conn, enabled=False)
        await self._run_statements(conn, prelude)

    async def _end_read_only(self, conn: Any, epilogue: tuple[str, ...], unfinished: Any = None) -> None:
        """Como ``SyncQueryExecutor._end_read_only`` (G19).

        ``unfinished``: cursor de una consulta que no terminó. Cancelar la tarea no la para en el hilo de aiosqlite, y
        la limpieza agotaba su plazo esperándola y dejaba la única conexión en solo lectura.
        """
        if unfinished is not None and type(conn).__module__.startswith("aiosqlite"):
            await self._quietly(conn.interrupt())
            # SQLite interrumpe también las sentencias nuevas mientras quede alguna a medias: la cierra el cursor.
            await self._quietly(unfinished.close())
        if hasattr(conn, "rollback"):
            await self._quietly(conn.rollback())
        try:
            await asyncio.wait_for(self._restore_session(conn, epilogue), CLEANUP_TIMEOUT_SECONDS)
        except Exception:
            self.logger.warning("No se pudo restaurar la sesión tras una consulta read_only", exc_info=True)
            if type(conn).__module__.startswith("aiomysql"):
                conn.close()  # al devolverla cerrada, el pool abre otra: no vuelve en solo lectura

    async def _restore_session(self, conn: Any, epilogue: tuple[str, ...]) -> None:
        if type(conn).__module__.startswith("aiosqlite"):
            # Cada orden entra en la cola del hilo en cuanto se pide: se ejecuta aunque venza el plazo, y antes que
            # cualquier uso posterior de la conexión.
            await asyncio.gather(*(conn.execute_fetchall(statement) for statement in epilogue))
            return
        await self._run_statements(conn, epilogue)
        await set_multi_statements(conn, enabled=True)

    async def execute_query_many(
        self,
        query_name: str,
        db_type: str,
        params: dict[str, Any] | None = None,
        deadline_seconds: float | None = None,
    ) -> Rows:
        """Resuelve ``query_name`` para ``db_type`` con ``params``, la ejecuta y devuelve todas las filas.

        Raises:
            QueryNotFoundError: Si la consulta no existe para el motor.
            QueryValidationError: Si los parámetros no superan la validación del motor.
            QueryTimeoutError: Si se supera ``deadline_seconds``.
            DatabaseOperationError: Si falla la ejecución (el error original queda en ``__cause__``).
        """
        result = await self._execute_resolved(
            query_name=query_name,
            db_type=db_type,
            params=params or {},
            deadline_seconds=deadline_seconds,
            expect_one=False,
        )
        return self.result_normalizer.normalize_many(result)

    async def execute_query_one(
        self,
        query_name: str,
        db_type: str,
        params: dict[str, Any] | None = None,
        deadline_seconds: float | None = None,
    ) -> RowOrNone:
        """Como :meth:`execute_query_many`, pero devuelve la primera fila o ``None``."""
        result = await self._execute_resolved(
            query_name=query_name,
            db_type=db_type,
            params=params or {},
            deadline_seconds=deadline_seconds,
            expect_one=True,
        )
        return self.result_normalizer.normalize_one(result)

    async def execute_custom_many(
        self,
        sql: str,
        params: dict[str, Any] | None = None,
        deadline_seconds: float | None = None,
        *,
        read_only: bool = False,
        max_rows: int | None = None,
        db_type: str | None = None,
    ) -> Rows:
        """Ejecuta ``sql`` (parámetros ``:nombre``) y devuelve todas las filas.

        ``read_only``, ``max_rows`` y ``db_type`` como en ``SyncQueryExecutor.execute_custom_many`` (v4.6.0); con
        asyncpg la transacción de solo lectura es ``conn.transaction(readonly=True)``.

        Raises:
            QueryTimeoutError: Si se supera ``deadline_seconds``.
            DatabaseOperationError: Si falla la ejecución (el error original queda en ``__cause__``).
            ValueError: Si ``max_rows`` no es un entero ≥ 1, o ``read_only`` sin ``db_type`` válido.
        """
        result = await self._execute_custom(
            sql=sql,
            params=params,
            deadline_seconds=deadline_seconds,
            expect_one=False,
            read_only=read_only,
            max_rows=max_rows,
            db_type=db_type,
        )
        return self.result_normalizer.normalize_many(result)

    async def execute_custom_one(
        self,
        sql: str,
        params: dict[str, Any] | None = None,
        deadline_seconds: float | None = None,
        *,
        read_only: bool = False,
        db_type: str | None = None,
    ) -> RowOrNone:
        """Como :meth:`execute_custom_many`, pero devuelve la primera fila o ``None``."""
        result = await self._execute_custom(
            sql=sql,
            params=params,
            deadline_seconds=deadline_seconds,
            expect_one=True,
            read_only=read_only,
            db_type=db_type,
        )
        return self.result_normalizer.normalize_one(result)

    async def execute_custom_result(
        self,
        sql: str,
        params: dict[str, Any] | None = None,
        deadline_seconds: float | None = None,
        *,
        read_only: bool = False,
        max_rows: int | None = None,
        db_type: str | None = None,
    ) -> CustomQueryResult:
        """Como :meth:`execute_custom_many`, pero devuelve también los nombres de columna (5.0.0, G42).

        Con ``read_only`` y ``deadline_seconds``, en PostgreSQL (asyncpg y psycopg), MySQL y MariaDB el plazo también
        corta la consulta en el servidor (``server_timeout_statements``; D8-4 y 8.1.0).

        Raises:
            QueryTimeoutError: Si se supera ``deadline_seconds`` (en el cliente o, en PostgreSQL, MySQL y MariaDB, en el
                servidor).
            DatabaseOperationError: Si falla la ejecución (el error original queda en ``__cause__``).
            ValueError: Si ``max_rows`` no es un entero ≥ 1, o ``read_only`` sin ``db_type`` válido.
        """
        columns: list[str] = []
        result = await self._execute_custom(
            sql=sql,
            params=params,
            deadline_seconds=deadline_seconds,
            expect_one=False,
            read_only=read_only,
            max_rows=max_rows,
            db_type=db_type,
            columns=columns,
            server_timeout=True,
        )
        return CustomQueryResult(columns=tuple(columns), rows=self.result_normalizer.normalize_many(result))
