"""UPDATE masivo de SQL Server con el lote en un parámetro JSON (U-13.6, util_bbdd_web G76).

``UPDATE t SET … FROM t JOIN OPENJSON(:j) WITH (…) AS s ON t.pk = s.pk``: una sentencia y un parámetro por lote, sin
tabla temporal. Spike de la ola 13 (200 000 filas, 2 índices secundarios, mediana de 3, SQL Server 2022): pymssql
163,1 s → 4,8 s; pyodbc 5,8 s → 4,1 s. La alternativa con ``#tmp`` + ``UPDATE … FROM`` fue más lenta que el
``executemany`` en los dos drivers (6,5 s y 262,8 s): la carga de la temporal cuesta lo que el propio UPDATE.
"""

from __future__ import annotations

import datetime
import decimal
import json
import logging
import math

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import Boolean, Date, DateTime, Float, Table, Text, text
from sqlalchemy.dialects.mssql import DATETIME2

from .delete_strategies import MSSQLOpenJsonDeleteStrategy, _column_fits, _sql_type, _to_json

_log = logging.getLogger("util_bbdd.bulk._execution.batch")

#: Prefijos de alias de la sentencia (no chocan con nombres de columna: van delante del punto).
_TARGET = "_bulk_upd_t"
_SOURCE = "_bulk_upd_s"

#: Nombres de clase de los ``DATETIME`` heredados (reflejados o ``DateTime`` genérico, que SQL Server crea como DATETIME).
_LEGACY_DATETIME_NAMES: frozenset[str] = frozenset({"DATETIME", "SMALLDATETIME"})


