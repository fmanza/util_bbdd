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

from typing import Any

from sqlalchemy import DateTime, bindparam, cast
from sqlalchemy.dialects.mssql import DATETIME2
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.types import TypeDecorator

#: Nombres de clase de los ``DATETIME`` heredados (reflejados o ``DateTime`` genérico, que SQL Server crea como DATETIME).
_LEGACY_DATETIME_NAMES: frozenset[str] = frozenset({"DATETIME", "SMALLDATETIME"})

#: Tipo con que OPENJSON lee una fecha heredada (``WITH``/``CAST``): con ``DATETIME``, más de 3 decimales dan error 241.
LEGACY_SOURCE_TYPE: str = "DATETIME2(7)"


def is_legacy_datetime(column_type: Any) -> bool:
    """``DATETIME``/``SMALLDATETIME`` de SQL Server (``DateTime`` genérico incluido), no ``DATETIME2``/``DATETIMEOFFSET``."""
    return isinstance(column_type, DateTime) and type(column_type).__name__.upper() in _LEGACY_DATETIME_NAMES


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


def pk_bind(column: Any, name: str, dialect_name: str) -> Any:
    """Parámetro de la PK ``column`` en un WHERE: ``CAST(:name AS tipo)`` en una fecha heredada de SQL Server."""
    if dialect_name == "mssql" and is_legacy_datetime(column.type):
        cast_bind: ColumnElement[Any] = cast(bindparam(name, type_=_MillisecondDateTime()), column.type)
        return cast_bind
    return bindparam(name)


def pk_placeholder(column: Any, name: str, dialect: Any) -> str:
    """Marcador de texto de la PK ``column`` (``:name``), con ``CAST`` al tipo en una fecha heredada de SQL Server."""
    if dialect.name == "mssql" and is_legacy_datetime(column.type):
        return f"CAST(:{name} AS {column.type.compile(dialect=dialect)})"
    return f":{name}"


def pk_value(column: Any, value: Any, dialect: Any) -> Any:
    """Valor de la PK para :func:`pk_placeholder`: truncado a milisegundos en una fecha heredada de SQL Server."""
    if dialect.name == "mssql" and is_legacy_datetime(column.type):
        return truncate_to_ms(value)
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
    "pk_bind",
    "pk_match",
    "pk_placeholder",
    "pk_value",
    "truncate_to_ms",
]
