"""Números que no caben en una columna de SQL Server, detectados antes de enviarlos con ``pyodbc`` (11.2.6).

Con ``fast_executemany``, un número con más cifras enteras que su columna ``DECIMAL``, ``NUMERIC`` o ``MONEY`` no da el
error de desbordamiento (8115), sino el 8023 («incorrect TDS stream»), y SQL Server deshace la transacción entera: no
queda SAVEPOINT al que volver y ``on_error="isolate"`` no podía apartar la fila. Con los demás drivers sí se aparta.
"""

from __future__ import annotations

import decimal

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from sqlalchemy import Engine
from sqlalchemy.dialects.mssql import MONEY
from sqlalchemy.exc import DBAPIError
from sqlalchemy.types import Float, Numeric

from .._support.key_values import NUMBER

_OUT_OF_RANGE_STATE = "22003"  # SQLSTATE «numeric value out of range», el que da pyodbc en una carga de una fila


def _limit(column_type: Any) -> decimal.Decimal | None:
    """Menor número positivo que ya no cabe, contando el redondeo a la escala; ``None`` si la columna no es de esas.

    ``FLOAT``, ``SMALLMONEY`` y las enteras no están: su desbordamiento sí se puede aislar.
    """
    if isinstance(column_type, MONEY):
        precision, scale = 19, 4
    elif isinstance(column_type, Numeric) and not isinstance(column_type, Float) and column_type.precision:
        precision, scale = column_type.precision, column_type.scale or 0
    else:
        return None
    with decimal.localcontext(prec=100):
        return decimal.Decimal(1).scaleb(precision - scale) - decimal.Decimal(5).scaleb(-scale - 1)


def _fits(value: Any, limit: decimal.Decimal) -> bool:
    """Los ``float`` no se miran: el servidor los convierte y da el error 8115."""
    if isinstance(value, str):
        text = value.strip()
        if NUMBER.fullmatch(text) is None:
            return True  # no es un número: el error es otro
        value = decimal.Decimal(text)
    elif isinstance(value, np.integer):
        value = int(value)
    elif not isinstance(value, (int, decimal.Decimal)):
        return True
    if isinstance(value, decimal.Decimal) and value.is_nan():
        return True
    return bool(-limit < value < limit)


def check_ranges(engine: Engine, stmt: Any, batch: Sequence[Mapping[str, Any]]) -> Sequence[Mapping[str, Any]]:
    """``batch``, si todos sus números caben en la tabla de ``stmt``; con otros drivers, sin mirarlo.

    En un UPDATE se quitan las filas cuya clave no cabe: no pueden casar con ninguna, como con los demás drivers.

    Raises:
        DBAPIError: ``DataError`` del driver, si un valor que se va a escribir no cabe. No se ha enviado nada.
    """
    dialect: Any = engine.dialect
    if dialect.name != "mssql" or dialect.driver != "pyodbc" or not getattr(dialect, "fast_executemany", False):
        return batch
    table = getattr(stmt, "table", None)
    if table is None or not batch:
        return batch
    limits = {c.name: limit for c in table.columns if c.name in batch[0] and (limit := _limit(c.type)) is not None}
    if not limits:
        return batch
    if getattr(stmt, "is_update", False):
        keys = {name: limits.pop(name) for name in [c.name for c in table.primary_key] if name in limits}
        if keys:
            batch = [row for row in batch if all(_fits(row[name], limit) for name, limit in keys.items())]
    for name, limit in limits.items():
        if all(_fits(row[name], limit) for row in batch):
            continue
        column_type = table.c[name].type.compile(dialect=dialect)
        error = dialect.dbapi.DataError(
            _OUT_OF_RANGE_STATE, f"Un número no cabe en la columna {name}, que es {column_type}"
        )
        raise DBAPIError.instance(str(stmt), None, error, dialect.dbapi.Error, dialect=dialect)
    return batch


__all__: list[str] = ["check_ranges"]
