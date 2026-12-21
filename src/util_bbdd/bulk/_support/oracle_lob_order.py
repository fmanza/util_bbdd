"""Columnas LOB al final de las sentencias de Oracle (9.3.0, sesión ``2026-12-20-fix-oracle11-clob``).

Oracle 11.2 rechaza con ORA-24816 («Expanded non LONG bind data supplied after actual LONG or LOB column») un bind de
texto ligado por tipo (``NVARCHAR2``, ``CHAR``, ``NCHAR``, ``VARCHAR2``) detrás de un ``CLOB``/``NCLOB``/``BLOB`` de
más de 4000. SQLAlchemy liga por tipo los ``NVARCHAR2`` y el INSERT sigue el orden de la tabla, así que una tabla con un
LOB seguido de un ``NVARCHAR2`` no se podía cargar. Con los LOB al final de la sentencia no hay ningún bind detrás
(medido en Oracle 11.2 thick y 23; Oracle 23 no tiene la restricción). El orden de las columnas de un INSERT o de un
``SET`` no cambia el resultado. Queda sin arreglo el UPDATE de un LOB con PK de texto ligado por tipo en Oracle 11: el
``WHERE`` va siempre detrás del ``SET``.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import LargeBinary, MetaData, Table, Text


def _is_lob(column: Any) -> bool:
    """``CLOB``, ``NCLOB``, ``LONG`` (``Text``) o ``BLOB`` (``LargeBinary``)."""
    return isinstance(column.type, (Text, LargeBinary))


def lob_columns_last(names: Sequence[str], table: Table) -> list[str]:
    """``names`` con las columnas LOB de ``table`` al final, sin cambiar el orden relativo de los dos grupos."""
    return [n for n in names if not (n in table.c and _is_lob(table.c[n]))] + [
        n for n in names if n in table.c and _is_lob(table.c[n])
    ]


def needs_lob_reorder(names: Sequence[str], table: Table, dialect_name: str) -> bool:
    """``True`` en Oracle si alguna columna LOB de ``names`` va delante de otra que no lo es."""
    return dialect_name == "oracle" and list(names) != lob_columns_last(names, table)


def insert_table(table: Table, dialect_name: str) -> Table:
    """La tabla contra la que compilar el INSERT: ``table`` o, en Oracle con un LOB delante, una copia con los LOB al final.

    La copia (``Column._copy()``, como :meth:`Table.to_metadata`) conserva tipo, identidad y valores por defecto de cada
    columna; solo cambia el orden. Las estrategias que leen ``stmt.table`` ven los mismos tipos.
    """
    names = [column.name for column in table.c]
    if not needs_lob_reorder(names, table, dialect_name):
        return table
    ordered = [table.c[name] for name in lob_columns_last(names, table)]
    return Table(table.name, MetaData(), *(column._copy() for column in ordered), schema=table.schema)


__all__: list[str] = ["insert_table", "lob_columns_last", "needs_lob_reorder"]