class MSSQLOpenJsonUpdateStrategy:
    """UPDATE de SQL Server por conjuntos con ``OPENJSON`` (``ExecutionOptions(update_via_staging=True)``).

    Misma semántica que el UPDATE por ``executemany``: solo actualiza filas existentes, una PK nula no actualiza nada y,
    si una PK se repite en el lote, gana la última aparición (deduplicado en Python, como :class:`StagingUpdateStrategy`).

    Cada columna va al ``WITH`` de ``OPENJSON`` con su tipo (sin ``COLLATE``), así que SQL Server convierte cada valor
    del JSON al tipo de la columna. Para que el resultado sea **idéntico** al del ``executemany``, un lote solo va por
    esta vía si cada columna tiene un único tipo de Python y su conversión es exacta (:func:`_json_column`): cadenas que
    caben (sin truncar; solo ASCII en ``VARCHAR``; no ``TEXT``/``NTEXT``/``XML``), enteros y decimales dentro del tipo, ``bool`` en ``BIT``, ``float``
    finitos en ``FLOAT``/``REAL``, ``datetime`` sin zona en ``DATETIME2`` (y, en columnas a actualizar, en ``DATETIME``
    o ``SMALLDATETIME``, leído como ``DATETIME2(7)`` y redondeado por SQL Server al asignar) y ``date`` en ``DATE``.
    Cualquier otro caso (binarios, ``DATETIME`` como PK, zonas horarias, tipos de numpy, tipos mezclados…) ejecuta ``stmt`` con
    ``executemany`` en ese lote. También si la base de datos tiene nivel de compatibilidad < 130 (sin ``OPENJSON``).
    """

    def __init__(self, *, table: Table, pk_cols: Sequence[str], update_cols: Sequence[str]) -> None:
        self._table: Table = table
        self._pk_cols: list[str] = list(pk_cols)
        self._update_cols: list[str] = list(update_cols)
        #: La tabla temporal no existe en esta vía: nunca se deniega (interfaz de :class:`StagingUpdateStrategy`).
        self.staging_denied: bool = False
        self._sql: str | None = None

    def execute(self, *, connection: Any, stmt: Any, records: Sequence[Mapping[str, Any]]) -> None:
        if not records:
            return
        payload = self._payload(records)
        if payload is None or not MSSQLOpenJsonDeleteStrategy._openjson_available(connection):
            connection.execute(stmt, legacy_datetimes_as_driver(self._table, records, connection.dialect))
            return
        connection.execute(text(self._statement(connection.dialect)), {"j": payload})

    def _payload(self, records: Sequence[Mapping[str, Any]]) -> str | None:
        """JSON del lote (un array por fila, columnas PK + a actualizar); ``None`` si alguna conversión no es exacta."""
        cols: list[str] = [*self._pk_cols, *self._update_cols]
        rows_by_pk: dict[tuple[Any, ...], tuple[Any, ...]] = {}
        for record in records:
            key = tuple(record[c] for c in self._pk_cols)
            if None not in key:  # una PK nula no casa con ninguna fila, como en el executemany
                rows_by_pk[key] = tuple(record[c] for c in cols)
        if not rows_by_pk:
            return "[]"
        columns: list[list[Any]] = [list(values) for values in zip(*rows_by_pk.values(), strict=True)]
        converted: list[list[Any]] = []
        for name, values in zip(cols, columns, strict=True):
            json_values = _json_column(values, self._table.c[name].type, legacy_datetime=name in self._update_cols)
            if json_values is None:
                _log.debug("UPDATE SQL Server: la columna %s no va exacta por OPENJSON; lote por executemany", name)
                return None
            converted.append(json_values)
        return json.dumps([list(row) for row in zip(*converted, strict=True)], ensure_ascii=False)

    def _statement(self, dialect: Any) -> str:
        if self._sql is None:
            preparer = dialect.identifier_preparer
            cols: list[str] = [*self._pk_cols, *self._update_cols]
            quoted = {c: preparer.quote(c) for c in cols}
            with_clause = ", ".join(
                f"{quoted[c]} {_with_type(self._table.c[c], dialect)} '$[{i}]'" for i, c in enumerate(cols)
            )
            sets = ", ".join(f"{quoted[c]} = {_SOURCE}.{quoted[c]}" for c in self._update_cols)
            on = " AND ".join(f"{_TARGET}.{quoted[c]} = {_SOURCE}.{quoted[c]}" for c in self._pk_cols)
            self._sql = (
                f"UPDATE {_TARGET} SET {sets} FROM {preparer.format_table(self._table)} AS {_TARGET} "
                f"JOIN OPENJSON(:j) WITH ({with_clause}) AS {_SOURCE} ON {on}"
            )
        return self._sql


