"""Triggers, secuencias y recuento de objetos sin modelo propio, por motor (9.9.0).

Los usa ``doc`` para documentarlos o, al menos, decir que existen. Todas las consultas de un tipo devuelven las mismas
columnas, así que el parseo es común (:class:`SchemaObjectsParser`); cada ``CatalogDialect`` toma su SQL de aquí.

- Triggers: ``(tabla o vista, nombre, momento, eventos, activo 0/1)``; en SQLite, momento y eventos salen de la sentencia.
- Código de los triggers: ``(tabla, nombre, texto)``, en consulta aparte: solo se lee si se pide.
- Secuencias: ``(nombre, inicio, incremento, tipo, columna propietaria)``, sin las internas de columnas identidad.
- Recuentos: ``(código, número)``; número nulo si el motor no permite saberlo.
"""

from __future__ import annotations

import re

from collections.abc import Sequence
from typing import Any

from ._table_ddl import assemble
from .model import ObjectCountMeta, SequenceMeta, TableDdlMeta, TriggerMeta, TriggerSourceMeta


def _counts(**queries: str) -> str:
    return " UNION ALL ".join(f"SELECT '{code}', {sql}" for code, sql in queries.items())


_PG_NS = "JOIN pg_catalog.pg_namespace n ON n.oid = {} WHERE n.nspname = :schema"
_PG_TRIGGER_FROM = (
    "FROM pg_catalog.pg_trigger t JOIN pg_catalog.pg_class c ON c.oid = t.tgrelid "
    + _PG_NS.format("c.relnamespace")
    + " AND NOT t.tgisinternal ORDER BY c.relname, t.tgname"
)
_PG_EVENTS = " || ".join(
    f"CASE WHEN t.tgtype & {bit} <> 0 THEN ' {event}' ELSE '' END"
    for bit, event in ((4, "INSERT"), (16, "UPDATE"), (8, "DELETE"), (32, "TRUNCATE"))
)
_MS_TRIGGER_FROM = (
    "FROM sys.triggers tr JOIN sys.objects o ON o.object_id = tr.parent_id JOIN sys.schemas s "
    "ON s.schema_id = o.schema_id WHERE s.name = :schema AND tr.is_ms_shipped = 0 ORDER BY o.name, tr.name"
)
_IS_TRIGGERS = "FROM information_schema.TRIGGERS WHERE EVENT_OBJECT_SCHEMA = :schema"
# Solo se lee ``main``, como en ``sqlite/catalog.py``: los de una base adjunta no son los suyos (11.2.0)
_LITE_TRIGGERS = "FROM sqlite_master WHERE type = 'trigger' AND :schema = 'main'"
_HS_TRIGGERS = "FROM INFORMATION_SCHEMA.TRIGGERS WHERE EVENT_OBJECT_SCHEMA = :schema"

TRIGGERS_SQL: dict[str, str] = {
    "postgresql": (
        "SELECT c.relname, t.tgname, CASE WHEN t.tgtype & 2 <> 0 THEN 'BEFORE' WHEN t.tgtype & 64 <> 0 "
        f"THEN 'INSTEAD OF' ELSE 'AFTER' END, {_PG_EVENTS}, CASE WHEN t.tgenabled = 'D' THEN 0 ELSE 1 END "
        + _PG_TRIGGER_FROM
    ),
    "mysql": (
        "SELECT EVENT_OBJECT_TABLE, TRIGGER_NAME, ACTION_TIMING, EVENT_MANIPULATION, 1 "
        f"{_IS_TRIGGERS} ORDER BY EVENT_OBJECT_TABLE, TRIGGER_NAME"
    ),
    "sqlserver": (
        "SELECT o.name, tr.name, CASE WHEN tr.is_instead_of_trigger = 1 THEN 'INSTEAD OF' ELSE 'AFTER' END, "
        "(SELECT te.type_desc + ' ' FROM sys.trigger_events te WHERE te.object_id = tr.object_id ORDER BY te.type "
        "FOR XML PATH('')), CASE WHEN tr.is_disabled = 1 THEN 0 ELSE 1 END " + _MS_TRIGGER_FROM
    ),
    "oracle": (
        "SELECT table_name, trigger_name, trigger_type, triggering_event, DECODE(status, 'ENABLED', 1, 0) "
        "FROM all_triggers WHERE table_owner = :schema AND base_object_type IN ('TABLE', 'VIEW') "
        "AND trigger_name NOT LIKE 'BIN$%' ORDER BY table_name, trigger_name"
    ),
    "sqlite": f"SELECT tbl_name, name, NULL, sql, 1 {_LITE_TRIGGERS} ORDER BY tbl_name, name",
    "hsqldb": (
        "SELECT EVENT_OBJECT_TABLE, TRIGGER_NAME, ACTION_TIMING, EVENT_MANIPULATION, 1 "
        f"{_HS_TRIGGERS} ORDER BY EVENT_OBJECT_TABLE, TRIGGER_NAME"
    ),
}
TRIGGERS_SQL["mariadb"] = TRIGGERS_SQL["mysql"]

