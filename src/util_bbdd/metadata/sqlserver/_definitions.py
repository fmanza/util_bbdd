"""Expresiones de ``sys.*`` que pueden no ser legibles: DEFAULT, columnas calculadas, CHECK y condición de un índice.

Sin permiso ``VIEW DEFINITION`` (p. ej. un usuario ``db_datareader``), SQL Server da ``NULL`` en ``definition`` aunque el
objeto exista. Leído tal cual, el DEFAULT desaparece y una columna calculada pasa por normal. Las columnas que dicen si
existe (``default_object_id``, ``is_computed``, ``has_filter``) sí se ven: con ellas se da
:data:`~util_bbdd.metadata.model.UNKNOWN_EXPRESSION`. También la dan los DEFAULT enlazados con ``sp_bindefault``, que
no están en ``sys.default_constraints``.
"""

from __future__ import annotations

from typing import Final

from ..model import UNKNOWN_EXPRESSION

_UNKNOWN: Final = f"N'{UNKNOWN_EXPRESSION}'"

#: Condición de que la columna ``c`` (``sys.columns``) tenga DEFAULT
HAS_DEFAULT: Final = "c.default_object_id <> 0"
#: Condición de que la columna ``c`` sea calculada
IS_COMPUTED: Final = "c.is_computed = 1"

#: Texto del DEFAULT, de la columna calculada y del CHECK (alias ``dc``, ``cc`` y ``ck``), o la marca
DEFAULT_TEXT: Final = f"ISNULL(dc.definition, {_UNKNOWN})"
COMPUTED_TEXT: Final = f"ISNULL(cc.definition, {_UNKNOWN})"
CHECK_TEXT: Final = f"ISNULL(ck.definition, {_UNKNOWN})"

#: Lo mismo, y ``NULL`` si la columna no tiene DEFAULT o no es calculada
DEFAULT_OR_NULL: Final = f"CASE WHEN {HAS_DEFAULT} THEN {DEFAULT_TEXT} END"
COMPUTED_OR_NULL: Final = f"CASE WHEN {IS_COMPUTED} THEN {COMPUTED_TEXT} END"

#: Columnas de una tabla con DEFAULT (``NULL``) o calculadas (``is_persisted``) cuyo texto no se puede leer
UNREAD_COLUMNS_SQL: Final = (
    "SELECT c.name, CASE WHEN c.is_computed = 1 THEN CAST(cc.is_persisted AS INT) END FROM sys.columns c "
    "JOIN sys.objects o ON o.object_id = c.object_id JOIN sys.schemas s ON s.schema_id = o.schema_id "
    "LEFT JOIN sys.default_constraints dc ON dc.object_id = c.default_object_id "
    "LEFT JOIN sys.computed_columns cc ON cc.object_id = c.object_id AND cc.column_id = c.column_id "
    "WHERE s.name = COALESCE(:schema, SCHEMA_NAME()) AND o.name = :table "
    f"AND (({HAS_DEFAULT} AND dc.definition IS NULL) OR ({IS_COMPUTED} AND cc.definition IS NULL))"
)


def filter_or_null(alias: str) -> str:
    """Condición del índice ``alias`` (``sys.indexes``); ``NULL`` si no es filtrado."""
    return f"CASE WHEN {alias}.has_filter = 1 THEN ISNULL({alias}.filter_definition, {_UNKNOWN}) END"


__all__: list[str] = [
    "CHECK_TEXT",
    "COMPUTED_OR_NULL",
    "COMPUTED_TEXT",
    "DEFAULT_OR_NULL",
    "DEFAULT_TEXT",
    "HAS_DEFAULT",
    "IS_COMPUTED",
    "UNREAD_COLUMNS_SQL",
    "filter_or_null",
]
