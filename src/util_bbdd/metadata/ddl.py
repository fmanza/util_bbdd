"""DDL de tablas, vistas y routines (E2 de ADR-003).

Vistas y routines salen del modelo neutro del snapshot. Para las tablas, :func:`table_ddl` es el punto de entrada
(9.9.0) y elige el método de cada motor:

- MySQL y MariaDB: ``SHOW CREATE TABLE``, sin el contador de ``AUTO_INCREMENT``; si no está permitido, columnas y clave
  primaria (:func:`mysql_table_ddl`).
- Oracle (``DBMS_METADATA``) y SQLite: el texto que da el motor.
- PostgreSQL y SQL Server: reconstruido desde el catálogo (``Kind.TABLE_DDL``); para muchas tablas, pide ese tipo al
  snapshot y se lee todo el schema con una consulta.
- HSQLDB: reconstruido solo con columnas y clave primaria.
"""

from __future__ import annotations

import logging
import re

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from sqlalchemy.dialects import mssql, mysql, oracle, postgresql, sqlite

from .contracts import CatalogDialect
from .mariadb.common import format_mariadb_default, quote_mariadb_identifier, show_create_table_sql
from .model import ColumnMeta, Kind, PrimaryKeyMeta, RoutineMeta, SchemaSnapshot, TableDdlMeta, ViewMeta
from .source import AsyncCatalogSource, CatalogSource

_DIALECTS: dict[str, Callable[[], Any]] = {
    "postgresql": postgresql.dialect,
    "oracle": oracle.dialect,
    "hsqldb": oracle.dialect,  # las mismas reglas: guarda en mayúsculas lo que no va entre comillas
    "sqlserver": mssql.dialect,
    "sqlite": sqlite.dialect,
    "mysql": mysql.dialect,
    "mariadb": mysql.dialect,
}


def quoted_name(name: str, engine: str | None) -> str:
    """``name``, como está en el catálogo, citado solo si el motor no lo entendería igual sin comillas."""
    if engine not in _DIALECTS:
        return name
    preparer = _DIALECTS[engine]().identifier_preparer
    upper = engine in ("oracle", "hsqldb")
    # El preparer cita todo lo que tenga mayúsculas, y sin comillas solo cambian en PostgreSQL
    plain = name if engine == "postgresql" else name.lower()
    if preparer.quote(plain) == plain and not (upper and name != name.upper()):
        return name
    return str(preparer.quote_identifier(name))


def view_ddl(view: ViewMeta | None, name: str = "", engine: str | None = None) -> str:
    """``CREATE VIEW … AS`` + la definición que guarda el motor (o la sentencia completa si ya la guarda así).

    PostgreSQL, Oracle y MySQL/MariaDB guardan el ``SELECT``; SQL Server y SQLite, la sentencia ``CREATE VIEW``.
    ``""`` si la vista no existe o su definición no está disponible (permisos, ``WITH ENCRYPTION``).

    Args:
        view: Vista leída del catálogo.
        name: Nombre si ``view`` es ``None``.
        engine: Motor, para citar el nombre cuando haga falta; sin él se escribe tal cual (11.2.0).
    """
    definition = (view.definition or "").strip() if view else ""
    if not definition or definition[:6].upper() == "CREATE":
        return definition
    return f"CREATE VIEW {quoted_name(view.name if view else name, engine)} AS\n{definition}"


def routine_ddl(routine: RoutineMeta | None) -> str:
    """Definición completa de una routine (``CREATE …``); ``""`` si no está disponible."""
    return (routine.definition or "").strip() if routine else ""


