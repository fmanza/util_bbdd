"""Ejecutor de queries sync."""

import logging
import threading
import time

from collections.abc import Callable
from contextlib import nullcontext, suppress
from typing import Any, cast

from .._core.exceptions import (
    DatabaseOperationError,
    QueryNotFoundError,
    QueryTimeoutError,
    QueryValidationError,
)
from ..query.registry import QueryRegistry
from ..query.resolver import QueryResolver
from ..results import CustomQueryResult, ResultNormalizer, RowOrNone, Rows
from ._oracle_numbers import prepare_query_cursor
from ._placeholders import PYFORMAT_LITERAL_PERCENT, to_pyformat
from ._read_only import (
    is_server_timeout,
    read_only_statements,
    require_query,
    server_timeout_restore,
    server_timeout_statements,
    single_statement,
    validate_max_rows,
)
from ._shared import OPENED_WARNING, UNCONFIRMED_WARNING, QueryExecutorSharedMixin
from ._transaction import (
    PENDING_CHANGES_CODE,
    CallTransaction,
    is_sqlserver,
    level_sql,
    read_level,
    reject_pending_changes,
)


class SyncQueryExecutor(QueryExecutorSharedMixin):
    """Ejecuta queries SQL de forma sincrónica.

    ``connection_turn`` (10.8.0): cerrojo reentrante de una conexión que comparten todas las llamadas (``use_pool=False``).
    Cada llamada lo tiene hasta terminar, y la espera cuenta en su ``timeout``. ``None``: cada llamada tiene su conexión.
    """

    def __init__(
        self,
        connection_provider: Callable[[], Any],
        connection_releaser: Callable[[Any], None],
        registry: QueryRegistry | None = None,
        resolver: QueryResolver | None = None,
        *,
        pooled: bool = False,
        connection_turn: threading.RLock | None = None,
    ) -> None:
        """``pooled``: cada llamada recibe una conexión solo para ella (11.0.0, :class:`CallTransaction`)."""
        self.pooled: bool = pooled
        self.logger: logging.Logger = logging.getLogger(__name__)
        self.connection_provider = connection_provider
        self.connection_releaser = connection_releaser
        self.registry: QueryRegistry = registry or QueryRegistry()
        self.resolver: QueryResolver = resolver or QueryResolver(self.registry)
        self._bound_resolvers: dict[str, QueryResolver] = {}
        self.result_normalizer = ResultNormalizer()
        self._connection_turn = connection_turn

    def _take_turn(self, deadline: float | None, message: str) -> None:
        """Espera a que otro hilo termine con la conexión única, como mucho hasta ``deadline``."""
        if self._connection_turn is None:
            return
        limit = -1.0 if deadline is None else min(max(deadline - time.monotonic(), 0.0), threading.TIMEOUT_MAX)
        if not self._connection_turn.acquire(timeout=limit):
            raise QueryTimeoutError(message)

    @staticmethod
    def _build_deadline(timeout: float | None) -> float | None:
        if timeout is None:
            return None
        return time.monotonic() + timeout

    @staticmethod
    def _raise_if_timed_out(deadline: float | None, message: str) -> None:
        if deadline is None:
            return
        if time.monotonic() >= deadline:
            raise QueryTimeoutError(message)

    @staticmethod
    def _decode_binary_value(value: Any) -> Any:
        """Decodifica valores binarios de MariaDB con fallback multi-codec."""
        if isinstance(value, tuple):
            return tuple(SyncQueryExecutor._decode_binary_value(item) for item in value)
        if isinstance(value, list):
            return [SyncQueryExecutor._decode_binary_value(item) for item in value]
        if isinstance(value, (bytes, bytearray, memoryview)):
            return SyncQueryExecutor._safe_decode_bytes(bytes(value))
        return value

    @staticmethod
    def _safe_decode_bytes(raw: bytes) -> str | bytes:
        """Decodifica bytes binarios de MariaDB sin forzar conversiones ambiguas.

        Estrategia:
        1. `utf-8` para datos correctamente codificados.
        2. `cp1252` para el caso legacy más habitual en MariaDB/Windows.
        3. `HEX` como preservación literal cuando no se puede inferir un texto fiable.

        No se usa `latin-1`/`iso-8859-1` porque decodifican cualquier secuencia de bytes
        y convierten errores de encoding en texto potencialmente corrupto.
        """
        if not raw:
            return ""

        decoders: list[str] = ["utf-8", "cp1252"]

        for codec in decoders:
            try:
                return raw.decode(codec)
            except UnicodeDecodeError, LookupError:
                continue

        return f"0x{raw.hex().upper()}"

    def _materialize_lob_value(self, value: Any) -> Any:
        """Materializa LOB/CLOB/BLOB mientras la conexión sigue abierta.

        Mismo recorrido que ``AsyncQueryExecutor._materialize_lob_value`` (``QueryExecutorSharedMixin``): un resultado
        sin LOB se devuelve tal cual, sin copiar sus filas. Si un LOB no se puede leer, el error sigue: devolver ``""``
        lo haría pasar por vacío.
        """
        lobs: list[Any] = []
        self._collect_lobs(value, lobs)
        if not lobs:
            return value
        contents: dict[int, Any] = {}
        for lob in lobs:
            if id(lob) in contents:
                continue
            contents[id(lob)] = lob.read()
        return self._replace_lobs(value, contents)

    @staticmethod
    def _is_mariadb_connection(conn: Any) -> bool:
        module_name: str = str(type(conn).__module__).lower()
        return "mariadb" in module_name

    @staticmethod
    def _iter_exception_chain(err: BaseException) -> list[BaseException]:
        """Obtiene la cadena de errores enlazados sin bucles."""
        chain: list[BaseException] = []
        seen: set[int] = set()
        current: BaseException | None = err
        while current is not None and id(current) not in seen:
            seen.add(id(current))
            chain.append(current)
            next_error = current.__cause__ if current.__cause__ is not None else current.__context__
            current = next_error
        return chain

    @staticmethod
    def _is_decode_error(err: BaseException) -> bool:
        for item in SyncQueryExecutor._iter_exception_chain(err):
            if isinstance(item, UnicodeDecodeError):
                return True
            message = str(item).lower()
            if "codec can't decode" in message:
                return True
            # mariadb C-extension raises SystemError via fetchrows (called by fetchall)
            # when charset data cannot be decoded, without chaining a UnicodeDecodeError
            if "returned a result with an exception set" in message:
                return True
        return False

    def _retry_fetch_with_binary_cursor(
        self,
        *,
        conn: Any,
        sql: str,
        params: dict[str, Any],
        expect_one: bool,
        deadline: float | None,
        timeout_msg: str,
        max_rows: int | None = None,
    ) -> RowOrNone | Rows:
        binary_cursor = None
        saved_charset: str | None = None
        try:
            self._raise_if_timed_out(deadline, timeout_msg)
            # conn.character_set setter is client-side only and does NOT send SET NAMES
            # to the server; use explicit SQL so character_set_results='binary' is set
            # server-side, making the C-ext return raw bytes instead of decoding as utf-8
            try:
                saved_charset = str(getattr(conn, "character_set", "utf8mb4"))
                set_cursor = conn.cursor()
                set_cursor.execute("SET NAMES 'binary'")
                set_cursor.close()
            except Exception:
                saved_charset = None
            binary_cursor = conn.cursor()

            if params:
                binary_cursor.execute(sql, params)
            else:
                binary_cursor.execute(sql)

            self._raise_if_timed_out(deadline, timeout_msg)

            if expect_one:
                fetched = binary_cursor.fetchone()
                decoded = self._decode_binary_value(fetched)
                return self.result_normalizer.normalize_one(decoded)

            rows: list[Any] = []
            row = binary_cursor.fetchone()
            while row is not None:
                rows.append(row)
                if max_rows is not None and len(rows) >= max_rows:
                    break
                row = binary_cursor.fetchone()
            decoded = self._decode_binary_value(rows)
            return self.result_normalizer.normalize_many(decoded)
        finally:
            if binary_cursor and hasattr(binary_cursor, "close"):
                try:
                    binary_cursor.close()
                except Exception:
                    self.logger.debug("No se pudo cerrar cursor binario sync", exc_info=True)
            if saved_charset is not None:
                try:
                    restore_cursor = conn.cursor()
                    restore_cursor.execute(f"SET NAMES '{saved_charset}'")
                    restore_cursor.close()
                except Exception:
                    # La conexión sigue con SET NAMES 'binary': lo que se lea después con ella puede llegar mal
                    # decodificado. Se avisa en lugar de callar el fallo.
                    self.logger.warning(
                        f"⚠️ No se pudo restaurar SET NAMES '{saved_charset}' tras la lectura binaria; "
                        "la conexión queda con el juego de caracteres 'binary'",
                        exc_info=True,
                    )

    def _fetch_with_decode_fallback(
        self,
        *,
        cursor: Any,
        conn: Any,
        sql: str,
        params: dict[str, Any],
        expect_one: bool,
        db_type: str,
        deadline: float | None,
        timeout_msg: str,
        max_rows: int | None = None,
        call: CallTransaction | None = None,
    ) -> RowOrNone | Rows:
        """Lee las filas; en MariaDB, si no se pueden decodificar, repite ``sql`` con un cursor binario.

        ``call``: transacción de la llamada, para no repetir una escritura. ``None`` si ``sql`` no puede escribir.
        """
        try:
            if expect_one:
                raw_one = cursor.fetchone()
                materialized_one = self._materialize_lob_value(raw_one)
                return self.result_normalizer.normalize_one(materialized_one)
            # G20 (v4.6.0): con max_rows, solo esas filas llegan a memoria (fetchmany).
            raw_many = cursor.fetchall() if max_rows is None else cursor.fetchmany(max_rows)
            materialized_many = self._materialize_lob_value(raw_many)
            return self.result_normalizer.normalize_many(materialized_many)
        except Exception as err:
            if db_type != "mariadb" and not self._is_mariadb_connection(conn):
                raise
            if not self._is_decode_error(err):
                raise
            if call is not None and not call.undo_to_repeat(conn, sql):
                raise DatabaseOperationError(
                    "las filas que devuelve la sentencia no se pueden decodificar. Ya se ha ejecutado, y repetirla para "
                    "leerlas escribiría dos veces: comprueba sus cambios antes de volver a lanzarla",
                    "FETCH",
                    db_type="mariadb",
                ) from err
            self.logger.warning(
                "Error de decodificación en fetch para MariaDB. Activando ruta de seguridad con cursor binario."
            )
            return self._retry_fetch_with_binary_cursor(
                conn=conn,
                sql=sql,
                params=params,
                expect_one=expect_one,
                deadline=deadline,
                timeout_msg=timeout_msg,
                max_rows=max_rows,
            )

    @staticmethod
    def _normalize_sql_for_db(sql: str, db_type: str, params: dict[str, Any] | None = None) -> str:
        """Escapa los ``%`` literales del SQL final cuando el driver va a formatearlo con ``%``.

        MySQL (PyMySQL) solo formatea con ``%`` cuando recibe parámetros: sin ellos el SQL llega tal cual y escapar
        rompería los ``%`` literales (``LIKE 'a%'``); con ellos se escapan los ``%`` que no son marcadores. El driver
        ``mariadb`` reconoce sus marcadores sin formatear: el SQL va siempre tal cual (en async, MariaDB usa aiomysql).
        """
        if db_type == "mysql" and params and SyncQueryExecutor._sql_uses_bind_params(sql, params, db_type):
            return PYFORMAT_LITERAL_PERCENT.sub("%%", sql)
        return sql

    @staticmethod
    def _execute_sql_with_optional_params(cursor: Any, sql: str, params: dict[str, Any] | None) -> None:
        if params:
            cursor.execute(sql, params)
            return
        cursor.execute(sql)

    @staticmethod
    def _calculate_result_rows(result: RowOrNone | Rows, expect_one: bool) -> int:
        if expect_one:
            return 1 if result is not None else 0
        return len(cast(Rows, result))

    def _cleanup_cursor_and_connection(self, cursor: Any, conn: Any) -> None:
        """Cierra el cursor, devuelve la conexión y deja el turno a otro hilo."""
        try:
            if cursor and hasattr(cursor, "close"):
                try:
                    cursor.close()
                except Exception:
                    self.logger.debug("No se pudo cerrar cursor sync", exc_info=True)
            if conn:
                self.connection_releaser(conn)
        finally:
            if self._connection_turn is not None:
                self._connection_turn.release()

    def _execute_resolved(
        self,
        query_name: str,
        db_type: str,
        params: dict[str, Any],
        timeout: float | None,
        expect_one: bool,
    ) -> RowOrNone | Rows:
        conn = None
        cursor = None
        call = CallTransaction()
        start_time: float = time.perf_counter()  # monotónico (T1)
        timeout_msg: str = f"Query execution exceeded timeout: {query_name}"
        deadline = self._build_deadline(timeout)
        self._take_turn(deadline, timeout_msg)

        try:
            self._raise_if_timed_out(deadline, timeout_msg)
            resolved = self._get_bound_resolver(db_type).resolve(query_name=query_name, params=params)
            self._raise_if_timed_out(deadline, timeout_msg)

            conn = self.connection_provider()
            self._raise_if_timed_out(deadline, timeout_msg)

            execute_params = self._resolve_execute_params(resolved.final_sql, params, db_type)
            final_sql: str = to_pyformat(conn, resolved.final_sql, execute_params)
            if final_sql == resolved.final_sql:  # si no, ya lleva escapados los ``%`` literales
                final_sql = self._normalize_sql_for_db(final_sql, db_type, execute_params)
            call = CallTransaction.start(conn, final_sql, pooled=self.pooled)
            cursor = conn.cursor()
            prepare_query_cursor(conn, cursor)
            self._execute_sql_with_optional_params(cursor, final_sql, execute_params)
            self._raise_if_timed_out(deadline, timeout_msg)

            result: RowOrNone | Rows
            if self._returned_no_rows(cursor):
                result = None if expect_one else []
            else:
                result = self._fetch_with_decode_fallback(
                    cursor=cursor,
                    conn=conn,
                    sql=final_sql,
                    params=execute_params or {},
                    expect_one=expect_one,
                    db_type=db_type,
                    deadline=deadline,
                    timeout_msg=timeout_msg,
                    call=call,
                )
            result_rows = self._calculate_result_rows(result, expect_one)
            self._raise_if_timed_out(deadline, timeout_msg)
            if call.has_more_results(cursor):
                while cursor.nextset():
                    self._raise_if_timed_out(deadline, timeout_msg)
                self._raise_if_timed_out(deadline, timeout_msg)
            self._commit_own(call, conn, cursor)

            elapsed_ms: float = (time.perf_counter() - start_time) * 1000
            self.logger.debug(
                f"✅ Query executed: query_name={query_name}, db_type={db_type}, "
                f"elapsed_ms={elapsed_ms:.2f}, result_rows={result_rows}"
            )
            return result

        except TimeoutError as err:
            raise QueryTimeoutError(timeout_msg) from err
        except QueryNotFoundError, QueryValidationError, QueryTimeoutError:
            raise
        except Exception as err:
            msg = f"Error executing query {query_name}: {self._describe(call, err)}"
            self.logger.error(msg, exc_info=True)
            raise DatabaseOperationError(msg, "SELECT", db_type=db_type) from err
        finally:
            try:
                self._rollback_own(call, conn, cursor)
            finally:  # también con Ctrl-C: si no, la conexión y el turno no se devolverían
                self._cleanup_cursor_and_connection(None if call.cursor_closed else cursor, conn)

    def _execute_custom(
        self,
        sql: str,
        params: dict[str, Any] | None,
        timeout: float | None,
        expect_one: bool,
        *,
        read_only: bool = False,
        max_rows: int | None = None,
        db_type: str | None = None,
        columns: list[str] | None = None,
        server_timeout: bool = False,
    ) -> RowOrNone | Rows:
        """Ejecuta ``sql``; con ``columns``, añade ahí los nombres de columna del cursor (``execute_custom_result``).

        ``server_timeout`` (5.0.0): con ``read_only``, ``timeout`` también es el plazo del servidor
        (``server_timeout_statements``), y su cancelación se lanza como ``QueryTimeoutError``.
        """
        conn = None
        cursor = None
        start_time: float = time.perf_counter()  # monotónico (T1)
        timeout_msg = "Custom query execution exceeded timeout"
        deadline: float | None = self._build_deadline(timeout)
        validate_max_rows(max_rows)
        prelude, epilogue = read_only_statements(db_type) if read_only else ((), ())
        if read_only:
            require_query(db_type, sql)
        if read_only and server_timeout:
            prelude += server_timeout_statements(db_type, timeout)
            epilogue += server_timeout_restore(db_type, timeout)
        started = False
        call = CallTransaction()
        self._take_turn(deadline, timeout_msg)

        try:
            self._raise_if_timed_out(deadline, timeout_msg)
            conn = self.connection_provider()
            self._raise_if_timed_out(deadline, timeout_msg)

            if read_only:
                reject_pending_changes(conn)
                started = True
                self._start_read_only(conn, prelude)
            else:
                call = CallTransaction.start(conn, sql, pooled=self.pooled)
            driver_sql = to_pyformat(conn, sql, params)
            cursor = conn.cursor()
            prepare_query_cursor(conn, cursor)
            with single_statement(conn) if read_only else nullcontext():
                self._execute_sql_with_optional_params(cursor, driver_sql, params)
            self._raise_if_timed_out(deadline, timeout_msg)
            if columns is not None:
                columns.extend(str(item[0]) for item in cursor.description or ())

            result: RowOrNone | Rows
            if self._returned_no_rows(cursor):
                result = None if expect_one else []
            else:
                db_type_hint: str = "mariadb" if self._is_mariadb_connection(conn) else "unknown"
                result = self._fetch_with_decode_fallback(
                    cursor=cursor,
                    conn=conn,
                    sql=driver_sql,
                    params=params or {},
                    expect_one=expect_one,
                    db_type=db_type_hint,
                    deadline=deadline,
                    timeout_msg=timeout_msg,
                    max_rows=max_rows,
                    call=None if read_only else call,  # con ``read_only`` no puede escribir
                )
            result_rows: int = self._calculate_result_rows(result, expect_one)
            self._raise_if_timed_out(deadline, timeout_msg)
            if call.has_more_results(cursor):
                while cursor.nextset():
                    self._raise_if_timed_out(deadline, timeout_msg)
                self._raise_if_timed_out(deadline, timeout_msg)
            self._commit_own(call, conn, cursor)

            elapsed_ms: float = (time.perf_counter() - start_time) * 1000
            self.logger.debug(f"✅ Custom query executed: elapsed_ms={elapsed_ms:.2f}, result_rows={result_rows}")
            return result

        except TimeoutError as err:
            raise QueryTimeoutError(timeout_msg) from err
        except QueryTimeoutError:
            raise
        except Exception as err:
            if getattr(err, "code", None) == PENDING_CHANGES_CODE:
                raise
            if server_timeout and is_server_timeout(err):
                raise QueryTimeoutError(timeout_msg) from err
            msg = f"Error executing custom query: {self._describe(call, err)}"
            self.logger.error(msg, exc_info=True)
            raise DatabaseOperationError(msg, "CUSTOM", db_type="unknown") from err
        finally:
            try:
                if started:  # si no llegó a empezar, un rollback se llevaría los cambios del usuario
                    self._end_read_only(conn, epilogue)
                self._rollback_own(call, conn, cursor)
            finally:
                self._cleanup_cursor_and_connection(None if call.cursor_closed else cursor, conn)

    def _commit_own(self, call: CallTransaction, conn: Any, cursor: Any) -> None:
        """Confirma la transacción que ha abierto la llamada. El plazo ya no cuenta: a medias no se sabría si guardó.

        Antes cierra el cursor: SQLite no confirma con un ``INSERT … RETURNING`` a medio leer (``max_rows``).
        """
        if call.loses_changes(conn):
            self.logger.warning(OPENED_WARNING if call.opened else UNCONFIRMED_WARNING)
        if not call.owned:
            return
        call.committing = True
        if call.pending(conn):
            cursor.close()
            call.cursor_closed = True
            level = self._transaction_level(conn, call.root) if call.asks_level else 1
            if level > 1:  # el texto dejó abierta la suya: no se confirma por él, y ``_rollback_own`` la deshace
                if call.may_write:
                    self.logger.warning(OPENED_WARNING)
                call.committing = False
                return
            if level == 0:  # ya la cerró el texto: ``commit()`` fallaría en pymssql, y ``rollback()`` abre la siguiente
                conn.rollback()
            else:
                conn.commit()
        call.owned = False

    @staticmethod
    def _transaction_level(conn: Any, root: str) -> int:
        cursor = conn.cursor()
        try:
            cursor.execute(level_sql(root))
            return read_level(cursor.fetchone() if cursor.description else None)
        finally:
            cursor.close()

    def _rollback_own(self, call: CallTransaction, conn: Any, cursor: Any) -> None:
        """Deshace la transacción que ha abierto la llamada si no se ha llegado a confirmar."""
        if not call.owned:
            return
        call.owned = False
        if cursor is not None and call.root == "mariadb":  # no admite otra orden con resultados sin leer
            with suppress(Exception):  # el error de la llamada ya se conoce
                while cursor.nextset():
                    pass
        broken = call.committing
        try:
            conn.rollback()
        except Exception:
            self.logger.warning("No se pudo deshacer la transacción de una consulta que ha fallado", exc_info=True)
            broken = True
        if broken:
            self._close_broken(conn)

    def _close_broken(self, conn: Any) -> None:
        """Cierra una conexión del pool de SQL Server en la que ha fallado un ``commit()`` o un ``rollback()``.

        Tras un corte, pyodbc y mssql_python solo fallan en el primero: el ``rollback()`` con el que el pool comprueba lo
        que le devuelven iría bien y volvería a prestar una conexión muerta. Cerrada, falla y el pool la sustituye.
        """
        if self.pooled and is_sqlserver(conn):
            with suppress(Exception):
                conn.close()

    def _start_read_only(self, conn: Any, prelude: tuple[str, ...]) -> None:
        """Cierra la transacción abierta y pone la siguiente (o la sesión) en solo lectura (G19)."""
        self._rollback_quietly(conn)
        cursor = conn.cursor()
        try:
            for statement in prelude:
                cursor.execute(statement)
        finally:
            cursor.close()

    def _end_read_only(self, conn: Any, epilogue: tuple[str, ...]) -> None:
        """``rollback()`` siempre (nada queda confirmado) y quita las marcas de sesión.

        Un fallo aquí no se propaga, pero la conexión no puede volver al pool en solo lectura: rechazaría las escrituras
        de quien la recibiera. ``invalidate()`` (pool de MySQL, SQLAlchemy) la sustituye; el de MariaDB ya limpia la
        sesión al devolverla.
        """
        self._rollback_quietly(conn)
        try:
            cursor = conn.cursor()
            try:
                for statement in epilogue:
                    cursor.execute(statement)
            finally:
                cursor.close()
        except Exception:
            self.logger.warning("No se pudo restaurar la sesión tras una consulta read_only", exc_info=True)
            invalidate = getattr(conn, "invalidate", None)
            if callable(invalidate):
                invalidate()

    def _rollback_quietly(self, conn: Any) -> None:
        """``conn.rollback()``; con autocommit (JDBC de HSQLDB) el driver puede rechazarlo, y no hay nada que deshacer."""
        try:
            conn.rollback()
        except Exception:
            self.logger.debug("rollback() no aplicable en esta conexión", exc_info=True)
            self._close_broken(conn)

    def execute_query_many(
        self,
        query_name: str,
        db_type: str,
        params: dict[str, Any],
        timeout: float | None = None,
    ) -> Rows:
        """Resuelve ``query_name`` para ``db_type`` con ``params``, la ejecuta y devuelve todas las filas.

        Raises:
            QueryNotFoundError: Si la consulta no existe para el motor.
            QueryValidationError: Si los parámetros no superan la validación del motor.
            QueryTimeoutError: Si se supera ``timeout`` (segundos).
            DatabaseOperationError: Si falla la ejecución (el error original queda en ``__cause__``).
        """
        result = self._execute_resolved(
            query_name=query_name,
            db_type=db_type,
            params=params,
            timeout=timeout,
            expect_one=False,
        )
        return self.result_normalizer.normalize_many(result)

    def execute_query_one(
        self,
        query_name: str,
        db_type: str,
        params: dict[str, Any],
        timeout: float | None = None,
    ) -> RowOrNone:
        """Como :meth:`execute_query_many`, pero devuelve la primera fila o ``None``."""
        result = self._execute_resolved(
            query_name=query_name,
            db_type=db_type,
            params=params,
            timeout=timeout,
            expect_one=True,
        )
        return self.result_normalizer.normalize_one(result)

    def execute_custom_many(
        self,
        sql: str,
        params: dict[str, Any] | None = None,
        timeout: float | None = None,
        *,
        read_only: bool = False,
        max_rows: int | None = None,
        db_type: str | None = None,
    ) -> Rows:
        """Ejecuta ``sql`` (parámetros ``:nombre``) y devuelve todas las filas.

        Args:
            sql: Consulta.
            params: Parámetros de *bind*.
            timeout: Segundos máximos.
            read_only: Ejecuta en una transacción de solo lectura del motor que termina siempre en ``rollback``
                (``executors._read_only``; v4.6.0, G19). Necesita ``db_type``.
            max_rows: Como mucho estas filas (``fetchmany``; v4.6.0, G20).
            db_type: Motor de la conexión (lo pasa el manager).

        Raises:
            QueryTimeoutError: Si se supera ``timeout`` (segundos).
            DatabaseOperationError: Si falla la ejecución (el error original queda en ``__cause__``).
            ValueError: Si ``max_rows`` no es un entero ≥ 1, o ``read_only`` sin ``db_type`` válido.
        """
        result = self._execute_custom(
            sql=sql,
            params=params,
            timeout=timeout,
            expect_one=False,
            read_only=read_only,
            max_rows=max_rows,
            db_type=db_type,
        )
        return self.result_normalizer.normalize_many(result)

    def execute_custom_one(
        self,
        sql: str,
        params: dict[str, Any] | None = None,
        timeout: float | None = None,
        *,
        read_only: bool = False,
        db_type: str | None = None,
    ) -> RowOrNone:
        """Como :meth:`execute_custom_many`, pero devuelve la primera fila o ``None``."""
        result = self._execute_custom(
            sql=sql,
            params=params,
            timeout=timeout,
            expect_one=True,
            read_only=read_only,
            db_type=db_type,
        )
        return self.result_normalizer.normalize_one(result)

    def execute_custom_result(
        self,
        sql: str,
        params: dict[str, Any] | None = None,
        timeout: float | None = None,
        *,
        read_only: bool = False,
        max_rows: int | None = None,
        db_type: str | None = None,
    ) -> CustomQueryResult:
        """Como :meth:`execute_custom_many`, pero devuelve también los nombres de columna (5.0.0, G42).

        Con ``read_only`` y ``timeout``, en PostgreSQL, MySQL y MariaDB el plazo también corta la consulta en el
        servidor (``server_timeout_statements``; D8-4 y 8.1.0).

        Raises:
            QueryTimeoutError: Si se supera ``timeout`` (en el cliente o, en PostgreSQL, MySQL y MariaDB, en el
                servidor).
            DatabaseOperationError: Si falla la ejecución (el error original queda en ``__cause__``).
            ValueError: Si ``max_rows`` no es un entero ≥ 1, o ``read_only`` sin ``db_type`` válido.
        """
        columns: list[str] = []
        result = self._execute_custom(
            sql=sql,
            params=params,
            timeout=timeout,
            expect_one=False,
            read_only=read_only,
            max_rows=max_rows,
            db_type=db_type,
            columns=columns,
            server_timeout=True,
        )
        return CustomQueryResult(columns=tuple(columns), rows=self.result_normalizer.normalize_many(result))
