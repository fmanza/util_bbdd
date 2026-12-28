"""Entrecomillado de identificadores según el dialecto de un engine.

Lo usan ``bulk`` (``pk_sync``) y ``dump`` (``_sql_utils``, ``_constraints``, ``_indexes``, ``orchestrator``).
"""

from __future__ import annotations

import re

from sqlalchemy import Engine, TextClause, text


def quote_identifier(name: str, engine: Engine) -> str:
    """Devuelve el identificador ``name`` entrecomillado según el dialecto del engine."""
    return engine.dialect.identifier_preparer.quote(name)


def quote_table(table: str, schema: str | None, engine: Engine) -> str:
    """Devuelve ``table`` entrecomillado con prefijo de schema opcional."""
    if schema:
        return f"{quote_identifier(schema, engine)}.{quote_identifier(table, engine)}"
    return quote_identifier(table, engine)


def escape_colons(sql: str) -> str:
    """``sql`` para ``text()`` sin que un ``:`` de un nombre citado (``"imp :eur"``) se tome por un parámetro (11.2.0)."""
    return sql.replace(":", "\\:")


def plain_text(sql: str) -> TextClause:
    """``text()`` de una sentencia sin parámetros."""
    return text(escape_colons(sql))


#: Un identificador citado: ``"a"``, `` `a` `` o ``[a]``, con su comilla de cierre duplicada dentro.
_QUOTED_NAME = re.compile(r'"(?:[^"]|"")*"|`(?:[^`]|``)*`|\[(?:[^\]]|\]\])*\]')


def text_with_params(sql: str) -> TextClause:
    """``text()`` de una sentencia con parámetros ``:nombre``: los dos puntos de un nombre citado no son uno (11.2.0)."""
    return text(_QUOTED_NAME.sub(lambda match: escape_colons(match.group()), sql) if ":" in sql else sql)


__all__: list[str] = ["escape_colons", "plain_text", "quote_identifier", "quote_table", "text_with_params"]