def mysql_table_ddl(
    table: str, columns: Sequence[ColumnMeta], primary_key: PrimaryKeyMeta | None, *, engine: str = "mariadb"
) -> str:
    """``CREATE TABLE`` de MySQL/MariaDB con columnas (tipo, nulabilidad, default, ``AUTO_INCREMENT``,
    ``ON UPDATE``) y clave primaria; ``""`` si la tabla no tiene columnas.

    No incluye índices, claves foráneas, ``CHECK``, columnas calculadas ni opciones de tabla: para el DDL completo,
    :func:`table_ddl`, que solo recurre a esta función si no puede ejecutar ``SHOW CREATE TABLE``.

    ``engine`` es el motor del que salen las columnas: MariaDB da los textos por defecto con la barra invertida ya
    duplicada y MySQL no (11.2.0).
    """
    if not columns:
        return ""
    definitions = [_mysql_column(column, engine) for column in columns]
    if primary_key and primary_key.columns:
        definitions.append(f"  PRIMARY KEY ({', '.join(quote_mariadb_identifier(c) for c in primary_key.columns)})")
    body = ",\n".join(definitions)
    return f"CREATE TABLE {quote_mariadb_identifier(table)} (\n{body}\n)"


logger: logging.Logger = logging.getLogger(__name__)

_MYSQL = frozenset({"mysql", "mariadb"})
_PARTIAL_KINDS = frozenset({Kind.COLUMNS, Kind.PRIMARY_KEYS})
#: ``) ENGINE=InnoDB AUTO_INCREMENT=42 DEFAULT CHARSET…``: el contador es un dato y cambia con cada carga
_AUTO_INCREMENT = re.compile(r"^(\)[^'\n]*?ENGINE=\w+) AUTO_INCREMENT=\d+", re.MULTILINE)


def _shown(table: str, rows: Sequence[Sequence[Any]]) -> TableDdlMeta:
    text = rows[0][1] if rows else ""
    if isinstance(text, (bytes, bytearray)):
        text = text.decode("utf-8", errors="replace")
    return TableDdlMeta(table, _AUTO_INCREMENT.sub(r"\1", str(text)), "engine")


def _warn_partial(table: str, exc: Exception) -> None:
    logger.warning(
        "SHOW CREATE TABLE de %s fallido (%s); el DDL solo tendrá columnas y clave primaria.", table, type(exc).__name__
    )


def _partial(table: str, snapshot: SchemaSnapshot, engine: str) -> TableDdlMeta:
    text = mysql_table_ddl(table, snapshot.columns(table), snapshot.primary_key(table), engine=engine)
    return TableDdlMeta(table, text, "partial")


def _from_snapshot(dialect: CatalogDialect) -> bool:
    return dialect.query(Kind.TABLE_DDL) is not None


def _native(engine: str, table: str, rows: Sequence[Sequence[Any]]) -> TableDdlMeta:
    return TableDdlMeta(table, native_table_ddl(rows), "partial" if engine == "hsqldb" else "engine")


def table_ddl(source: CatalogSource, table: str, schema: str | None = None) -> TableDdlMeta:
    """``CREATE TABLE`` de una tabla en cualquier motor, con el origen del texto (9.9.0).

    Args:
        source: Lector del catálogo (``CatalogSource.from_engine(engine)`` o ``manager.metadata_source``).
        table: Tabla.
        schema: Schema de la tabla; por defecto, el de la conexión.

    Returns:
        TableDdlMeta: ``text`` es ``""`` si la tabla no existe (en Oracle, el motor lanza ``ORA-31603``). Los índices
        que no son de una clave no están en el texto de Oracle.
    """
    schema = source.dialect.normalize_name(schema) if schema else source.current_schema()
    engine = source.dialect.name
    if engine in _MYSQL:
        try:
            return _shown(table, source.executor.fetch_all(show_create_table_sql(schema, table), {}))
        except Exception as exc:  # sin permiso o tabla inexistente: cada driver lanza la suya
            _warn_partial(table, exc)
            return _partial(table, source.snapshot(schema, kinds=_PARTIAL_KINDS), engine)
    if _from_snapshot(source.dialect):
        found = source.snapshot(schema, kinds={Kind.TABLE_DDL}, tables=[table]).table_ddl(table)
        return found or TableDdlMeta(table, "", "rebuilt")
    sql = native_table_ddl_sql(engine)
    return _native(
        engine, table, source.executor.fetch_all(sql, {"schema": schema, "table_name": table}) if sql else ()
    )