TRIGGER_SOURCES_SQL: dict[str, str] = {
    "postgresql": "SELECT c.relname, t.tgname, pg_catalog.pg_get_triggerdef(t.oid) " + _PG_TRIGGER_FROM,
    "mysql": (
        "SELECT EVENT_OBJECT_TABLE, TRIGGER_NAME, CONVERT(ACTION_STATEMENT USING utf8mb4) "
        f"{_IS_TRIGGERS} ORDER BY EVENT_OBJECT_TABLE, TRIGGER_NAME"
    ),
    "sqlserver": "SELECT o.name, tr.name, OBJECT_DEFINITION(tr.object_id) " + _MS_TRIGGER_FROM,
    "oracle": (
        "SELECT table_name, trigger_name, trigger_body FROM all_triggers WHERE table_owner = :schema "
        "AND base_object_type IN ('TABLE', 'VIEW') AND trigger_name NOT LIKE 'BIN$%' ORDER BY table_name, trigger_name"
    ),
    "sqlite": f"SELECT tbl_name, name, sql {_LITE_TRIGGERS} ORDER BY tbl_name, name",
    "hsqldb": (
        "SELECT EVENT_OBJECT_TABLE, TRIGGER_NAME, ACTION_STATEMENT "
        f"{_HS_TRIGGERS} ORDER BY EVENT_OBJECT_TABLE, TRIGGER_NAME"
    ),
}
TRIGGER_SOURCES_SQL["mariadb"] = TRIGGER_SOURCES_SQL["mysql"]

SEQUENCES_SQL: dict[str, str] = {
    "postgresql": (
        "SELECT s.relname, sq.seqstart, sq.seqincrement, pg_catalog.format_type(sq.seqtypid, NULL), "
        "oc.relname || '.' || a.attname FROM pg_catalog.pg_sequence sq "
        "JOIN pg_catalog.pg_class s ON s.oid = sq.seqrelid "
        "LEFT JOIN pg_catalog.pg_depend d ON d.objid = s.oid AND d.deptype IN ('a', 'i') "
        "AND d.classid = 'pg_catalog.pg_class'::regclass AND d.refclassid = 'pg_catalog.pg_class'::regclass "
        "LEFT JOIN pg_catalog.pg_class oc ON oc.oid = d.refobjid "
        "LEFT JOIN pg_catalog.pg_attribute a ON a.attrelid = d.refobjid AND a.attnum = d.refobjsubid "
        + _PG_NS.format("s.relnamespace")
        + " AND COALESCE(d.deptype, 'a') <> 'i' ORDER BY s.relname"
    ),
    "sqlserver": (
        "SELECT q.name, CAST(q.start_value AS DECIMAL(38, 0)), CAST(q.increment AS DECIMAL(38, 0)), "
        "TYPE_NAME(q.user_type_id), NULL FROM sys.sequences q JOIN sys.schemas s ON s.schema_id = q.schema_id "
        "WHERE s.name = :schema ORDER BY q.name"
    ),
    # Oracle no guarda el valor inicial (DBMS_METADATA escribe el siguiente)
    "oracle": (
        "SELECT sequence_name, NULL, increment_by, NULL, NULL FROM all_sequences WHERE sequence_owner = :schema "
        "AND sequence_name NOT LIKE 'ISEQ$$%' ORDER BY sequence_name"
    ),
    # MariaDB no da inicio ni incremento en una vista común a todas sus versiones
    "mariadb": (
        "SELECT TABLE_NAME, NULL, NULL, NULL, NULL FROM information_schema.TABLES WHERE TABLE_SCHEMA = :schema "
        "AND TABLE_TYPE = 'SEQUENCE' ORDER BY TABLE_NAME"
    ),
    "hsqldb": (
        "SELECT SEQUENCE_NAME, START_WITH, INCREMENT, DATA_TYPE, CAST(NULL AS VARCHAR(1)) "
        "FROM INFORMATION_SCHEMA.SEQUENCES WHERE SEQUENCE_SCHEMA = :schema ORDER BY SEQUENCE_NAME"
    ),
}

