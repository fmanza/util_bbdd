"""``CREATE TABLE`` de PostgreSQL y SQL Server de todo un schema, con una consulta (``Kind.TABLE_DDL``, 9.9.0).

Ninguno de los dos motores da la sentencia original: se reconstruye desde el catálogo. La consulta devuelve una fila por
pieza (cabecera, columna, columna de una restricción…) y :func:`assemble` las une; así el SQL no agrega textos, que en
SQL Server exige ``FOR XML``. Los nombres salen ya citados (``quote_ident``, ``QUOTENAME``) y, donde el motor da el
texto exacto (``pg_get_constraintdef``, ``pg_get_indexdef``), se usa ese. Lo que SQL Server no deja leer sin permiso
``VIEW DEFINITION`` sale como ``UNKNOWN_EXPRESSION``: esa sentencia no se puede ejecutar sin completarla.

Forma de cada fila: ``(tabla, sección, nombre, orden, cabeza, pieza, medio, pieza2, cola)`` →
``cabeza (piezas) medio (piezas2) cola``. No incluye comentarios, permisos ni triggers.
"""

from __future__ import annotations

import logging

from collections import defaultdict
from collections.abc import Sequence
from typing import Any

from .model import TableDdlMeta
from .sqlserver._definitions import CHECK_TEXT, COMPUTED_TEXT, DEFAULT_TEXT, HAS_DEFAULT, IS_COMPUTED, filter_or_null

logger: logging.Logger = logging.getLogger(__name__)

# Secciones de una tabla, en el orden de la sentencia
_BEFORE, _HEADER, _COLUMN, _PK, _UNIQUE, _CHECK, _FK, _SUFFIX, _AFTER, _LAST = range(10)

_PG_FROM = "FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
_PG_WHERE = "WHERE n.nspname = :schema AND c.relkind IN ('r', 'p'){filter} "
_PG_NAME = "quote_ident(n.nspname) || '.' || quote_ident(c.relname)"
_NULLS = "NULL::text, NULL::text, NULL::text, NULL::text"

#: FK a la propia tabla sobre un índice único sin restricción: solo se puede crear después del índice (11.2.0)
_PG_LATE = (
    "con.confrelid = con.conrelid AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_constraint k "
    "WHERE k.conindid = con.conindid AND k.contype IN ('p', 'u'))"
)

_PG_SERIAL = (
    f"{_PG_FROM}JOIN pg_catalog.pg_depend dep ON dep.refobjid = c.oid AND dep.deptype = 'a' "
    "AND dep.classid = 'pg_catalog.pg_class'::regclass AND dep.refclassid = 'pg_catalog.pg_class'::regclass "
    "JOIN pg_catalog.pg_class s ON s.oid = dep.objid AND s.relkind = 'S' "
    "JOIN pg_catalog.pg_namespace sn ON sn.oid = s.relnamespace "
    f"JOIN pg_catalog.pg_sequence sq ON sq.seqrelid = s.oid {_PG_WHERE}"
)

