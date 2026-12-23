"""UPDATE fila a fila (``executemany``) y avisos comunes de las vías del UPDATE (B-12 y B-6, 9.5.0)."""

from __future__ import annotations

import logging

from collections.abc import Collection, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from sqlalchemy import Table

from .mssql_datetime import legacy_datetimes_as_driver

if TYPE_CHECKING:
    from .insert_strategies import InsertExecutionStrategyProtocol  # insert_strategies importa este módulo

_log = logging.getLogger("util_bbdd.bulk._execution.batch")

#: Motores cuya intercalación por defecto no distingue mayúsculas ni espacios finales.
_CASE_INSENSITIVE_DIALECTS: frozenset[str] = frozenset({"mysql", "mariadb", "mssql"})


def row_update_params(
    table: Table, pk_cols: Collection[str], records: Sequence[Mapping[str, Any]], dialect: Any
) -> list[Any]:
    """Parámetros del ``executemany`` de un UPDATE: ``records`` sin las columnas de la PK (B-12).

    La PK va en el WHERE con su alias (``pk_<columna>``). Con la columna original en el registro, SQLAlchemy la añadía
    al ``SET``: SQL Server lo rechaza si es IDENTITY, y en una intercalación que no distingue mayúsculas cambiaba la
    clave guardada (``A`` → ``a``). Los registros no se modifican: la vía por conjuntos y los rechazos los usan enteros.
    """
    rows = [{key: value for key, value in record.items() if key not in pk_cols} for record in records]
    return legacy_datetimes_as_driver(table, rows, dialect)


class RowUpdateStrategy:
    """UPDATE por ``executemany``, cuando no hay (o se ha desactivado) una vía por conjuntos.

    Args:
        table: Tabla destino.
        pk_cols: Columnas de la clave primaria.
        sender: Estrategia del motor que envía la sentencia (trocea por bytes o por tipos según el driver).
    """

    def __init__(self, *, table: Table, pk_cols: Sequence[str], sender: InsertExecutionStrategyProtocol) -> None:
        self._table: Table = table
        self._pk_cols: frozenset[str] = frozenset(pk_cols)
        self._sender: InsertExecutionStrategyProtocol = sender

    def execute(self, *, connection: Any, stmt: Any, records: Sequence[Mapping[str, Any]]) -> None:
        if records:
            params = row_update_params(self._table, self._pk_cols, records, connection.dialect)
            self._sender.execute(connection=connection, stmt=stmt, records=params)


def warn_colliding_keys(
    table: Table, pk_cols: Sequence[str], keys: Collection[tuple[Any, ...]], dialect_name: str
) -> None:
    """Avisa si dos claves distintas del lote pueden ser la misma fila en el destino (B-6: ``a`` y ``A``).

    Un UPDATE por conjuntos aplica entonces una cualquiera de ellas, no la última. No avisa con una intercalación
    ``_bin``, ``_cs`` o ``_BIN2``.
    """
    if dialect_name not in _CASE_INSENSITIVE_DIALECTS:
        return
    for name in pk_cols:
        collation = str(getattr(table.c[name].type, "collation", None) or "").lower()
        if "_bin" in collation or "_cs" in collation:
            return
    if not any(isinstance(value, str) for value in next(iter(keys), ())):
        return
    folded = {tuple(v.casefold().rstrip() if isinstance(v, str) else v for v in key) for key in keys}
    if len(folded) < len(keys):
        _log.warning(
            "UPDATE de %s: %d claves del lote solo se diferencian de otra en mayúsculas o espacios finales. Si la "
            "intercalación de la clave no los distingue, son la misma fila y no se sabe cuál se aplica.",
            table.fullname,
            len(keys) - len(folded),
        )


__all__: list[str] = ["RowUpdateStrategy", "row_update_params", "warn_colliding_keys"]
