"""Emisor DDL para MySQL.

Hereda de ``MariaDBDDLEmitter``: MySQL 8 acepta el mismo DDL (backticks, ``ENGINE``, ``DEFAULT CHARSET``,
``COLLATE``, ``CREATE OR REPLACE VIEW``, FKs inline y ``ALTER TABLE`` para ciclos). Diferencias:

- La collation la fija ``MigrationPlanner`` (``utf8mb4_0900_ai_ci`` por defecto; ``utf8mb4_uca1400_ai_ci`` no
  existe en MySQL).
- Los enteros se emiten sin ancho de visualización (``INT`` en vez de ``INT(11)``): MySQL 8.0.17+ lo declara
  obsoleto y avisa en cada columna. Se conserva ``TINYINT(1)``, el convenio de booleano que MySQL mantiene.
"""

from __future__ import annotations

import re

from ..ir.models import CanonicalColumn
from .mariadb import MariaDBDDLEmitter, _bt

_INT_DISPLAY_WIDTH: re.Pattern[str] = re.compile(
    r"^(TINYINT|SMALLINT|MEDIUMINT|INTEGER|INT|BIGINT)\s*\(\s*(\d+)\s*\)",
    re.IGNORECASE,
)


_CURRENT_TIME: re.Pattern[str] = re.compile(r"CURRENT_TIME\b")
_TIME_TYPE: re.Pattern[str] = re.compile(r"TIME\s*(\(\s*\d\s*\))?")
_LONG_TYPE: re.Pattern[str] = re.compile(r"^(TINY|MEDIUM|LONG)?(TEXT|BLOB)\b|^JSON\b", re.IGNORECASE)


def strip_int_display_width(column_type: str) -> str:
    """Quita el ancho de visualización de un tipo entero MySQL (``INT(11) UNSIGNED`` → ``INT UNSIGNED``).

    ``TINYINT(1)`` se mantiene; el resto de tipos no cambia.

    Args:
        column_type: Tipo de columna MySQL tal como lo da el catálogo (``COLUMN_TYPE``).
    """
    match = _INT_DISPLAY_WIDTH.match(column_type)
    if match is None:
        return column_type
    if match.group(1).upper() == "TINYINT" and match.group(2) == "1":
        return column_type
    return match.group(1) + column_type[match.end() :]


class MySQLDDLEmitter(MariaDBDDLEmitter):
    """Genera DDL MySQL desde IR canónico.

    Args:
        charset: CHARACTER SET para tablas (``None``: no se escribe).
        collation: COLLATE para tablas (``None``: no se escribe; válida en MySQL).
        engine: Motor de almacenamiento (default: InnoDB).
    """

    def _long_type_default(self, default_val: str, column_type: str) -> str:
        """DEFAULT que MySQL solo admite como expresión, entre paréntesis.

        Los de ``TEXT``/``BLOB``/``JSON``, la fecha, la hora y la fecha y hora actuales en una columna que no sea
        ``DATETIME`` ni ``TIMESTAMP``.
        """
        if default_val == "NULL" or default_val.startswith("("):
            return default_val
        kind, default = column_type.strip().upper(), default_val.upper()
        if _LONG_TYPE.match(kind) or default in ("CURRENT_DATE", "CURRENT_DATE()") or _CURRENT_TIME.match(default):
            return f"({default_val})"
        if not default.startswith(("CURRENT_TIMESTAMP", "NOW(")) or kind.startswith(("DATETIME", "TIMESTAMP")):
            return default_val
        if kind == "DATE":
            return "(CURRENT_DATE)"  # MySQL rechaza la hora actual en una columna DATE (10.8.0)
        if time := _TIME_TYPE.fullmatch(kind):  # y en una TIME o de texto (11.2.0)
            return f"(CURRENT_TIME{time[1] or ''})"
        return f"({default_val})"

    def _emit_column(self, col: CanonicalColumn, table_name: str) -> str:
        line = super()._emit_column(col, table_name)
        if col.omit:
            return line
        prefix = f"  {_bt(col.name)} "
        if not line.startswith(prefix):
            return line
        return prefix + strip_int_display_width(line[len(prefix) :])


__all__: list[str] = [
    "MySQLDDLEmitter",
    "strip_int_display_width",
]