async def atable_ddl(source: AsyncCatalogSource, table: str, schema: str | None = None) -> TableDdlMeta:
    """Variante async de :func:`table_ddl`."""
    schema = source.dialect.normalize_name(schema) if schema else await source.current_schema()
    engine = source.dialect.name
    if engine in _MYSQL:
        try:
            return _shown(table, await source.executor.fetch_all(show_create_table_sql(schema, table), {}))
        except Exception as exc:
            _warn_partial(table, exc)
            return _partial(table, await source.snapshot(schema, kinds=_PARTIAL_KINDS), engine)
    if _from_snapshot(source.dialect):
        found = (await source.snapshot(schema, kinds={Kind.TABLE_DDL}, tables=[table])).table_ddl(table)
        return found or TableDdlMeta(table, "", "rebuilt")
    sql = native_table_ddl_sql(engine)
    params = {"schema": schema, "table_name": table}
    return _native(engine, table, await source.executor.fetch_all(sql, params) if sql else ())


def _mysql_column(column: ColumnMeta, engine: str) -> str:
    parts = [quote_mariadb_identifier(column.name), column.data_type, "NULL" if column.nullable else "NOT NULL"]
    if column.default is not None:
        default = format_mariadb_default(column.default)
        if engine == "mysql" and default.startswith("'"):
            default = default.replace("\\", "\\\\")
        parts.append(f"DEFAULT {default}")
    if column.identity:
        parts.append("auto_increment")
    if column.on_update:
        parts.append(f"on update {column.on_update}")
    return "  " + " ".join(parts)


