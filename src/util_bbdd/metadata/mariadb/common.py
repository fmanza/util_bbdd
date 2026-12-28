"""Helpers puros compartidos para metadata MariaDB."""

from __future__ import annotations

import re

from typing import Any

#: Marca de tiempo que ``DEFAULT`` admite sin paréntesis en los dos servidores, con o sin precisión.
_TIMESTAMP: re.Pattern[str] = re.compile(
    r"(?:CURRENT_TIMESTAMP|NOW|LOCALTIME|LOCALTIMESTAMP)(?:\(\d*\))?", re.IGNORECASE | re.ASCII
)
#: Lo que solo puede ser una expresión: una llamada, unos paréntesis o un literal con su charset (``_utf8mb4'a'``).
_EXPRESSION: re.Pattern[str] = re.compile(r"\(|\w+\(.*\)|_\w+'.*'", re.DOTALL)
_BIT_LITERAL: re.Pattern[str] = re.compile(r"b'[01]*'", re.IGNORECASE)


def quote_mariadb_identifier(identifier: str) -> str:
    """Identificador entre backticks (los backticks internos, duplicados)."""
    if not identifier:
        return "``"
    escaped = str(identifier).replace("`", "``")
    return f"`{escaped}`"


def show_create_table_sql(schema: str, table: str) -> str:
    """``SHOW CREATE TABLE`` de ``schema.table``. Los ejecutores no toman por parámetro un ``:x`` entre backticks."""
    return f"SHOW CREATE TABLE {quote_mariadb_identifier(schema)}.{quote_mariadb_identifier(table)}"


def format_mariadb_default(default_value: Any) -> str:
    """Valor de ``DEFAULT`` de MariaDB o MySQL: el literal, entre comillas; la expresión, entre paréntesis.

    MySQL exige los paréntesis salvo en ``CURRENT_TIMESTAMP`` y MariaDB los admite.
    """
    raw = str(default_value)
    if raw.upper() == "NULL":
        return "NULL"
    if _TIMESTAMP.fullmatch(raw) or _BIT_LITERAL.fullmatch(raw):
        return raw
    if _EXPRESSION.match(raw):
        return raw if raw.startswith("(") and raw.endswith(")") else f"({raw})"
    # MariaDB ≥ 10.2.7 devuelve los literales ya entrecomillados ('x', 'it''s'): volver a entrecomillarlos producía
    # '''x'''. MySQL los devuelve sin comillas y siguen el camino de abajo.
    if len(raw) >= 2 and raw.startswith("'") and raw.endswith("'") and "'" not in raw[1:-1].replace("''", ""):
        return raw
    try:
        float(raw)
        return raw
    except ValueError:
        escaped = raw.replace("\\", "\\\\").replace("'", "''")
        return f"'{escaped}'"
