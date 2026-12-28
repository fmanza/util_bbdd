"""Estrategias INSERT por motor y driver, y su resolución (``InsertStrategyResolver``).

Separado de ``batch`` (R10b del refactor de reutilización 2026-09-26) sin cambios de comportamiento.
"""

from __future__ import annotations

import datetime
import decimal
import threading
import uuid

from collections.abc import Callable, Mapping, Sequence
from typing import Any, ClassVar, Literal, Protocol

from sqlalchemy import (
    Insert,
    Table,
    types as sqltypes,
)
from sqlalchemy.dialects.oracle import types as oracle_types

from util_bbdd._core.exceptions import InvalidArgumentError

from ...metadata.column_types import pg_type_oids
from .._support import oracle_batch_errors
from .._support.dialect import MYSQL_FAMILY
from .._support.sql_helpers import SqlColumns
from .._support.sql_quoting import text_with_params
from ._driver_quirks import _MYSQL_MAX_STATEMENT_PARAMS, _begin_if_needed, _wrap_driver_error
from .mssql_datetime import legacy_datetimes_as_driver
from .mssql_insert import MSSQLOpenJsonInsertStrategy


class InsertExecutionStrategyProtocol(Protocol):
    """Contrato para ejecutar INSERT de un batch."""

    def execute(
        self,
        *,
        connection: Any,
        stmt: Any,
        records: Sequence[Mapping[str, Any]],
    ) -> None:
        """Ejecuta inserción de un batch."""


class DefaultInsertStrategy:
    """INSERT por defecto: SQLAlchemy executemany (todos los motores).

    En SQL Server prepara las fechas según el driver (:func:`legacy_datetimes_as_driver`), como la vía de respaldo de
    OPENJSON: con ``insert_via_openjson=False``, pymssql truncaba los microsegundos (B-1, 9.5.0).
    """

    def execute(
        self,
        *,
        connection: Any,
        stmt: Any,
        records: Sequence[Mapping[str, Any]],
    ) -> None:
        table = stmt.table if isinstance(stmt, Insert) else None
        if isinstance(table, Table):
            records = legacy_datetimes_as_driver(table, records, connection.dialect)
        connection.execute(stmt, list(records))


class _RawInsertStrategy:
    """Base de las estrategias INSERT que escriben por el driver o con SQL propio (Template Method).

    ``execute`` resuelve lo común: lote vacío, *fallback* a ``connection.execute(stmt, records)`` cuando ``stmt`` no es
    un ``Insert`` (``Update`` en ``bulk_update_from_df``, cuyos registros llevan además alias ``pk_<col>`` para el WHERE,
    o ``TextClause`` en la ruta ``override_identity``) y las columnas citadas. Cada subclase implementa :meth:`_insert` o,
    si envía tuplas al driver, :meth:`_insert_rows` (y entonces admite bloques por columnas, ``supports_columns``).
    """

    #: ``True`` si la estrategia admite :meth:`execute_columns` (implementa :meth:`_insert_rows`).
    supports_columns: ClassVar[bool] = False

    def execute(
        self,
        *,
        connection: Any,
        stmt: Any,
        records: Sequence[Mapping[str, Any]],
    ) -> None:
        if not records:
            return
        if not isinstance(stmt, Insert):
            connection.execute(stmt, list(records))
            return
        cols: list[str] = list(records[0].keys())
        preparer = connection.dialect.identifier_preparer
        self._insert(
            connection=connection,
            stmt=stmt,
            records=records,
            cols=cols,
            quoted_table=preparer.format_table(stmt.table),
            quoted_cols=", ".join(preparer.quote(c) for c in cols),
        )

    def execute_columns(self, *, connection: Any, stmt: Insert, block: SqlColumns) -> None:
        """Inserta un bloque por columnas: las tuplas salen de ``zip(*columnas)``, sin un ``dict`` por fila (B-03)."""
        if not len(block):
            return
        cols: list[str] = list(block.keys())
        columns: list[list[Any]] = [block.column(c) or [] for c in cols]
        preparer = connection.dialect.identifier_preparer
        self._insert_rows(
            connection=connection,
            rows=list(zip(*columns, strict=True)),
            quoted_table=preparer.format_table(stmt.table),
            quoted_cols=", ".join(preparer.quote(c) for c in cols),
        )

    def _insert(
        self,
        *,
        connection: Any,
        # S1172: el hook por defecto no usa ``stmt``, pero es contrato del hook (lo usa el fallback de PostgreSQL).
        stmt: Insert,  # NOSONAR
        records: Sequence[Mapping[str, Any]],
        cols: list[str],
        quoted_table: str,
        quoted_cols: str,
    ) -> None:
        """Inserta ``records`` (no vacío) en la tabla de ``stmt``. Por defecto, como tuplas con :meth:`_insert_rows`."""
        self._insert_rows(
            connection=connection,
            rows=[tuple(r[c] for c in cols) for r in records],
            quoted_table=quoted_table,
            quoted_cols=quoted_cols,
        )

    def _insert_rows(
        self, *, connection: Any, rows: list[tuple[Any, ...]], quoted_table: str, quoted_cols: str
    ) -> None:
        """Inserta ``rows`` (tuplas en el orden de ``quoted_cols``; no vacío) en ``quoted_table``."""
        raise NotImplementedError