_NATIVE_TABLE_DDL_SQL: dict[str, str] = {
    "postgresql": (
        "SELECT 'CREATE TABLE ' || quote_ident(n.nspname) || '.' || quote_ident(c.relname) || E' (\\n' || "
        "string_agg('    ' || quote_ident(a.attname) || ' ' || format_type(a.atttypid, a.atttypmod) || CASE "
        "WHEN a.attnotnull THEN ' NOT NULL' ELSE '' END || CASE WHEN ad.adbin IS NOT NULL THEN ' DEFAULT ' "
        "|| pg_get_expr(ad.adbin, ad.adrelid) ELSE '' END, E',\\n' ORDER BY a.attnum) || E'\\n);' AS ddl FROM "
        "pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace JOIN pg_attribute a ON a.attrelid = c.oid "
        "AND a.attnum > 0 AND NOT a.attisdropped LEFT JOIN pg_attrdef ad ON ad.adrelid = a.attrelid AND "
        "ad.adnum = a.attnum WHERE n.nspname = :schema AND c.relname = :table_name AND c.relkind = 'r' GROUP BY "
        "n.nspname, c.relname"
    ),
    "oracle": "SELECT DBMS_METADATA.GET_DDL('TABLE', :table_name, :schema) AS DDL FROM DUAL",
    "sqlserver": (
        "SELECT 'CREATE TABLE [' + s.name + '].[' + t.name + '] (' + STUFF((SELECT ', [' + c.name + '] ' + "
        "UPPER(ty.name) + CASE WHEN ty.name IN ('varchar','char','varbinary','binary') THEN '(' + CASE WHEN "
        "c.max_length = -1 THEN 'MAX' ELSE CAST(c.max_length AS VARCHAR(10)) END + ')' WHEN ty.name IN "
        "('nvarchar','nchar') THEN '(' + CASE WHEN c.max_length = -1 THEN 'MAX' ELSE CAST(c.max_length / 2 "
        "AS VARCHAR(10)) END + ')' WHEN ty.name IN ('decimal','numeric') THEN '(' + CAST(c.precision AS "
        "VARCHAR(10)) + ',' + CAST(c.scale AS VARCHAR(10)) + ')' WHEN ty.name IN "
        "('datetime2','time','datetimeoffset') THEN '(' + CAST(c.scale AS VARCHAR(10)) + ')' ELSE '' END + "
        "CASE WHEN ic.seed_value IS NOT NULL THEN ' IDENTITY(' + CAST(CAST(ic.seed_value AS BIGINT) AS "
        "VARCHAR(30)) + ',' + CAST(CAST(ic.increment_value AS BIGINT) AS VARCHAR(30)) + ')' ELSE '' END + "
        "CASE WHEN dc.definition IS NOT NULL THEN ' DEFAULT ' + dc.definition ELSE '' END + CASE WHEN "
        "c.is_nullable = 1 THEN ' NULL' ELSE ' NOT NULL' END FROM sys.columns c JOIN sys.types ty ON "
        "c.user_type_id = ty.user_type_id LEFT JOIN sys.identity_columns ic ON ic.object_id = c.object_id "
        "AND ic.column_id = c.column_id LEFT JOIN sys.default_constraints dc ON dc.parent_object_id = "
        "c.object_id AND dc.parent_column_id = c.column_id WHERE c.object_id = t.object_id ORDER BY "
        "c.column_id FOR XML PATH(''), TYPE).value('.', 'NVARCHAR(MAX)'), 1, 2, '') + ISNULL((SELECT ', "
        "CONSTRAINT [' + kc.name + '] PRIMARY KEY ' + CASE WHEN i.type = 1 THEN 'CLUSTERED' ELSE "
        "'NONCLUSTERED' END + ' (' + STUFF((SELECT ', [' + cpk.name + ']' + CASE WHEN icpk.is_descending_key "
        "= 1 THEN ' DESC' ELSE ' ASC' END FROM sys.index_columns icpk JOIN sys.columns cpk ON cpk.object_id "
        "= icpk.object_id AND cpk.column_id = icpk.column_id WHERE icpk.object_id = kc.parent_object_id AND "
        "icpk.index_id = kc.unique_index_id AND icpk.key_ordinal > 0 ORDER BY icpk.key_ordinal FOR XML "
        "PATH(''), TYPE).value('.', 'NVARCHAR(MAX)'), 1, 2, '') + ')' FROM sys.key_constraints kc JOIN "
        "sys.indexes i ON i.object_id = kc.parent_object_id AND i.index_id = kc.unique_index_id WHERE "
        "kc.parent_object_id = t.object_id AND kc.type = 'PK'), '') + ISNULL((SELECT STUFF((SELECT ', "
        "CONSTRAINT [' + fk.name + '] FOREIGN KEY (' + STUFF((SELECT ', [' + cp.name + ']' FROM "
        "sys.foreign_key_columns fkc2 JOIN sys.columns cp ON cp.object_id = fkc2.parent_object_id AND "
        "cp.column_id = fkc2.parent_column_id WHERE fkc2.constraint_object_id = fk.object_id ORDER BY "
        "fkc2.constraint_column_id FOR XML PATH(''), TYPE).value('.', 'NVARCHAR(MAX)'), 1, 2, '') + ') "
        "REFERENCES [' + rs.name + '].[' + rt.name + '] (' + STUFF((SELECT ', [' + cr.name + ']' FROM "
        "sys.foreign_key_columns fkc3 JOIN sys.columns cr ON cr.object_id = fkc3.referenced_object_id AND "
        "cr.column_id = fkc3.referenced_column_id WHERE fkc3.constraint_object_id = fk.object_id ORDER BY "
        "fkc3.constraint_column_id FOR XML PATH(''), TYPE).value('.', 'NVARCHAR(MAX)'), 1, 2, '') + ')' + "
        "CASE fk.delete_referential_action WHEN 1 THEN ' ON DELETE CASCADE' WHEN 2 THEN ' ON DELETE SET "
        "NULL' WHEN 3 THEN ' ON DELETE SET DEFAULT' ELSE '' END + CASE fk.update_referential_action WHEN 1 "
        "THEN ' ON UPDATE CASCADE' WHEN 2 THEN ' ON UPDATE SET NULL' WHEN 3 THEN ' ON UPDATE SET DEFAULT' "
        "ELSE '' END FROM sys.foreign_keys fk JOIN sys.tables rt ON rt.object_id = fk.referenced_object_id "
        "JOIN sys.schemas rs ON rs.schema_id = rt.schema_id WHERE fk.parent_object_id = t.object_id ORDER BY "
        "fk.name FOR XML PATH(''), TYPE).value('.', 'NVARCHAR(MAX)'), 1, 0, '')), '') + ')' AS ddl FROM "
        "sys.tables t JOIN sys.schemas s ON s.schema_id = t.schema_id WHERE s.name = :schema AND t.name = "
        ":table_name"
    ),
    "sqlite": "SELECT sql AS ddl FROM sqlite_master WHERE type='table' AND name=:table_name",
    # B-04 (v0.41.1): LISTAGG exige WITHIN GROUP (que además fija el orden de las columnas); el '' de cada CASE va como
    # VARCHAR porque un CASE con literales de distinta longitud es CHAR y rellena con espacios. Solo tablas: el DDL de
    # las vistas sale del snapshot (view_ddl), y INFORMATION_SCHEMA.VIEWS no tiene la columna TEXT.
    "hsqldb": (
        "SELECT 'CREATE TABLE ' || TABLE_NAME || ' (' || LISTAGG(COLUMN_NAME || ' ' || DATA_TYPE || "
        "CASE WHEN CHARACTER_MAXIMUM_LENGTH IS NOT NULL THEN '(' || CHARACTER_MAXIMUM_LENGTH || ')' "
        "ELSE CAST('' AS VARCHAR(1)) END || "
        "CASE WHEN IS_NULLABLE = 'NO' THEN CAST(' NOT NULL' AS VARCHAR(9)) ELSE CAST('' AS VARCHAR(1)) END || "
        "CASE WHEN COLUMN_DEFAULT IS NOT NULL THEN ' DEFAULT ' || COLUMN_DEFAULT ELSE CAST('' AS VARCHAR(1)) END, "
        "', ') WITHIN GROUP (ORDER BY ORDINAL_POSITION) || "
        # Clave primaria (v0.42.0), con las columnas en el orden de la clave, como PostgreSQL y SQL Server
        "COALESCE((SELECT ', CONSTRAINT ' || tc.CONSTRAINT_NAME || ' PRIMARY KEY (' || LISTAGG(k.COLUMN_NAME, ', ') "
        "WITHIN GROUP (ORDER BY k.ORDINAL_POSITION) || ')' FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS tc JOIN "
        "INFORMATION_SCHEMA.KEY_COLUMN_USAGE k ON k.CONSTRAINT_SCHEMA = tc.CONSTRAINT_SCHEMA AND k.CONSTRAINT_NAME = "
        "tc.CONSTRAINT_NAME WHERE tc.TABLE_SCHEMA = :schema AND tc.TABLE_NAME = :table_name AND tc.CONSTRAINT_TYPE = "
        "'PRIMARY KEY' GROUP BY tc.CONSTRAINT_NAME), CAST('' AS VARCHAR(1))) || ')' FROM INFORMATION_SCHEMA.COLUMNS "
        "WHERE TABLE_SCHEMA = :schema AND TABLE_NAME = :table_name GROUP BY TABLE_NAME"
    ),
}


