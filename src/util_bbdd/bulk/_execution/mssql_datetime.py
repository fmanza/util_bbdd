"""PK de fecha en el UPDATE y el DELETE de SQL Server (9.3.0, sesión ``2026-12-20-fix-mssql-pk-datetime``).

Un ``DATETIME``/``SMALLDATETIME`` guarda el valor redondeado (``DATETIME`` a 1/300 s: ``.997`` es ``.9966667``). pyodbc y
mssql-python ligan el ``datetime`` del WHERE como ``datetime2`` y, con nivel de compatibilidad ≥ 130, SQL Server compara
sin redondearlo: solo coincidían los milisegundos que acaban en 0. pymssql lo envía como texto, que el servidor convierte
al tipo de la columna. Aquí, con los tres drivers, la PK se compara como se guardó al insertarla: truncada a
milisegundos (lo que envían pymssql y el INSERT por OPENJSON) y convertida al tipo de la columna en el servidor
(``CAST(… AS DATETIME)``, sobre el parámetro: la columna conserva su índice). Medido con los tres drivers en
``scripts/probe_cast.py`` de la sesión.
"""

from __future__ import annotations

import datetime

from collections.abc import Callable, Collection, Mapping, Sequence
from typing import Any

from sqlalchemy import DateTime, Table, bindparam, cast
from sqlalchemy.dialects.mssql import DATETIME2, DATETIMEOFFSET
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.types import TypeDecorator

#: Nombres de clase de los ``DATETIME`` heredados (reflejados o ``DateTime`` genérico, que SQL Server crea como DATETIME).
_LEGACY_DATETIME_NAMES: frozenset[str] = frozenset({"DATETIME", "SMALLDATETIME"})

#: Tipo con que OPENJSON lee una fecha heredada (``WITH``/``CAST``): con ``DATETIME``, más de 3 decimales dan error 241.
LEGACY_SOURCE_TYPE: str = "DATETIME2(7)"


def is_legacy_datetime(column_type: Any) -> bool:
    """``DATETIME``/``SMALLDATETIME`` de SQL Server (``DateTime`` genérico incluido), no ``DATETIME2``/``DATETIMEOFFSET``."""
    return isinstance(column_type, DateTime) and type(column_type).__name__.upper() in _LEGACY_DATETIME_NAMES


def is_precise_datetime(column_type: Any) -> bool:
    """``DATETIME2``/``DATETIMEOFFSET``: guardan los microsegundos."""
    return isinstance(column_type, (DATETIME2, DATETIMEOFFSET))