POSTGRESQL_SQL = (
    # Secuencias propias de una columna (serial): la tabla no se puede crear sin ellas
    f"SELECT c.relname::text, {_BEFORE}, s.relname::text, 0, 'CREATE SEQUENCE IF NOT EXISTS ' "
    "|| quote_ident(sn.nspname) || '.' || quote_ident(s.relname) || ' START WITH ' || sq.seqstart "
    f"|| ' INCREMENT BY ' || sq.seqincrement || ';', {_NULLS} "
    f"{_PG_SERIAL}"
    "UNION ALL "
    # …y sigue siendo de la columna: se borra con ella
    f"SELECT c.relname::text, {_AFTER}, '', dep.refobjsubid, 'ALTER SEQUENCE ' || quote_ident(sn.nspname) || '.' "
    f"|| quote_ident(s.relname) || ' OWNED BY ' || {_PG_NAME} || '.' || quote_ident((SELECT o.attname "
    "FROM pg_catalog.pg_attribute o WHERE o.attrelid = c.oid AND o.attnum = dep.refobjsubid)) || ';', "
    f"{_NULLS} {_PG_SERIAL}"
    "UNION ALL "
    # Cabecera; una partición se declara desde su tabla padre
    f"SELECT c.relname::text, {_HEADER}, '', 0, 'CREATE ' || CASE WHEN c.relpersistence = 'u' THEN 'UNLOGGED ' "
    f"ELSE '' END || 'TABLE ' || {_PG_NAME} || COALESCE(' PARTITION OF ' || quote_ident(pn.nspname) || '.' "
    "|| quote_ident(p.relname), ''), NULL::text, NULL::text, NULL::text, "
    "CASE WHEN p.oid IS NOT NULL THEN pg_catalog.pg_get_expr(c.relpartbound, c.oid) END "
    f"{_PG_FROM}LEFT JOIN pg_catalog.pg_inherits h ON h.inhrelid = c.oid AND c.relispartition "
    "LEFT JOIN pg_catalog.pg_class p ON p.oid = h.inhparent "
    f"LEFT JOIN pg_catalog.pg_namespace pn ON pn.oid = p.relnamespace {_PG_WHERE}"
    "UNION ALL "
    f"SELECT c.relname::text, {_COLUMN}, '', a.attnum, quote_ident(a.attname) || ' ' "
    "|| pg_catalog.format_type(a.atttypid, a.atttypmod) "
    "|| CASE WHEN a.attcollation <> t.typcollation THEN ' COLLATE ' || quote_ident(cn.nspname) || '.' "
    "|| quote_ident(co.collname) ELSE '' END "
    "|| CASE WHEN a.attgenerated <> '' THEN ' GENERATED ALWAYS AS (' || pg_catalog.pg_get_expr(ad.adbin, ad.adrelid) "
    "|| ')' || CASE a.attgenerated WHEN 's' THEN ' STORED' ELSE ' VIRTUAL' END "
    "WHEN a.attidentity <> '' THEN ' GENERATED ' || CASE a.attidentity WHEN 'a' THEN 'ALWAYS' ELSE 'BY DEFAULT' END "
    "|| ' AS IDENTITY' || COALESCE((SELECT ' (START WITH ' || sq.seqstart || ' INCREMENT BY ' || sq.seqincrement "
    "|| ')' FROM pg_catalog.pg_depend dep JOIN pg_catalog.pg_sequence sq ON sq.seqrelid = dep.objid "
    "WHERE dep.refobjid = c.oid AND dep.refobjsubid = a.attnum AND dep.deptype = 'i' "
    "AND dep.classid = 'pg_catalog.pg_class'::regclass AND dep.refclassid = 'pg_catalog.pg_class'::regclass), '') "
    "WHEN ad.adbin IS NOT NULL THEN ' DEFAULT ' || pg_catalog.pg_get_expr(ad.adbin, ad.adrelid) ELSE '' END "
    f"|| CASE WHEN a.attnotnull THEN ' NOT NULL' ELSE '' END, {_NULLS} "
    f"{_PG_FROM}JOIN pg_catalog.pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped "
    "JOIN pg_catalog.pg_type t ON t.oid = a.atttypid "
    "LEFT JOIN pg_catalog.pg_collation co ON co.oid = a.attcollation "
    "LEFT JOIN pg_catalog.pg_namespace cn ON cn.oid = co.collnamespace "
    f"LEFT JOIN pg_catalog.pg_attrdef ad ON ad.adrelid = c.oid AND ad.adnum = a.attnum {_PG_WHERE}"
    "AND NOT c.relispartition "
    "UNION ALL "
    f"SELECT c.relname::text, CASE con.contype WHEN 'p' THEN {_PK} WHEN 'f' THEN "
    f"CASE WHEN {_PG_LATE} THEN {_LAST} ELSE {_FK} END WHEN 'c' THEN {_CHECK} "
    f"ELSE {_UNIQUE} END, con.conname::text, 0, 'CONSTRAINT ' || quote_ident(con.conname) || ' ' "
    f"|| pg_catalog.pg_get_constraintdef(con.oid), {_NULLS} "
    f"{_PG_FROM}JOIN pg_catalog.pg_constraint con ON con.conrelid = c.oid {_PG_WHERE}"
    "AND con.contype IN ('p', 'u', 'c', 'f', 'x') AND (con.conislocal OR NOT c.relispartition) "
    # Copias de una FK hacia una tabla particionada, una por partición, como en ``Kind.FOREIGN_KEYS`` (11.2.0)
    "AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_constraint pc WHERE pc.oid = con.conparentid "
    "AND pc.conrelid = con.conrelid) "
    "UNION ALL "
    f"SELECT c.relname::text, {_SUFFIX}, '', 0, CASE WHEN c.relkind = 'p' THEN ' PARTITION BY ' "
    "|| pg_catalog.pg_get_partkeydef(c.oid) ELSE '' END "
    "|| CASE WHEN c.reloptions IS NOT NULL THEN ' WITH (' || array_to_string(c.reloptions, ', ') || ')' "
    f"ELSE '' END, {_NULLS} {_PG_FROM}{_PG_WHERE}"
    "UNION ALL "
    f"SELECT c.relname::text, {_AFTER}, ic.relname::text, 0, pg_catalog.pg_get_indexdef(i.indexrelid) || ';', "
    f"{_NULLS} {_PG_FROM}JOIN pg_catalog.pg_index i ON i.indrelid = c.oid "
    f"JOIN pg_catalog.pg_class ic ON ic.oid = i.indexrelid {_PG_WHERE}AND NOT ic.relispartition "
    # ``conindid`` de una FK es el índice de la clave a la que apunta: con una FK a la propia tabla, no es suyo
    "AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_constraint x WHERE x.conindid = i.indexrelid AND x.conrelid = c.oid "
    "AND x.contype IN ('p', 'u', 'x'))"
)