#: Ejecuta SQL de catálogo con ``:nombre`` (``CatalogExecutor.fetch_all``).
FetchAll = Callable[[str, Mapping[str, Any]], Sequence[Sequence[Any]]]


def native_table_ddl_sql(engine: str) -> str | None:
    """SQL que devuelve el ``CREATE TABLE`` de una tabla; ``None`` si el motor no lo tiene.

    En PostgreSQL y SQL Server el texto es incompleto (sin columnas calculadas ni ``CHECK``) y se mantiene por
    compatibilidad: usa :func:`table_ddl` (9.9.0).

    Parámetros ``:schema`` y ``:table_name`` (``:table`` no vale como bind en Oracle: ORA-01745).
    """
    return _NATIVE_TABLE_DDL_SQL.get(engine)


def native_table_ddl(rows: Sequence[Sequence[Any]]) -> str:
    """Texto del DDL leído con :func:`native_table_ddl_sql` (``""`` si la tabla no existe)."""
    value = rows[0][0] if rows and rows[0] else None
    return "" if value is None else str(value)


__all__: list[str] = [
    "FetchAll",
    "atable_ddl",
    "mysql_table_ddl",
    "native_table_ddl",
    "native_table_ddl_sql",
    "routine_ddl",
    "table_ddl",
    "view_ddl",
]