def truncate_to_ms(value: Any) -> Any:
    """``value`` truncado a milisegundos si es un ``datetime`` (``pandas.Timestamp`` incluido); si no, tal cual."""
    if not isinstance(value, datetime.datetime):
        return value
    to_pydatetime = getattr(value, "to_pydatetime", None)  # pandas.Timestamp (nanosegundos)
    if to_pydatetime is not None:
        value = to_pydatetime(warn=False)
    if value.microsecond % 1000:
        return value.replace(microsecond=value.microsecond // 1000 * 1000)
    return value


class _MillisecondDateTime(TypeDecorator[datetime.datetime]):
    """Parámetro de fecha truncado a milisegundos antes de llegar al driver."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: Any, dialect: Any) -> Any:
        return truncate_to_ms(value)


def legacy_datetimes_as_driver(table: Table, records: Sequence[Mapping[str, Any]], dialect: Any) -> list[Any]:
    """``records`` con las fechas como hay que darlas al ``executemany`` de cada driver para no perder precisión.

    - **mssql-python**, columnas ``DATETIME``/``SMALLDATETIME``: truncadas a milisegundos (B-4, 9.3.0, D-3). pymssql y
      pyodbc las envían así, y OPENJSON también; mssql-python envía los microsegundos y SQL Server redondea desde ellos
      a 1/300 s (``.998999`` → segundo siguiente, ``.997`` con los otros).
    - **pymssql**, columnas ``DATETIME2``/``DATETIMEOFFSET``: como texto ISO (B-1, 9.5.0). El driver trunca a
      milisegundos un ``datetime`` sin zona, y el valor guardado dependía de si el lote iba por OPENJSON. En
      ``DATETIME`` no: más de tres decimales en el texto dan el error 241.

    Las claves ``pk_<columna>`` (alias del WHERE del UPDATE) cuentan como su columna. Con otros drivers devuelve los
    registros tal cual. La comparación del WHERE la resuelve el ``CAST`` de :func:`pk_bind`, con los tres drivers.
    """
    driver = getattr(dialect, "driver", None)
    if driver not in ("mssqlpython", "pymssql") or not records:
        return list(records)
    if driver == "mssqlpython":
        names = {column.name for column in table.c if is_legacy_datetime(column.type)}
        convert: Callable[[datetime.datetime], Any] = truncate_to_ms
    else:
        names = {column.name for column in table.c if is_precise_datetime(column.type)}
        convert = _precise_text
    keys = [key for key in records[0] if _is_column_param(key, names)]
    if not keys:
        return list(records)
    result: list[Any] = []
    for record in records:
        row = dict(record)
        for key in keys:
            value = row.get(key)
            if isinstance(value, datetime.datetime) and value.microsecond % 1000:
                row[key] = convert(value)
        result.append(row)
    return result


def _is_column_param(key: str, names: Collection[str]) -> bool:
    """Si ``key`` es una columna de ``names`` o su alias de PK (``pk_<columna>``, ``pk_<columna>_<n>``)."""
    return key in names or any(key == f"pk_{name}" or key.startswith(f"pk_{name}_") for name in names)


def _precise_text(value: datetime.datetime) -> Any:
    """ISO con microsegundos de una fecha sin zona; con zona, tal cual (pymssql ya la envía entera)."""
    return value if value.tzinfo is not None else value.isoformat(sep="T", timespec="microseconds")


def pk_bind(column: Any, name: str, dialect_name: str, *, quote: bool | None = None) -> Any:
    """Parámetro de la PK ``column`` en un WHERE: ``CAST(:name AS tipo)`` en una fecha heredada de SQL Server.

    ``quote=True`` pone el nombre entre comillas (Oracle: :func:`~util_bbdd.bulk._support.sql_helpers.case_repeated_params`).
    """
    if dialect_name == "mssql" and is_legacy_datetime(column.type):
        cast_bind: ColumnElement[Any] = cast(bindparam(name, type_=_MillisecondDateTime()), column.type)
        return cast_bind
    return bindparam(name, quote=quote)


def pk_placeholder(column: Any, name: str, dialect: Any) -> str:
    """Marcador de texto de la PK ``column`` (``:name``), con ``CAST`` al tipo en una fecha heredada de SQL Server."""
    if dialect.name == "mssql" and is_legacy_datetime(column.type):
        return f"CAST(:{name} AS {column.type.compile(dialect=dialect)})"
    return f":{name}"


def pk_value(column: Any, value: Any, dialect: Any) -> Any:
    """Valor de la PK para :func:`pk_placeholder`: truncado a milisegundos en una fecha heredada de SQL Server."""
    if dialect.name == "mssql" and is_legacy_datetime(column.type):
        return truncate_to_ms(value)
    precise = dialect.name == "mssql" and dialect.driver == "pymssql" and is_precise_datetime(column.type)
    if precise and isinstance(value, datetime.datetime) and value.microsecond % 1000:
        return _precise_text(value)
    return value


def datetime_json(values: list[Any], column_type: Any) -> list[Any] | None:
    """Fechas de una PK en su forma JSON para OPENJSON; ``None`` si no se puede (otro tipo, zona horaria, mezcla…).

    ``DATETIME``/``SMALLDATETIME``: ISO truncado a milisegundos (se compara con :func:`pk_match`). ``DATETIME2``: ISO con
    los microsegundos (``pandas.Timestamp`` con nanosegundos que no caben, ``None``). Los nulos quedan nulos.
    """
    legacy = is_legacy_datetime(column_type)
    if not (legacy or isinstance(column_type, DATETIME2)):
        return None
    result: list[Any] = []
    for value in values:
        if value is None or value != value:  # noqa: PLR0124 - NaT de pandas: distinto de sí mismo
            result.append(None)
            continue
        if not isinstance(value, datetime.datetime) or value.tzinfo is not None:
            return None
        if getattr(value, "nanosecond", 0):
            return None
        to_pydatetime = getattr(value, "to_pydatetime", None)
        plain: datetime.datetime = to_pydatetime(warn=False) if to_pydatetime is not None else value
        if legacy:
            result.append(truncate_to_ms(plain).isoformat(sep="T", timespec="milliseconds"))
        else:
            result.append(plain.isoformat(sep="T", timespec="microseconds"))
    return result


def pk_match(target: str, source: str, column: Any, dialect: Any) -> str:
    """Condición ``target = source`` de una PK en OPENJSON; con fecha heredada, ``source`` va convertido a su tipo."""
    if is_legacy_datetime(column.type):
        return f"{target} = CAST({source} AS {column.type.compile(dialect=dialect)})"
    return f"{target} = {source}"


__all__: list[str] = [
    "LEGACY_SOURCE_TYPE",
    "datetime_json",
    "is_legacy_datetime",
    "is_precise_datetime",
    "legacy_datetimes_as_driver",
    "pk_bind",
    "pk_match",
    "pk_placeholder",
    "pk_value",
    "truncate_to_ms",
]