def _t(expression: str) -> str:
    """Texto con la collation de la base: las vistas ``sys`` tienen otra y ``UNION`` no las mezcla."""
    return f"CAST({expression} AS NVARCHAR(MAX)) COLLATE DATABASE_DEFAULT"


def _ms_row(section: int | str, name: str, order: str, *texts: str) -> str:
    padded = [*texts, *["NULL"] * (5 - len(texts))]
    return f"SELECT {_t('t.name')}, {section}, {_t(name)}, {order}, " + ", ".join(_t(x) for x in padded) + " "


_MS_FROM = "FROM sys.tables t JOIN sys.schemas s ON s.schema_id = t.schema_id "
_MS_WHERE = "WHERE s.name = :schema AND t.is_ms_shipped = 0{filter} "
_MS_NAME = "QUOTENAME(s.name) + '.' + QUOTENAME(t.name)"
_MS_TYPE = (
    "CASE WHEN ty.is_user_defined = 1 THEN QUOTENAME(SCHEMA_NAME(ty.schema_id)) + '.' + QUOTENAME(ty.name) "
    "WHEN ty.name = 'sysname' THEN 'sysname' ELSE UPPER(ty.name) END + CASE WHEN ty.is_user_defined = 1 THEN '' "
    "WHEN ty.name IN ('varchar', 'char', 'varbinary', 'binary') THEN '(' + CASE WHEN c.max_length = -1 THEN 'MAX' "
    "ELSE CAST(c.max_length AS VARCHAR(10)) END + ')' "
    "WHEN ty.name IN ('nvarchar', 'nchar') THEN '(' + CASE WHEN c.max_length = -1 THEN 'MAX' "
    "ELSE CAST(c.max_length / 2 AS VARCHAR(10)) END + ')' "
    "WHEN ty.name IN ('decimal', 'numeric') THEN '(' + CAST(c.precision AS VARCHAR(10)) + ',' "
    "+ CAST(c.scale AS VARCHAR(10)) + ')' "
    "WHEN ty.name IN ('datetime2', 'time', 'datetimeoffset') THEN '(' + CAST(c.scale AS VARCHAR(10)) + ')' ELSE '' END"
)
_MS_COLUMN = (
    f"QUOTENAME(c.name) + CASE WHEN {IS_COMPUTED} THEN ' AS ' + {COMPUTED_TEXT} "
    "+ CASE WHEN cc.is_persisted = 1 THEN ' PERSISTED' + CASE WHEN c.is_nullable = 0 THEN ' NOT NULL' ELSE '' END "
    f"ELSE '' END ELSE ' ' + {_MS_TYPE} "
    "+ CASE WHEN c.collation_name <> CAST(DATABASEPROPERTYEX(DB_NAME(), 'Collation') AS sysname) "
    "AND ty.is_user_defined = 0 THEN ' COLLATE ' + c.collation_name ELSE '' END "
    "+ CASE WHEN ic.object_id IS NOT NULL THEN ' IDENTITY(' + CAST(CAST(ic.seed_value AS DECIMAL(38, 0)) "
    "AS VARCHAR(40)) + ',' + CAST(CAST(ic.increment_value AS DECIMAL(38, 0)) AS VARCHAR(40)) + ')' ELSE '' END "
    # Un DEFAULT enlazado (sp_bindefault) no tiene fila en dc: sale sin nombre
    f"+ CASE WHEN {HAS_DEFAULT} THEN CASE WHEN dc.is_system_named = 0 THEN ' CONSTRAINT ' + QUOTENAME(dc.name) "
    f"ELSE '' END + ' DEFAULT ' + {DEFAULT_TEXT} ELSE '' END "
    "+ CASE WHEN c.is_nullable = 1 THEN ' NULL' ELSE ' NOT NULL' END END"
)
_MS_RULE = (
    "CASE {column} WHEN 1 THEN ' ON {event} CASCADE' WHEN 2 THEN ' ON {event} SET NULL' "
    "WHEN 3 THEN ' ON {event} SET DEFAULT' ELSE '' END"
)
_MS_RULES = (
    _MS_RULE.format(column="fk.delete_referential_action", event="DELETE")
    + " + "
    + _MS_RULE.format(column="fk.update_referential_action", event="UPDATE")
)
_MS_KEY = "QUOTENAME(c.name) + CASE WHEN ic.is_descending_key = 1 THEN ' DESC' ELSE '' END"

