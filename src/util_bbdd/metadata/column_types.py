"""Tipos de columna del catálogo que la reflexión de SQLAlchemy no da (9.1.0, ola 15).

ADR-003: el SQL de catálogo solo vive en ``metadata/``. Dos lecturas puntuales, una consulta por tabla:

- :func:`pg_type_oids`: OID del tipo de cada columna de PostgreSQL, para ``COPY … FORMAT BINARY`` de ``bulk`` (L2.4).
- :func:`oracle_data_types`: ``DATA_TYPE`` de ``ALL_TAB_COLUMNS`` de Oracle, para las columnas que SQLAlchemy refleja
  como ``NullType`` (p. ej. ``INTERVAL YEAR(2) TO MONTH``) y que ``dump`` lee con una proyección (L3.1).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

_PG_OIDS_SQL = (
    "SELECT attname, atttypid FROM pg_attribute WHERE attrelid = %(t)s::regclass AND attnum > 0 AND NOT attisdropped"
)
_ORACLE_TYPES_SQL = (
    "SELECT column_name, data_type FROM all_tab_columns WHERE table_name = :t AND owner = COALESCE(:o, USER)"
)


def pg_type_oids(connection: Any, quoted_table: str) -> dict[str, int]:
    """``{columna: OID del tipo}`` de la tabla ``quoted_table`` (nombre ya citado) en la conexión de PostgreSQL dada.

    Usa ``exec_driver_sql`` en la conexión del llamador: la lee dentro de su transacción.
    """
    result = connection.exec_driver_sql(_PG_OIDS_SQL, {"t": quoted_table})
    return {str(name): int(oid) for name, oid in result}


def oracle_data_types(engine: Engine, schema: str | None, table: str) -> dict[str, str]:
    """``{columna en minúsculas: DATA_TYPE}`` de una tabla de Oracle; vacío si el catálogo no responde.

    ``schema`` ``None`` es el usuario de la conexión. Los nombres se buscan en mayúsculas (identificadores sin citar).
    """
    params = {"t": table.upper(), "o": schema.upper() if schema else None}
    try:
        with engine.connect() as conn:
            return {str(name).lower(): str(kind) for name, kind in conn.execute(text(_ORACLE_TYPES_SQL), params)}
    except SQLAlchemyError:
        return {}


__all__: list[str] = ["oracle_data_types", "pg_type_oids"]