OBJECT_COUNTS_SQL: dict[str, str] = {
    "postgresql": _counts(
        TRIGGERS="count(*) FROM pg_catalog.pg_trigger t JOIN pg_catalog.pg_class c ON c.oid = t.tgrelid "
        + _PG_NS.format("c.relnamespace")
        + " AND NOT t.tgisinternal",
        SEQUENCES="count(*) FROM pg_catalog.pg_class c "
        + _PG_NS.format("c.relnamespace")
        + " AND c.relkind = 'S' AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_depend d WHERE d.objid = c.oid "
        "AND d.deptype = 'i' AND d.classid = 'pg_catalog.pg_class'::regclass)",
        ENUM_TYPES="count(*) FROM pg_catalog.pg_type t " + _PG_NS.format("t.typnamespace") + " AND t.typtype = 'e'",
        DOMAINS="count(*) FROM pg_catalog.pg_type t " + _PG_NS.format("t.typnamespace") + " AND t.typtype = 'd'",
        USER_TYPES="count(*) FROM pg_catalog.pg_class c " + _PG_NS.format("c.relnamespace") + " AND c.relkind = 'c'",
        ROW_POLICIES="count(*) FROM pg_catalog.pg_policy p JOIN pg_catalog.pg_class c ON c.oid = p.polrelid "
        + _PG_NS.format("c.relnamespace"),
        FOREIGN_TABLES="count(*) FROM pg_catalog.pg_class c "
        + _PG_NS.format("c.relnamespace")
        + " AND c.relkind = 'f'",
        AGGREGATES="count(*) FROM pg_catalog.pg_proc p "
        + _PG_NS.format("p.pronamespace")
        + " AND p.prokind IN ('a', 'w')",
    ),
    "mysql": _counts(
        TRIGGERS=f"COUNT(*) {_IS_TRIGGERS}",
        EVENTS="COUNT(*) FROM information_schema.EVENTS WHERE EVENT_SCHEMA = :schema",
        PARTITIONED_TABLES="COUNT(DISTINCT TABLE_NAME) FROM information_schema.PARTITIONS WHERE TABLE_SCHEMA = :schema "
        "AND PARTITION_NAME IS NOT NULL",
    ),
    "sqlserver": _counts(
        TRIGGERS="COUNT(*) FROM sys.triggers tr JOIN sys.objects o ON o.object_id = tr.parent_id "
        "WHERE o.schema_id = SCHEMA_ID(:schema) AND tr.is_ms_shipped = 0",
        SEQUENCES="COUNT(*) FROM sys.sequences WHERE schema_id = SCHEMA_ID(:schema)",
        SYNONYMS="COUNT(*) FROM sys.synonyms WHERE schema_id = SCHEMA_ID(:schema)",
        USER_TYPES="COUNT(*) FROM sys.types WHERE is_user_defined = 1 AND schema_id = SCHEMA_ID(:schema)",
        PARTITIONED_TABLES="COUNT(DISTINCT p.object_id) FROM sys.partitions p JOIN sys.tables t ON t.object_id = p.object_id "
        "WHERE t.schema_id = SCHEMA_ID(:schema) AND p.index_id IN (0, 1) AND p.partition_number > 1",
        ROW_POLICIES="COUNT(*) FROM sys.objects WHERE type_desc = 'SECURITY_POLICY' AND schema_id = SCHEMA_ID(:schema)",
    ),
    "oracle": " UNION ALL ".join(
        f"SELECT '{code}', COUNT(*) FROM {source}"
        for code, source in {
            "TRIGGERS": "all_triggers WHERE table_owner = :schema AND base_object_type IN ('TABLE', 'VIEW') "
            "AND trigger_name NOT LIKE 'BIN$%'",
            "SEQUENCES": "all_sequences WHERE sequence_owner = :schema AND sequence_name NOT LIKE 'ISEQ$$%'",
            "PACKAGES": "all_objects WHERE owner = :schema AND object_type = 'PACKAGE'",
            "SYNONYMS": "all_synonyms WHERE owner = :schema",
            "USER_TYPES": "all_types WHERE owner = :schema AND type_name NOT LIKE 'SYS_PLSQL%'",
            "MATERIALIZED_VIEWS": "all_mviews WHERE owner = :schema",
            "PARTITIONED_TABLES": "all_part_tables WHERE owner = :schema AND table_name NOT LIKE 'BIN$%'",
            "ROW_POLICIES": "all_policies WHERE object_owner = :schema",
        }.items()
    ),
    # SQLite no expone los CHECK: solo se sabe que alguna tabla parece tenerlos. De una base adjunta no se lee nada
    "sqlite": (
        "SELECT 'TRIGGERS', CASE WHEN :schema = 'main' THEN count(*) END FROM sqlite_master WHERE type = 'trigger' "
        "UNION ALL SELECT 'CHECKS', NULL WHERE :schema = 'main' AND EXISTS (SELECT 1 FROM sqlite_master WHERE type = 'table' "
        "AND upper(sql) LIKE '%CHECK%(%')"
    ),
    "hsqldb": _counts(
        TRIGGERS=f"COUNT(*) {_HS_TRIGGERS}",
        SEQUENCES="COUNT(*) FROM INFORMATION_SCHEMA.SEQUENCES WHERE SEQUENCE_SCHEMA = :schema",
    ),
}
OBJECT_COUNTS_SQL["mariadb"] = (
    OBJECT_COUNTS_SQL["mysql"]
    + " UNION ALL SELECT 'SEQUENCES', COUNT(*) FROM information_schema.TABLES WHERE TABLE_SCHEMA = :schema "
    "AND TABLE_TYPE = 'SEQUENCE'"
)

