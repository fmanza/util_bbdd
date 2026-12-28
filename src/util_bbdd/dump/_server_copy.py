"""Copia de una tabla dentro del servidor con ``INSERT … SELECT`` (L2.1 de la ola 15, P-00).

Cuando el origen y el destino del volcado están en el mismo servidor (otro esquema u otra base de datos visible desde la
conexión del destino), las filas no tienen por qué pasar por Python: un ``INSERT INTO destino (…) SELECT … FROM origen``
las copia en el servidor. Es opt-in (``DumpConfig(server_side_copy="auto")``) y conservador:

- Solo con el mismo motor en los dos lados (PostgreSQL, MySQL/MariaDB, SQL Server, Oracle).
- Solo si se demuestra que los dos lados son el mismo servidor (``_same_server``, D-1, 9.6.0): con el mismo nombre de
  tabla en otro servidor, la sonda acertaba y el destino se copiaba sobre sí mismo.
- El origen va con su base de datos (MySQL/MariaDB y SQL Server): sin ella se leía la tabla de la base del destino.
- Antes de cada tabla, una sonda ``SELECT … FROM origen WHERE 1=0`` por la conexión del destino: si falla (sin permiso,
  otra base de datos no visible), la tabla va por la vía normal.
- Si el ``INSERT … SELECT`` falla, se deshace y la tabla va por la vía normal (que dará el mismo error con su detalle, o
  lo resolverá fila a fila con ``on_error="isolate"``).
- Identidad: PostgreSQL con ``OVERRIDING SYSTEM VALUE`` (como la vía normal del volcado); SQL Server con
  ``SET IDENTITY_INSERT``; Oracle con una identidad ``ALWAYS`` no se puede copiar así (vía normal).
"""

from __future__ import annotations

import logging

from collections.abc import Sequence
from typing import Any

from sqlalchemy import Engine, Table
from sqlalchemy.exc import SQLAlchemyError

from ..bulk._support.sql_helpers import should_wrap_identity_insert
from ._sql_utils import plain_text

#: Motores en los que se intenta la copia en el servidor.
SERVER_COPY_DIALECTS: frozenset[str] = frozenset({"postgresql", "mysql", "mariadb", "mssql", "oracle"})

_log = logging.getLogger("util_bbdd.dump.server_copy")


def same_dialect(source: Engine, target: Engine) -> bool:
    """El origen y el destino usan el mismo motor y es uno de :data:`SERVER_COPY_DIALECTS`."""
    name = target.dialect.name
    return name in SERVER_COPY_DIALECTS and source.dialect.name == name


def copy_table(
    target: Engine,
    table: Table,
    source_qualified: str,
    source_cols: Sequence[str],
    target_cols: Sequence[str],
) -> int | None:
    """Copia ``source_qualified`` en ``table`` con un ``INSERT … SELECT`` en una transacción del destino.

    Args:
        target: Engine del destino (la conexión que ejecuta la copia).
        table: Tabla destino reflejada (identidad y nombre citado).
        source_qualified: Tabla origen ya citada y cualificada con su esquema, en el dialecto del destino.
        source_cols: Columnas del origen ya citadas, en el orden de ``target_cols``.
        target_cols: Columnas del destino (sin citar), las que se insertan.

    Returns:
        Filas copiadas, o ``None`` si la tabla no se puede copiar en el servidor (la sonda falla, una identidad
        ``ALWAYS`` de Oracle o el ``INSERT`` falla); entonces no se ha escrito nada.
    """
    dialect = target.dialect
    if dialect.name == "oracle" and any(
        getattr(getattr(table.c[c], "identity", None), "always", False) for c in target_cols
    ):
        return None
    preparer = dialect.identifier_preparer
    target_quoted = preparer.format_table(table)
    cols_sql = ", ".join(preparer.quote(c) for c in target_cols)
    select_sql = f"SELECT {', '.join(source_cols)} FROM {source_qualified}"
    overriding = ""
    if dialect.name == "postgresql" and any(getattr(table.c[c], "identity", None) is not None for c in target_cols):
        overriding = " OVERRIDING SYSTEM VALUE"
    wrap_identity = should_wrap_identity_insert(table, list(target_cols), dialect)
    try:
        with target.begin() as conn:
            conn.execute(plain_text(f"{select_sql} WHERE 1=0")).close()
            if wrap_identity:
                conn.execute(plain_text(f"SET IDENTITY_INSERT {target_quoted} ON"))
            try:
                result = conn.execute(plain_text(f"INSERT INTO {target_quoted} ({cols_sql}){overriding} {select_sql}"))
                rows = int(result.rowcount) if result.rowcount is not None else -1
            finally:
                if wrap_identity:
                    _identity_off(conn, target_quoted)
    except SQLAlchemyError as exc:
        _log.info("%s: sin copia en el servidor (%s); va por la vía normal", table.name, _first_line(exc))
        return None
    return rows


def _identity_off(conn: Any, target_quoted: str) -> None:
    try:
        conn.execute(plain_text(f"SET IDENTITY_INSERT {target_quoted} OFF"))
    except SQLAlchemyError:  # la transacción ya está abortada: el rollback lo deja como estaba
        _log.debug("SET IDENTITY_INSERT OFF tras un error", exc_info=True)


def _first_line(exc: BaseException) -> str:
    return str(exc).splitlines()[0] if str(exc) else type(exc).__name__


__all__: list[str] = ["SERVER_COPY_DIALECTS", "copy_table", "same_dialect"]