class PostgreSQLExecuteValuesStrategy(_RawInsertStrategy):
    """INSERT para PostgreSQL/psycopg2 vía execute_values.

    Genera un único ``INSERT INTO t (...) VALUES (%s,...), (%s,...), ...`` por
    batch en lugar de N sentencias individuales: 1 round-trip por chunk en vez
    de N, con ganancia típica de 3–5× respecto a executemany.

    Solo aplica al driver legacy ``psycopg2``. Para ``psycopg`` (psycopg3, el
    driver por defecto de la librería) se usa :class:`PostgresCopyStrategy`.

    Fallback a :class:`DefaultInsertStrategy` cuando:
    - ``stmt`` no es un ``Insert`` (p.ej. ``Update`` en ``bulk_update_from_df``, o
      ``TextClause`` en la ruta ``override_identity``).
    - psycopg2 no está disponible en el entorno.
    """

    supports_columns: ClassVar[bool] = True

    def _insert(
        self,
        *,
        connection: Any,
        stmt: Insert,
        records: Sequence[Mapping[str, Any]],
        cols: list[str],
        quoted_table: str,
        quoted_cols: str,
    ) -> None:
        try:
            # unused-ignore: el ignore solo se usa si psycopg2 está instalado (sin stubs); si no, mypy lo da por sobrante.
            import psycopg2.extras  # type: ignore[import-untyped, unused-ignore]  # noqa: F401
        except ImportError:
            connection.execute(stmt, list(records))
            return
        super()._insert(
            connection=connection,
            stmt=stmt,
            records=records,
            cols=cols,
            quoted_table=quoted_table,
            quoted_cols=quoted_cols,
        )

    def _insert_rows(
        self, *, connection: Any, rows: list[tuple[Any, ...]], quoted_table: str, quoted_cols: str
    ) -> None:
        from psycopg2.extras import execute_values as _pg_execute_values

        sql: str = f"INSERT INTO {quoted_table} ({quoted_cols}) VALUES %s"
        _begin_if_needed(connection)
        try:
            with connection.connection.cursor() as raw_cursor:
                _pg_execute_values(raw_cursor, sql, rows, page_size=len(rows))
        except connection.dialect.loaded_dbapi.Error as exc:
            raise _wrap_driver_error(connection, sql, exc) from exc