_EVENTS = ("INSERT", "UPDATE", "DELETE", "TRUNCATE")
#: Cabecera de ``CREATE TRIGGER`` de SQLite hasta ``ON tabla``; nombres citados como un solo elemento.
_SQLITE_TRIGGER = re.compile(
    r"TRIGGER\s+(?:IF\s+NOT\s+EXISTS\s+)?(?:\"(?:[^\"]|\"\")*\"|`[^`]*`|\[[^\]]*\]|'[^']*'|[\w$.]+)\s+"
    r"(?P<timing>BEFORE|AFTER|INSTEAD\s+OF)?\s*(?P<event>INSERT|UPDATE|DELETE)\b",
    re.IGNORECASE,
)


def _str(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (bytes, bytearray)):
        value = value.decode("utf-8", errors="replace")
    return str(value).strip() or None


def _int(value: Any) -> int | None:
    return None if value is None else int(value)


def _events(value: Any) -> tuple[str, ...]:
    words = set(re.findall(r"[A-Z]+", str(value or "").upper()))
    return tuple(event for event in _EVENTS if event in words)


def _trigger(row: Sequence[Any]) -> TriggerMeta:
    table, name, timing, events, enabled = row
    if timing is None:  # SQLite: BEFORE es el momento por defecto
        found = _SQLITE_TRIGGER.search(str(events or ""))
        timing = (found.group("timing") or "BEFORE") if found else ""
        events = found.group("event") if found else ""
    moment = re.match(r"BEFORE|AFTER|INSTEAD\s+OF|COMPOUND", str(timing).strip().upper())
    return TriggerMeta(
        table=str(table),
        name=str(name),
        timing=" ".join(moment.group(0).split()) if moment else str(timing).strip(),
        events=_events(events),
        enabled=bool(enabled),
    )


class SchemaObjectsParser:
    """Parseo común de los tipos de este módulo; lo heredan los ``CatalogDialect``."""

    @staticmethod
    def _parse_table_ddl(rows: Sequence[Sequence[Any]], schema: str) -> list[TableDdlMeta]:
        return assemble(rows)

    @staticmethod
    def _parse_triggers(rows: Sequence[Sequence[Any]], schema: str) -> list[TriggerMeta]:
        return [_trigger(r) for r in rows]

    @staticmethod
    def _parse_trigger_sources(rows: Sequence[Sequence[Any]], schema: str) -> list[TriggerSourceMeta]:
        return [TriggerSourceMeta(str(r[0]), str(r[1]), _str(r[2])) for r in rows]

    @staticmethod
    def _parse_sequences(rows: Sequence[Sequence[Any]], schema: str) -> list[SequenceMeta]:
        return [SequenceMeta(str(r[0]), _int(r[1]), _int(r[2]), _str(r[3]), _str(r[4])) for r in rows]

    @staticmethod
    def _parse_object_counts(rows: Sequence[Sequence[Any]], schema: str) -> list[ObjectCountMeta]:
        return [ObjectCountMeta(str(r[0]).strip(), _int(r[1])) for r in rows]


__all__: list[str] = [
    "OBJECT_COUNTS_SQL",
    "SEQUENCES_SQL",
    "TRIGGERS_SQL",
    "TRIGGER_SOURCES_SQL",
    "SchemaObjectsParser",
]