def legacy_datetimes_as_driver(table: Table, records: Sequence[Mapping[str, Any]], dialect: Any) -> list[Any]:
    """``records`` con los ``datetime`` de columnas ``DATETIME``/``SMALLDATETIME`` truncados a milisegundos con mssql-python.

    B-4 (9.3.0, D-3): pymssql y pyodbc envían esos parámetros truncados a milisegundos, y OPENJSON hace lo mismo
    (:func:`_json_column`); mssql-python envía los microsegundos y SQL Server redondea desde ellos a 1/300 s
    (``.998999`` → segundo siguiente, ``.997`` con los otros). Así el valor guardado no depende de si el lote fue por
    OPENJSON o por ``executemany``, ni del driver. Las claves ``pk_<columna>`` (alias del WHERE del UPDATE) cuentan
    como su columna. Con otros drivers devuelve los registros tal cual.

    No resuelve la comparación del WHERE: con mssql-python, como con pyodbc, el parámetro llega como ``datetime2`` y no
    coincide con un ``DATETIME`` guardado cuyos milisegundos no acaban en 0 (``.997`` es ``.9966667``); pymssql lo
    envía como texto y sí coincide (medido en la sesión ``2026-12-20-p04-mssql-python``, pendiente aparte).
    """
    if getattr(dialect, "driver", None) != "mssqlpython" or not records:
        return list(records)
    legacy = [column.name for column in table.c if _is_legacy_datetime(column.type)]
    if not legacy:
        return list(records)

    def is_legacy(key: str) -> bool:
        return key in legacy or any(key == f"pk_{name}" or key.startswith(f"pk_{name}_") for name in legacy)

    keys = [key for key in records[0] if is_legacy(key)]
    if not keys:
        return list(records)
    result: list[Any] = []
    for record in records:
        row = dict(record)
        for key in keys:
            value = row.get(key)
            if isinstance(value, datetime.datetime) and value.microsecond % 1000:
                row[key] = value.replace(microsecond=value.microsecond // 1000 * 1000)
        result.append(row)
    return result


def _is_legacy_datetime(column_type: Any) -> bool:
    """``DATETIME``/``SMALLDATETIME`` de SQL Server (``DateTime`` genérico incluido), no ``DATETIME2``/``DATETIMEOFFSET``."""
    return isinstance(column_type, DateTime) and type(column_type).__name__.upper() in _LEGACY_DATETIME_NAMES


def _with_type(column: Any, dialect: Any) -> str:
    """Tipo del ``WITH`` de OPENJSON: el de la columna, salvo ``DATETIME`` heredado, que se lee como ``DATETIME2(7)``.

    Con ``DATETIME`` en el ``WITH``, una cadena con más de 3 decimales de segundo no se convierte (error 241). Leída como
    ``DATETIME2(7)`` (con los milisegundos que enviaría el driver: :func:`_json_column`), la asignación a la columna la
    redondea a 1/300 s como a un parámetro ``datetime``.
    """
    if _is_legacy_datetime(column.type):
        return "DATETIME2(7)"
    return _sql_type(column, dialect)


def _json_column(values: list[Any], column_type: Any, *, legacy_datetime: bool = False) -> list[Any] | None:
    """Valores de una columna en su forma JSON si ``OPENJSON … WITH (tipo)`` los convierte sin pérdida; si no, ``None``.

    ``legacy_datetime``: admite ``datetime`` en ``DATETIME``/``SMALLDATETIME`` (solo columnas a actualizar: como PK,
    la comparación con el ``DATETIME2`` del ``WITH`` no sería exacta).
    """
    present = [value for value in values if value is not None]
    if not present:
        return values
    kinds = {type(value) for value in present}
    if len(kinds) != 1:
        return None
    kind = kinds.pop()
    if kind is not decimal.Decimal and issubclass(kind, decimal.Decimal):
        # Con pymssql los registros llevan ``_PlainDecimal`` (PD-13, ``_driver_quirks``): mismo valor.
        values = [None if value is None else decimal.Decimal(value) for value in values]
        kind = decimal.Decimal
    if kind is bool:
        return values if isinstance(column_type, Boolean) else None
    if kind is float:
        return values if isinstance(column_type, Float) and all(map(math.isfinite, present)) else None
    if kind is datetime.datetime:
        target_ok = isinstance(column_type, DATETIME2) or (legacy_datetime and _is_legacy_datetime(column_type))
        if not target_ok or any(value.tzinfo is not None for value in present):
            return None
        if not isinstance(column_type, DATETIME2):
            # pymssql y pyodbc envían el parámetro de una columna DATETIME truncado a milisegundos (medido): lo mismo
            # aquí, para que el redondeo a 1/300 s de SQL Server dé el mismo valor que el executemany.
            return [
                None
                if value is None
                else value.replace(microsecond=value.microsecond // 1000 * 1000).isoformat(
                    sep="T", timespec="milliseconds"
                )
                for value in values
            ]
        return [None if value is None else value.isoformat(sep="T") for value in values]
    if kind is datetime.date:
        if not isinstance(column_type, Date):
            return None
        return [None if value is None else value.isoformat() for value in values]
    if isinstance(column_type, Text):  # TEXT/NTEXT/XML heredados: no admitidos en el WITH de OPENJSON
        return None
    if _column_fits(values, column_type):
        return _to_json(values)
    return None


__all__: list[str] = ["MSSQLOpenJsonUpdateStrategy"]