class PostgresCopyStrategy(_RawInsertStrategy):
    """INSERT para PostgreSQL/psycopg3 vía ``COPY ... FROM STDIN`` (``cursor.copy()``).

    Es la vía nativa más rápida de PostgreSQL: ``COPY`` salta el parseo SQL por
    fila y transmite los datos por STDIN (sin staging a disco), con ganancias de
    1 orden de magnitud sobre ``executemany`` en cargas de gran volumen.

    psycopg3 adapta automáticamente cada valor Python (``int``, ``float``, ``str``,
    ``datetime``, ``bytes``, ``None`` → NULL, JSON como texto) al formato COPY, por
    lo que se reutilizan los registros ya normalizados por ``normalize_records_for_sql``.

    Fallback a ejecución estándar (``connection.execute``) cuando ``stmt`` no es un
    ``Insert`` (p.ej. ``Update`` en ``bulk_update_from_df``, o ``TextClause`` en la
    ruta ``override_identity`` / ``OVERRIDING SYSTEM VALUE``), que no es expresable
    con COPY.

    Con ``copy_format="auto"`` (L2.4 de la ola 15, ``ExecutionOptions.pg_copy_format``), un bloque va en formato
    binario (``FORMAT BINARY`` con los OID de la tabla) si todas sus columnas y valores lo admiten sin cambiar nada
    (:meth:`_binary_oids`); si no, en texto. El binario se ahorra el formateo de cada valor a texto en Python.
    """

    supports_columns: ClassVar[bool] = True

    #: OID del tipo de PostgreSQL → tipos de Python que el formato binario convierte igual que el de texto (L2.4).
    _BINARY_SAFE: ClassVar[dict[int, frozenset[type]]] = {
        16: frozenset({bool}),  # bool
        20: frozenset({int}),  # int8
        21: frozenset({int}),  # int2
        23: frozenset({int}),  # int4
        700: frozenset({float, int}),  # float4
        701: frozenset({float, int}),  # float8
        1700: frozenset({decimal.Decimal}),  # numeric
        25: frozenset({str}),  # text
        1042: frozenset({str}),  # bpchar
        1043: frozenset({str}),  # varchar
        17: frozenset({bytes}),  # bytea
        1082: frozenset({datetime.date}),  # date
        1083: frozenset({datetime.time}),  # time
        1114: frozenset({datetime.datetime}),  # timestamp (sin zona)
        1184: frozenset({datetime.datetime}),  # timestamptz (con zona)
        2950: frozenset({uuid.UUID}),  # uuid
    }
    #: OID de la columna → OID con el que psycopg convierte el valor, si no tiene conversor binario para el primero.
    #: ``bpchar`` y ``text`` se envían igual; el servidor rellena con espacios y comprueba la longitud.
    _DUMP_AS: ClassVar[dict[int, int]] = {1042: 25}

    def __init__(self, copy_format: Literal["text", "auto"] = "text") -> None:
        if copy_format not in ("text", "auto"):
            raise InvalidArgumentError(
                f"pg_copy_format debe ser 'text' o 'auto', no {copy_format!r}",
                code="BULK_PG_COPY_FORMAT_INVALID",
                params={"value": copy_format},
            )
        self.copy_format = copy_format
        self._oids: dict[str, dict[str, int]] = {}
        self._lock = threading.Lock()

    def execute_columns(self, *, connection: Any, stmt: Insert, block: SqlColumns) -> None:
        if self.copy_format == "text" or not len(block):
            super().execute_columns(connection=connection, stmt=stmt, block=block)
            return
        cols: list[str] = list(block.keys())
        preparer = connection.dialect.identifier_preparer
        self._copy(
            connection=connection,
            columns=[block.column(c) or [] for c in cols],
            cols=cols,
            quoted_table=preparer.format_table(stmt.table),
            quoted_cols=", ".join(preparer.quote(c) for c in cols),
        )

    def _insert(
        self,
        *,
        connection: Any,
        stmt: Insert,  # NOSONAR
        records: Sequence[Mapping[str, Any]],
        cols: list[str],
        quoted_table: str,
        quoted_cols: str,
    ) -> None:
        if self.copy_format == "text":
            super()._insert(
                connection=connection,
                stmt=stmt,
                records=records,
                cols=cols,
                quoted_table=quoted_table,
                quoted_cols=quoted_cols,
            )
            return
        self._copy(
            connection=connection,
            columns=[[r[c] for r in records] for c in cols],
            cols=cols,
            quoted_table=quoted_table,
            quoted_cols=quoted_cols,
        )

    def _copy(
        self, *, connection: Any, columns: list[list[Any]], cols: list[str], quoted_table: str, quoted_cols: str
    ) -> None:
        """COPY binario si todas las columnas del bloque lo admiten sin cambiar ningún valor; si no, de texto."""
        rows = list(zip(*columns, strict=True))
        oids = self._binary_oids(connection, quoted_table, cols, columns)
        if oids is None:
            self._insert_rows(connection=connection, rows=rows, quoted_table=quoted_table, quoted_cols=quoted_cols)
            return
        sql = f"COPY {quoted_table} ({quoted_cols}) FROM STDIN (FORMAT BINARY)"
        _begin_if_needed(connection)
        raw_cursor = connection.connection.cursor()
        try:
            with raw_cursor.copy(sql) as copy:
                copy.set_types(oids)
                for row in rows:
                    copy.write_row(row)
        except connection.dialect.loaded_dbapi.Error as exc:
            raise _wrap_driver_error(connection, sql, exc) from exc
        finally:
            raw_cursor.close()

    def _binary_oids(
        self, connection: Any, quoted_table: str, cols: list[str], columns: list[list[Any]]
    ) -> list[int] | None:
        """OID con el que convertir cada columna en binario; ``None`` si alguna columna o valor no lo admite.

        Solo los tipos de :attr:`_BINARY_SAFE` y, en cada columna, solo valores del tipo Python exacto que convierte
        igual que el COPY de texto (``bool`` no vale como entero, ``float`` no vale como ``numeric``, una fecha con
        zona no vale en ``timestamp`` ni una sin zona en ``timestamptz``). JSON, arrays, intervalos, enumerados y
        dominios van siempre por texto.
        """
        by_name = self._table_oids(connection, quoted_table)
        oids: list[int] = []
        for name, values in zip(cols, columns, strict=True):
            oid = by_name.get(name)
            if oid is None:
                return None
            allowed = self._BINARY_SAFE.get(oid)
            if allowed is None:
                return None
            kinds = set(map(type, values))
            kinds.discard(type(None))
            if not kinds <= allowed:
                return None
            if oid in (1083, 1114) and any(v is not None and v.tzinfo is not None for v in values):
                return None
            if oid == 1184 and any(v is not None and v.tzinfo is None for v in values):
                return None
            oids.append(self._DUMP_AS.get(oid, oid))
        return oids

    def _table_oids(self, connection: Any, quoted_table: str) -> dict[str, int]:
        """``{columna: OID del tipo}`` de la tabla, leído una vez por estrategia (como la reflexión de ``BulkCrud``)."""
        cached = self._oids.get(quoted_table)
        if cached is not None:
            return cached
        oids = pg_type_oids(connection, quoted_table)
        with self._lock:
            self._oids[quoted_table] = oids
        return oids

    def _insert_rows(
        self, *, connection: Any, rows: list[tuple[Any, ...]], quoted_table: str, quoted_cols: str
    ) -> None:
        sql: str = f"COPY {quoted_table} ({quoted_cols}) FROM STDIN"
        _begin_if_needed(connection)
        raw_cursor = connection.connection.cursor()
        try:
            with raw_cursor.copy(sql) as copy:
                for row in rows:
                    copy.write_row(row)
        except connection.dialect.loaded_dbapi.Error as exc:
            raise _wrap_driver_error(connection, sql, exc) from exc
        finally:
            raw_cursor.close()