SQLSERVER_SQL = (
    _ms_row(_HEADER, "''", "0", f"'CREATE TABLE ' + {_MS_NAME}")
    + _MS_FROM
    + _MS_WHERE
    + "UNION ALL "
    + _ms_row(_COLUMN, "''", "c.column_id", _MS_COLUMN)
    + _MS_FROM
    + "JOIN sys.columns c ON c.object_id = t.object_id JOIN sys.types ty ON ty.user_type_id = c.user_type_id "
    "LEFT JOIN sys.identity_columns ic ON ic.object_id = c.object_id AND ic.column_id = c.column_id "
    "LEFT JOIN sys.computed_columns cc ON cc.object_id = c.object_id AND cc.column_id = c.column_id "
    "LEFT JOIN sys.default_constraints dc ON dc.object_id = c.default_object_id "
    + _MS_WHERE
    + "UNION ALL "
    + _ms_row(
        f"CASE kc.type WHEN 'PK' THEN {_PK} ELSE {_UNIQUE} END",
        "kc.name",
        "ic.key_ordinal",
        "'CONSTRAINT ' + QUOTENAME(kc.name) + CASE kc.type WHEN 'PK' THEN ' PRIMARY KEY ' ELSE ' UNIQUE ' END + i.type_desc",
        _MS_KEY,
    )
    + _MS_FROM
    + "JOIN sys.key_constraints kc ON kc.parent_object_id = t.object_id "
    "JOIN sys.indexes i ON i.object_id = t.object_id AND i.index_id = kc.unique_index_id "
    "JOIN sys.index_columns ic ON ic.object_id = i.object_id AND ic.index_id = i.index_id AND ic.key_ordinal > 0 "
    "JOIN sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id "
    + _MS_WHERE
    + "UNION ALL "
    + _ms_row(_CHECK, "ck.name", "0", f"'CONSTRAINT ' + QUOTENAME(ck.name) + ' CHECK ' + {CHECK_TEXT}")
    + _MS_FROM
    + "JOIN sys.check_constraints ck ON ck.parent_object_id = t.object_id "
    + _MS_WHERE
    + "UNION ALL "
    + _ms_row(
        # Como ``_PG_LATE``: ``key_index_id`` es el índice de la clave referenciada
        "CASE WHEN fk.referenced_object_id = fk.parent_object_id AND EXISTS (SELECT 1 FROM sys.indexes ki "
        "WHERE ki.object_id = fk.referenced_object_id AND ki.index_id = fk.key_index_id "
        f"AND ki.is_primary_key = 0 AND ki.is_unique_constraint = 0) THEN {_LAST} ELSE {_FK} END",
        "fk.name",
        "fkc.constraint_column_id",
        "'CONSTRAINT ' + QUOTENAME(fk.name) + ' FOREIGN KEY'",
        "QUOTENAME(pc.name)",
        "' REFERENCES ' + QUOTENAME(rs.name) + '.' + QUOTENAME(rt.name)",
        "QUOTENAME(rc.name)",
        _MS_RULES,
    )
    + _MS_FROM
    + "JOIN sys.foreign_keys fk ON fk.parent_object_id = t.object_id "
    "JOIN sys.foreign_key_columns fkc ON fkc.constraint_object_id = fk.object_id "
    "JOIN sys.columns pc ON pc.object_id = fkc.parent_object_id AND pc.column_id = fkc.parent_column_id "
    # LEFT: la tabla referenciada puede no verse; :func:`assemble` quita esa FK y avisa (11.1.0)
    "LEFT JOIN sys.tables rt ON rt.object_id = fk.referenced_object_id "
    "LEFT JOIN sys.schemas rs ON rs.schema_id = rt.schema_id "
    "LEFT JOIN sys.columns rc ON rc.object_id = fkc.referenced_object_id AND rc.column_id = fkc.referenced_column_id "
    + _MS_WHERE
    + "UNION ALL "
    + _ms_row(
        _AFTER,
        "i.name",
        "CASE WHEN ic.is_included_column = 1 THEN 1000 + ic.index_column_id ELSE ic.key_ordinal END",
        "'CREATE ' + CASE WHEN i.is_unique = 1 THEN 'UNIQUE ' ELSE '' END + i.type_desc + ' INDEX ' "
        f"+ QUOTENAME(i.name) + ' ON ' + {_MS_NAME}",
        f"CASE WHEN ic.is_included_column = 0 THEN {_MS_KEY} END",
        "' INCLUDE'",
        "CASE WHEN ic.is_included_column = 1 THEN QUOTENAME(c.name) END",
        f"ISNULL(' WHERE ' + {filter_or_null('i')}, '') + ';'",
    )
    + _MS_FROM
    + "JOIN sys.indexes i ON i.object_id = t.object_id AND i.type IN (1, 2) AND i.is_hypothetical = 0 "
    "AND i.is_primary_key = 0 AND i.is_unique_constraint = 0 "
    "JOIN sys.index_columns ic ON ic.object_id = i.object_id AND ic.index_id = i.index_id "
    "AND (ic.key_ordinal > 0 OR ic.is_included_column = 1) "
    "JOIN sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id " + _MS_WHERE
)


