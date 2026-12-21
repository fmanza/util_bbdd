"""Lectores de tipos (R-2 de TY-11): columna del IR del motor origen → ``CanonicalType``.

Un lector por familia: Oracle, MariaDB (también MySQL), SQL Server y PostgreSQL. Describen el origen y no eligen el
destino (``NUMBER(9,0)`` es decimal, ``RAW(16)`` binario, ``TINYINT(1)`` entero): eso es de los escritores de R-3. Un
tipo desconocido da ``TypeKind.UNKNOWN`` y nunca un error. No importan v1 (``_compat`` ni ``transformers``).

La especificación que cumplen está en ``tests/unit/migrate/types/test_concepts_spec.py``.
"""

from __future__ import annotations

from collections.abc import Callable

from ...ir.models import CanonicalColumn
from ..canonical import CanonicalType
from . import mariadb, oracle, postgresql, sqlserver
from ._common import base_type

_READERS: dict[str, Callable[[str, CanonicalColumn], CanonicalType]] = {
    "oracle": oracle.read,
    "mariadb": mariadb.read,
    "mysql": mariadb.read,
    "sqlserver": sqlserver.read,
    "postgresql": postgresql.read,
}


def read_column(source_engine: str, column: CanonicalColumn) -> CanonicalType:
    """``CanonicalType`` de ``column``, una columna del IR de ``source_engine``.

    Args:
        source_engine: ``"oracle"``, ``"mariadb"``, ``"mysql"``, ``"sqlserver"`` o ``"postgresql"``.
        column: Columna tal como la da el extractor del motor (``target_type`` no se usa).

    Raises:
        KeyError: ``source_engine`` no es un motor origen soportado (error del llamador interno).

    Example:
        >>> from util_bbdd.migrate.ir.models import CanonicalColumn
        >>> column = CanonicalColumn("C", "C", "NVARCHAR", "", True, None, "", 1, char_length=-1)
        >>> read_column("sqlserver", column).unlimited
        True
    """
    reader = _READERS[source_engine.strip().lower()]
    return reader(base_type(column.source_type), column)


__all__: list[str] = ["read_column"]