class MySQLMultiRowInsertStrategy(_RawInsertStrategy):
    """INSERT para MySQL/MariaDB vía sentencia multi-fila (``INSERT ... VALUES (...),(...)``).

    Construye una única sentencia parametrizada con varias filas por round-trip en
    lugar de N inserts individuales, evitando el coste de parseo por fila. Es la vía
    portable y segura (parametrizada, sin ficheros) frente a ``LOAD DATA INFILE``,
    que exige ``local_infile`` (riesgo de lectura de ficheros) y staging a disco.

    Las filas se sub-lotean en grupos de ``max_rows_per_statement`` para acotar el
    tamaño del paquete (``max_allowed_packet``): una sentencia demasiado grande con
    columnas TEXT/BLOB puede provocar ``Lost connection to server (2013)``.

    **Optimización**: Cachea templates SQL por (número de filas, tabla, columnas) para evitar
    reconstrucción en sub-lotes del mismo tamaño (típicamente todos excepto el último).

    Fallback a ejecución estándar cuando ``stmt`` no es un ``Insert`` (p.ej. ``Update``
    en ``bulk_update_from_df``, o ``TextClause`` en la ruta ``override_identity``).
    """

    def __init__(self, *, max_rows_per_statement: int = 1000) -> None:
        if max_rows_per_statement < 1:
            raise InvalidArgumentError(
                f"max_rows_per_statement debe ser ≥ 1, recibido: {max_rows_per_statement}",
                code="OPTION_NOT_POSITIVE_INT",
                params={"option": "max_rows_per_statement", "value": repr(max_rows_per_statement)},
            )
        self._max_rows: int = max_rows_per_statement
        # Caché: (num_rows, quoted_table, cols_tuple) → (template_sql_string, placeholder_pattern). La tabla forma parte
        # de la clave (P-22): sin ella, dos tablas con las mismas columnas compartían plantilla y las filas de la segunda
        # se insertaban en la primera.
        self._sql_template_cache: dict[tuple[int, str, tuple[str, ...]], tuple[str, str]] = {}

    def get_min_max_allowed_packet(self, avg_row_bytes: int = 2000) -> int:
        """Calcula el `max_allowed_packet` mínimo recomendado para esta estrategia.

        Estima el tamaño máximo de una sentencia INSERT multi-fila basado en:
        - Número máximo de filas por statement (max_rows_per_statement)
        - Bytes promedio por fila (datos + overhead SQL parametrizado)
        - Buffer de seguridad (50% extra para overhead de binding)

        Args:
            avg_row_bytes: Estimación de bytes promedio por fila en la sentencia SQL.
                          Default 2000 bytes (típico para columnas normales).

        Returns:
            Tamaño mínimo recomendado en bytes.
            Típicamente 64 MB (67108864) para max_rows_per_statement=1000.

        Examples:
            >>> strategy = MySQLMultiRowInsertStrategy(max_rows_per_statement=1000)
            >>> min_packet = strategy.get_min_max_allowed_packet()
            >>> print(min_packet)
            67108864  # 64 MB
        """
        # Estimación: max_rows × avg_row_bytes × 1.5 (overhead SQL + binding + parsing)
        estimated_size: int = int(self._max_rows * avg_row_bytes * 1.5)

        # Redondear a potencia de 2 más cercana (recomendación práctica)
        # Mínimo 32 MB, máximo 256 MB
        # Usar recomendación de 64 MB como estándar para bulk operations
        if estimated_size <= 16 * 1_048_576:
            return 64 * 1_048_576  # 64 MB (standard para bulk)
        elif estimated_size <= 64 * 1_048_576:
            return 64 * 1_048_576  # 64 MB
        elif estimated_size <= 128 * 1_048_576:
            return 128 * 1_048_576  # 128 MB
        else:
            return 256 * 1_048_576  # 256 MB (máximo seguro)

    def _build_sql_template(
        self,
        num_rows: int,
        cols: list[str],
        quoted_table: str,
        quoted_cols: str,
    ) -> str:
        """Construye template SQL para N filas, reutilizando caché si existe.

        Args:
            num_rows: Número de filas en el sub-lote.
            cols: Lista de nombres de columnas (sin comillas).
            quoted_table: Nombre de tabla con comillas.
            quoted_cols: Nombres de columnas con comillas, separados por `,`.

        Returns:
            SQL template como string (p.ej., "INSERT INTO t (a, b) VALUES (:p0_0, :p0_1), (:p1_0, :p1_1)")
        """
        cols_tuple: tuple[str, ...] = tuple(cols)
        cache_key: tuple[int, str, tuple[str, ...]] = (num_rows, quoted_table, cols_tuple)

        if cache_key in self._sql_template_cache:
            cached_sql, _pattern = self._sql_template_cache[cache_key]
            return cached_sql

        # Construir template: VALUES (:p0_0, :p0_1, ...), (:p1_0, :p1_1, ...), ...
        value_clauses: list[str] = []
        for row_index in range(num_rows):
            tokens: list[str] = []
            for col_index in range(len(cols)):
                bind_name: str = f"p{row_index}_{col_index}"
                tokens.append(f":{bind_name}")
            value_clauses.append(f"({', '.join(tokens)})")

        template_sql: str = f"INSERT INTO {quoted_table} ({quoted_cols}) VALUES {', '.join(value_clauses)}"
        # Guardar en caché
        self._sql_template_cache[cache_key] = (template_sql, "")
        return template_sql

    def _insert(
        self,
        *,
        connection: Any,
        stmt: Insert,
        records: Sequence[Mapping[str, Any]],
        cols: list[str],
        quoted_table: str,
        quoted_cols: str,
    ) -> None:
        # P-13: con el conector ``mariadb`` la sentencia es preparada y admite como máximo 65.535 parámetros
        # (1000 filas fallaban a partir de 66 columnas).
        rows_per_statement: int = max(1, min(self._max_rows, _MYSQL_MAX_STATEMENT_PARAMS // len(cols)))
        for start in range(0, len(records), rows_per_statement):
            sub_batch: Sequence[Mapping[str, Any]] = records[start : start + rows_per_statement]
            num_rows: int = len(sub_batch)

            # Obtener template (del caché si existe)
            template_sql: str = self._build_sql_template(num_rows, cols, quoted_table, quoted_cols)

            # Rellenar parámetros
            params: dict[str, Any] = {}
            for row_index, record in enumerate(sub_batch):
                for col_index, col in enumerate(cols):
                    bind_name: str = f"p{row_index}_{col_index}"
                    params[bind_name] = record[col]

            connection.execute(text_with_params(template_sql), params)


class MySQLDriverExecutemanyStrategy(_RawInsertStrategy):
    """INSERT para MySQL/MariaDB con el ``executemany`` nativo de PyMySQL (``exec_driver_sql``).

    PyMySQL reescribe ``executemany`` de un INSERT como sentencias multi-fila en el cliente, troceadas por debajo de
    ``max_allowed_packet``. P-02 (performance-audit de bulk, 2026-09-23): unas 2× más rápido que
    :class:`MySQLMultiRowInsertStrategy` en MySQL 8.4 y MariaDB 11.4, cuyo coste dominante era construir ``text()`` con
    miles de parámetros en Python.

    Solo se resuelve para PyMySQL. El conector ``mariadb`` (``mariadbconnector``) hace un envío masivo que exige el
    mismo tipo Python por columna en todas las filas, y ``normalize_sql_literal`` puede mezclarlos (``bytes`` y
    ``str`` en un BLOB, ``Decimal`` y ``float``): con él se mantiene la vía multi-fila.

    Los valores llegan al driver sin procesadores de tipo de SQLAlchemy, igual que en la vía multi-fila con
    ``text()``. Con ``insert(tabla)`` el tipo ``JSON`` reflejado en MySQL volvería a serializar el texto que ya produce
    ``normalize_sql_literal`` y guardaría ``None`` como el literal JSON ``null``.

    Fallback a ejecución estándar cuando ``stmt`` no es un ``Insert`` (p.ej. ``Update`` en ``bulk_update_from_df``, o
    ``TextClause`` en la ruta ``override_identity``).
    """

    supports_columns: ClassVar[bool] = True

    def _insert_rows(
        self, *, connection: Any, rows: list[tuple[Any, ...]], quoted_table: str, quoted_cols: str
    ) -> None:
        dialect = connection.dialect
        # Con paramstyle format/pyformat, identifier_preparer ya duplica los '%' de los identificadores.
        placeholder: str = "?" if dialect.paramstyle == "qmark" else "%s"
        sql: str = f"INSERT INTO {quoted_table} ({quoted_cols}) VALUES ({', '.join([placeholder] * len(rows[0]))})"
        connection.exec_driver_sql(sql, rows)


class OracleTuplesInsertStrategy(_RawInsertStrategy):
    """INSERT para Oracle con ``oracledb``: tuplas posicionales al ``executemany`` del driver (P-09, B-3 de la ola 16).

    Hoy Oracle usa :class:`DefaultInsertStrategy`: un ``dict`` por fila y el procesado de parámetros de SQLAlchemy. Esta
    estrategia arma las tuplas desde los bloques por columnas (``supports_columns``) y envía ``INSERT … VALUES (:1, …)``
    por el cursor del driver. INSERT de 1M filas en Oracle 23: −23 % con los mismos datos (sesión
    ``2026-12-20-p09-oracle-tuplas``).

    Para enviar lo mismo que SQLAlchemy, por columna aplica el ``bind_processor`` del tipo en el dialecto (p. ej.
    ``NUMBER(10,2)`` cuantiza un ``float`` a ``Decimal``) y fija en ``setinputsizes`` el tipo del driver que fijaría
    SQLAlchemy (``include_set_input_sizes`` del dialecto); el resto lo infiere el driver, como hoy.

    Va por la vía de hoy (``connection.execute(stmt, registros)``) el lote de una tabla con alguna columna fuera de
    :attr:`_SAFE_TYPES` (LOB, ``JSON``, intervalos, tipos desconocidos) o que no está en la tabla, y, como en el resto de
    estrategias, la sentencia que no es un ``Insert`` (``Update``, ``TextClause`` de ``override_identity``).

    Con ``RejectOptions(on_error="isolate")`` usa ``batcherrors`` cuando hay un colector activo
    (:func:`~util_bbdd.bulk._support.oracle_batch_errors.active_sink`): el listener de SQLAlchemy no ve lo que va por el
    cursor del driver (``supports_batch_errors``).
    """

    supports_columns: ClassVar[bool] = True
    #: Recoge los errores de fila con ``batcherrors`` cuando el aislador lo pide (``Isolator.run_columns``).
    supports_batch_errors: ClassVar[bool] = True

    #: Tipos cuyo valor se envía igual por el driver que por SQLAlchemy con su ``bind_processor`` y ``setinputsizes``.
    _SAFE_TYPES: ClassVar[tuple[type, ...]] = (
        sqltypes.Integer,
        sqltypes.Numeric,
        sqltypes.Float,
        sqltypes.String,
        sqltypes.DateTime,
        sqltypes.Date,
        sqltypes.Boolean,
        oracle_types.RAW,
        oracle_types.DATE,
    )
    #: Subtipos de los anteriores que van por la vía de hoy (LOB, ``JSON``, intervalos).
    _UNSAFE_TYPES: ClassVar[tuple[type, ...]] = (
        sqltypes.Text,
        sqltypes.LargeBinary,
        sqltypes.JSON,
        sqltypes.Interval,
        oracle_types.INTERVAL,
    )

    def execute_columns(self, *, connection: Any, stmt: Insert, block: SqlColumns) -> None:
        if not len(block):
            return
        cols: list[str] = list(block.keys())
        self._send(
            connection=connection,
            stmt=stmt,
            cols=cols,
            columns=[block.column(c) or [] for c in cols],
            records=lambda: [block[index] for index in range(len(block))],
        )

    def _insert(
        self,
        *,
        connection: Any,
        stmt: Insert,
        records: Sequence[Mapping[str, Any]],
        cols: list[str],
        quoted_table: str,  # NOSONAR: se recalcula en _send, igual que en execute_columns
        quoted_cols: str,  # NOSONAR
    ) -> None:
        self._send(
            connection=connection,
            stmt=stmt,
            cols=cols,
            columns=[[r[c] for r in records] for c in cols],
            records=lambda: list(records),
        )

    @classmethod
    def _is_safe(cls, column_type: Any) -> bool:
        return isinstance(column_type, cls._SAFE_TYPES) and not isinstance(column_type, cls._UNSAFE_TYPES)

    def _send(
        self,
        *,
        connection: Any,
        stmt: Insert,
        cols: list[str],
        columns: list[list[Any]],
        records: Callable[[], list[Mapping[str, Any]]],
    ) -> None:
        """Envía las columnas como tuplas por el driver; si alguna columna no es segura, por la vía de hoy."""
        table_columns = [stmt.table.c.get(c) for c in cols]
        if any(column is None or not self._is_safe(column.type) for column in table_columns):
            connection.execute(stmt, records())
            return
        dialect = connection.dialect
        dbapi = dialect.loaded_dbapi
        include: Any = getattr(dialect, "include_set_input_sizes", None) or ()
        values: list[list[Any]] = []
        sizes: list[Any] = []
        for column, column_values in zip(table_columns, columns, strict=True):
            impl = column.type.dialect_impl(dialect)  # type: ignore[union-attr]  # None descartado arriba
            processor = impl.bind_processor(dialect)
            values.append([processor(v) for v in column_values] if processor else column_values)
            dbapi_type = impl.get_dbapi_type(dbapi)
            sizes.append(dbapi_type if dbapi_type is not None and dbapi_type in include else None)
        preparer = dialect.identifier_preparer
        sql: str = (
            f"INSERT INTO {preparer.format_table(stmt.table)} ({', '.join(preparer.quote(c) for c in cols)}) "
            f"VALUES ({', '.join(f':{position}' for position in range(1, len(cols) + 1))})"
        )
        self._executemany(connection, sql, list(zip(*values, strict=True)), sizes)

    @staticmethod
    def _executemany(connection: Any, sql: str, rows: list[tuple[Any, ...]], sizes: list[Any]) -> None:
        _begin_if_needed(connection)
        sink = oracle_batch_errors.active_sink()
        cursor = connection.connection.cursor()
        try:
            if any(size is not None for size in sizes):
                cursor.setinputsizes(*sizes)
            if sink is None:
                cursor.executemany(sql, rows)
            else:
                cursor.executemany(sql, rows, batcherrors=True)
                sink.extend(cursor.getbatcherrors())
        except connection.dialect.loaded_dbapi.Error as exc:
            raise _wrap_driver_error(connection, sql, exc) from exc
        finally:
            cursor.close()


class MariaDBConnectorInsertStrategy:
    """INSERT para MySQL/MariaDB con MariaDB Connector/Python (``mariadbconnector``).

    PF-09 (performance-audit de dump 2026-09-26): con este conector se usaba siempre :class:`MySQLMultiRowInsertStrategy`,
    unas 3,7 veces más lenta que el ``executemany`` del driver (envío masivo; 500K filas: 10,5 s frente a 2,8 s). El envío
    masivo exige un tipo Python compatible por columna en todas las filas: con ``bytes`` y ``str`` en un BLOB, ``int`` y
    ``float``, ``datetime`` y ``date`` o ``str`` e ``int`` falla con ``Invalid parameter type``.

    Por eso decide **por lote**: si cada columna tiene un único tipo exacto (sin contar ``None``), usa el ``executemany``
    del driver (:class:`MySQLDriverExecutemanyStrategy`); si no, la vía multi-fila. El criterio es más estricto que el
    del driver (``Decimal`` y ``float``, o ``int`` y ``bool``, van por la vía multi-fila aunque el driver los aceptase).
    """

    def __init__(self) -> None:
        self._driver_strategy = MySQLDriverExecutemanyStrategy()
        self._multirow_strategy = MySQLMultiRowInsertStrategy()

    def execute(
        self,
        *,
        connection: Any,
        stmt: Any,
        records: Sequence[Mapping[str, Any]],
    ) -> None:
        if records and isinstance(stmt, Insert) and _uniform_column_types(records):
            self._driver_strategy.execute(connection=connection, stmt=stmt, records=records)
        else:
            self._multirow_strategy.execute(connection=connection, stmt=stmt, records=records)


def _uniform_column_types(records: Sequence[Mapping[str, Any]]) -> bool:
    """``True`` si cada columna tiene, sin contar ``None``, un único tipo exacto en todas las filas."""
    none_type: type = type(None)
    for column in records[0]:
        kinds = {type(record[column]) for record in records}
        kinds.discard(none_type)
        if len(kinds) > 1:
            return False
    return True


class InsertStrategyResolver:
    """Resuelve la estrategia INSERT óptima según dialecto y driver.

    Mapa de resolución:

    - ``postgresql`` + ``psycopg2`` → :class:`PostgreSQLExecuteValuesStrategy`.
    - ``postgresql`` + ``psycopg`` (psycopg3, driver por defecto) → :class:`PostgresCopyStrategy` (en binario cuando
      se puede con ``pg_copy_format="auto"``, 9.1.0).
    - ``mysql`` / ``mariadb`` + ``pymysql`` → :class:`MySQLDriverExecutemanyStrategy`.
    - ``mysql`` / ``mariadb`` + ``mariadbconnector`` → :class:`MariaDBConnectorInsertStrategy` (``executemany`` del
      driver si los tipos del lote son uniformes; si no, multi-fila).
    - ``mysql`` / ``mariadb`` con otro driver → :class:`MySQLMultiRowInsertStrategy`.
    - ``mysql_strategy`` explícito → se usa para mysql/mariadb con cualquier driver.
    - ``mssql`` + ``pymssql`` o ``mssqlpython`` (9.3.0) con ``mssql_openjson=True`` (9.1.0, por defecto) →
      :class:`~util_bbdd.bulk._execution.mssql_insert.MSSQLOpenJsonInsertStrategy` (un ``INSERT … SELECT FROM
      OPENJSON`` por lote; los lotes que no van exactos, por ``executemany``).
    - ``oracle`` + ``oracledb`` con ``oracle_tuples=True`` (9.3.0, por defecto) → :class:`OracleTuplesInsertStrategy`
      (tuplas al ``executemany`` del driver; las tablas con LOB, ``JSON`` o intervalos, por ``executemany`` de
      SQLAlchemy).
    - resto (Oracle con otro driver, SQL Server con pyodbc, SQLite, HSQLDB) → :class:`DefaultInsertStrategy`
      (``executemany``; en SQL Server con pyodbc acelerado por ``fast_executemany``).
    """

    def __init__(
        self,
        *,
        pg_copy_strategy: InsertExecutionStrategyProtocol | None = None,
        pg_execute_values_strategy: InsertExecutionStrategyProtocol | None = None,
        mysql_strategy: InsertExecutionStrategyProtocol | None = None,
        default_strategy: InsertExecutionStrategyProtocol | None = None,
        mssql_openjson: bool = True,
        pg_copy_format: Literal["text", "auto"] = "text",
        oracle_tuples: bool = True,
    ) -> None:
        self._pg_copy_strategy: InsertExecutionStrategyProtocol = pg_copy_strategy or PostgresCopyStrategy(
            pg_copy_format
        )
        self._pg_execute_values_strategy: InsertExecutionStrategyProtocol = (
            pg_execute_values_strategy or PostgreSQLExecuteValuesStrategy()
        )
        self._mysql_strategy: InsertExecutionStrategyProtocol | None = mysql_strategy
        self._mysql_pymysql_strategy: InsertExecutionStrategyProtocol = MySQLDriverExecutemanyStrategy()
        self._mysql_multirow_strategy: InsertExecutionStrategyProtocol = MySQLMultiRowInsertStrategy()
        self._mariadb_connector_strategy: InsertExecutionStrategyProtocol = MariaDBConnectorInsertStrategy()
        self._default_strategy: InsertExecutionStrategyProtocol = default_strategy or DefaultInsertStrategy()
        self._mssql_openjson_strategy: InsertExecutionStrategyProtocol | None = (
            MSSQLOpenJsonInsertStrategy() if mssql_openjson else None
        )
        self._oracle_tuples_strategy: InsertExecutionStrategyProtocol | None = (
            OracleTuplesInsertStrategy() if oracle_tuples else None
        )

    def resolve(self, dialect_name: str, drivername: str) -> InsertExecutionStrategyProtocol:
        """Devuelve la estrategia adecuada para el dialecto y driver indicados."""
        if dialect_name == "postgresql":
            # "psycopg2" contiene "psycopg": comprobar el legacy primero.
            if "psycopg2" in drivername:
                return self._pg_execute_values_strategy
            if "psycopg" in drivername:
                return self._pg_copy_strategy
        if dialect_name in MYSQL_FAMILY:
            if self._mysql_strategy is not None:
                return self._mysql_strategy
            if "pymysql" in drivername:
                return self._mysql_pymysql_strategy
            if "mariadbconnector" in drivername:
                return self._mariadb_connector_strategy
            return self._mysql_multirow_strategy
        # Con pyodbc el executemany va acelerado por fast_executemany (ODBC Driver 17/18); OPENJSON con pymssql y con
        # mssql-python (B-4, 9.3.0: su executemany es ~18× más lento que OPENJSON).
        openjson_driver: bool = "pymssql" in drivername or "mssqlpython" in drivername
        if dialect_name == "mssql" and openjson_driver and self._mssql_openjson_strategy is not None:
            return self._mssql_openjson_strategy
        # ``oracle://`` sin driver es python-oracledb en SQLAlchemy 2.x; ``cx_oracle`` sigue por la vía de hoy.
        oracledb: bool = "oracledb" in drivername or drivername == "oracle"
        if dialect_name == "oracle" and oracledb and self._oracle_tuples_strategy is not None:
            return self._oracle_tuples_strategy
        return self._default_strategy


__all__: list[str] = [
    "DefaultInsertStrategy",
    "InsertExecutionStrategyProtocol",
    "InsertStrategyResolver",
    "MariaDBConnectorInsertStrategy",
    "MySQLDriverExecutemanyStrategy",
    "MySQLMultiRowInsertStrategy",
    "OracleTuplesInsertStrategy",
    "PostgreSQLExecuteValuesStrategy",
    "PostgresCopyStrategy",
]