def _render(rows: list[Sequence[Any]]) -> str:
    """Una pieza de la sentencia a partir de sus filas (una por columna en restricciones e índices)."""
    _, _, _, _, head, _, middle, _, tail = rows[0]
    keys = [str(r[5]) for r in rows if r[5] is not None]
    others = [str(r[7]) for r in rows if r[7] is not None]
    text = str(head)
    if keys:
        text += f" ({', '.join(keys)})"
    if others:
        text += f"{middle} ({', '.join(others)})"
    return text + str(tail or "")


def _table_text(rows: list[Sequence[Any]]) -> str:
    pieces: dict[tuple[int, str, int], list[Sequence[Any]]] = defaultdict(list)
    for row in sorted(rows, key=lambda r: (int(r[1]), str(r[2]), int(r[3]))):
        section = int(row[1])
        pieces[(section, str(row[2]), int(row[3]) if section == _COLUMN or not row[2] else 0)].append(row)
    sections: dict[int, list[str]] = defaultdict(list)
    bound = ""
    for (section, _, _), group in pieces.items():
        if section == _HEADER and group[0][8]:  # partición: «FOR VALUES …» va detrás de las restricciones
            bound = f" {group[0][8]}"
            sections[section].append(str(group[0][4]))
        else:
            sections[section].append(_render(group))
    body = [line for section in range(_COLUMN, _SUFFIX) for line in sections[section]]
    columns = " (\n" + ",\n".join(f"    {line}" for line in body) + "\n)" if body else "" if bound else " ()"
    create = f"{sections[_HEADER][0]}{columns}{bound}{''.join(sections[_SUFFIX])};"
    name = sections[_HEADER][0].split("TABLE ", 1)[1]
    late = [f"ALTER TABLE {name} ADD {line};" for line in sections[_LAST]]
    return "\n".join([*sections[_BEFORE], create, *sections[_AFTER], *late])


def assemble(rows: Sequence[Sequence[Any]]) -> list[TableDdlMeta]:
    """Filas de ``POSTGRESQL_SQL`` o ``SQLSERVER_SQL`` → un ``CREATE TABLE`` por tabla."""
    tables: dict[str, list[Sequence[Any]]] = defaultdict(list)
    hidden: dict[str, None] = {}
    for row in rows:
        # FK de SQL Server (con pieza: las de PostgreSQL llegan enteras) sin tabla referenciada
        if int(row[1]) in (_FK, _LAST) and row[5] is not None and row[6] is None:
            hidden[f"{row[0]}.{row[2]}"] = None
            continue
        tables[str(row[0])].append(row)
    if hidden:
        logger.warning(
            "%d claves foráneas apuntan a tablas que el usuario no puede ver y no salen en el CREATE TABLE: %s",
            len(hidden),
            ", ".join([*hidden][:10]) + ("…" if len(hidden) > 10 else ""),
        )
    return [
        TableDdlMeta(name, _table_text(group), "rebuilt")
        for name, group in sorted(tables.items())
        if any(int(r[1]) == _HEADER for r in group)
    ]


__all__: list[str] = ["POSTGRESQL_SQL", "SQLSERVER_SQL", "assemble"]
