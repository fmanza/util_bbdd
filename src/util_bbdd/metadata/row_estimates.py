"""Filas estimadas por tabla desde las estadísticas del catálogo, sin ``COUNT(*)`` (9.1.0, D-03 de la ola 15).

Una consulta por llamada y motor (ADR-003: el SQL de catálogo solo vive en ``metadata/``):

| Motor | Fuente | Sin estadísticas |
|---|---|---|
| PostgreSQL | ``pg_class.reltuples`` (tablas y particionadas) | ``-1`` (PostgreSQL 14+) → ``None`` |
| Oracle | ``ALL_TABLES.NUM_ROWS`` | ``NULL`` → ``None`` |
| SQL Server | ``sys.partitions.rows`` del heap o índice clustered | siempre hay valor (lo mantiene el motor) |
| MariaDB/MySQL | ``information_schema.TABLES.TABLE_ROWS`` (InnoDB: estimación) | ``NULL`` → ``None`` |
| SQLite, HSQLDB y el resto | — | ``None`` |

El valor es una **estimación**: puede estar desfasado tanto como las últimas estadísticas (``ANALYZE``,
``DBMS_STATS``…). Sirve para ordenar, avisar o mostrar «≈ N filas», no para verificar una carga.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from sqlalchemy import Engine, text

_SQL: dict[str, str] = {
    "postgresql": (
        "SELECT c.relname, c.reltuples FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = COALESCE(:schema, current_schema()) AND c.relkind IN ('r', 'p')"
    ),
    "oracle": "SELECT table_name, num_rows FROM all_tables WHERE owner = COALESCE(:schema, USER)",
    "mssql": (
        "SELECT t.name, SUM(p.rows) FROM sys.tables t JOIN sys.schemas s ON s.schema_id = t.schema_id "
        "JOIN sys.partitions p ON p.object_id = t.object_id AND p.index_id IN (0, 1) "
        "WHERE s.name = COALESCE(:schema, SCHEMA_NAME()) GROUP BY t.name"
    ),
    "mysql": (
        "SELECT CONVERT(table_name USING utf8mb4), table_rows FROM information_schema.TABLES "
        "WHERE table_schema = COALESCE(:schema, DATABASE()) AND table_type = 'BASE TABLE'"
    ),
}
_SQL["mariadb"] = _SQL["mysql"]


def estimate_row_counts(engine: Engine, schema: str | None, tables: Iterable[str]) -> dict[str, int | None]:
    """Filas estimadas de ``tables`` según las estadísticas del catálogo, sin recorrer las tablas.

    Args:
        engine: Engine de SQLAlchemy del motor.
        schema: Schema (owner en Oracle, base de datos en MariaDB/MySQL); ``None`` = el de la conexión.
        tables: Nombres de las tablas, como los devuelve la reflexión (se comparan sin distinguir mayúsculas).

    Returns:
        ``{tabla: filas}`` con las claves tal como llegaron en ``tables``; ``None`` si el motor no tiene estimación o
        la tabla no tiene estadísticas (o no está en el catálogo).

    Example:
        >>> estimate_row_counts(engine, "ventas", ["pedidos", "clientes"])  # doctest: +SKIP
        {'pedidos': 1203311, 'clientes': None}
    """
    wanted = list(tables)
    sql = _SQL.get(engine.dialect.name)
    if sql is None or not wanted:
        return dict.fromkeys(wanted)
    owner = schema.upper() if schema and engine.dialect.name == "oracle" else schema
    with engine.connect() as conn:
        rows = conn.execute(text(sql), {"schema": owner}).all()
    found: dict[str, int | None] = {str(name).lower(): _rows(value) for name, value in rows}
    return {table: found.get(table.lower()) for table in wanted}


def _rows(value: Any) -> int | None:
    if value is None:
        return None
    rows = int(value)
    return rows if rows >= 0 else None


__all__: list[str] = ["estimate_row_counts"]
