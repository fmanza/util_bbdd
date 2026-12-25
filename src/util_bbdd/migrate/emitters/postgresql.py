"""Emisor DDL para PostgreSQL.

Responsabilidades:
  - Generar CREATE TABLE con comillas dobles "name".
  - Emitir SERIAL/BIGSERIAL/SMALLSERIAL para columnas AUTO_INCREMENT.
  - Incluir SET search_path = schema; al inicio si pg_schema no es None.
  - Crear dentro de su tabla la clave UNIQUE a la que apunta una FK del plan; el resto de índices, después.
  - Ordenar tablas topológicamente (FKs primero la tabla referenciada).
  - Detectar FKs circulares y emitirlas como ALTER TABLE al final.
  - Emitir FK externas como ALTER TABLE con comentario al final del script.
  - Traducir defaults Oracle a equivalentes PostgreSQL.
  - Incluir comentarios -- AVISO: para tipos sin equivalente exacto.
"""

from __future__ import annotations

import re

from .._compat.default_normalizer import is_quoted_literal
from .._compat.identifier_rules import MAX_POSTGRESQL_IDENTIFIER_LENGTH, truncate_identifier
from ..ir.models import CanonicalColumn, CanonicalFK, CanonicalRoutine, CanonicalTable, CanonicalView
from ._check import check_in
from ._default_fallback import default_fallback_warning
from ._default_functions import function_default
from ._generated import check_constraints, generated_column
from ._index_names import claim_index_name
from ._index_sql import create_index
from ._inline_keys import NO_KEYS, InlineKeys, unique_constraints
from ._sequence_options import sequence_options
from ._trailing_comment import external_fk_reason, join_definitions, one_line, with_trailing_comment
from .mariadb import _topological_sort, _topological_sort_views

# Tipos PG que admiten SERIAL: mapa tipo → variante SERIAL
#: Tipos con COLLATE.
_TEXT_TYPE: re.Pattern[str] = re.compile(r"(?:CHARACTER VARYING|CHARACTER|VARCHAR|CHAR|TEXT)\b(?!.*\[)", re.IGNORECASE)

_PG_SERIAL_MAP: dict[str, str] = {
    "SMALLINT": "SMALLSERIAL",
    "INTEGER": "SERIAL",
    "BIGINT": "BIGSERIAL",
}

# Traducción de defaults Oracle a equivalentes PostgreSQL
_ORACLE_TO_PG_DEFAULTS: dict[str, str] = {
    "SYSDATE": "NOW()",
    "SYSTIMESTAMP": "NOW()",
    "SYS_GUID()": "gen_random_uuid()",
    "USER": "CURRENT_USER",
    "NOW()": "NOW()",
    "CURRENT_TIMESTAMP": "CURRENT_TIMESTAMP",
    "CURRENT_DATE": "CURRENT_DATE",
    "NULL": "NULL",
    "0": "0",
    "1": "1",
}


def _dq(name: str) -> str:
    """Escapa un identificador PostgreSQL con comillas dobles."""
    return f'"{name.replace(chr(34), chr(34) + chr(34))}"'


def _serial_type(target_type: str) -> str | None:
    """Retorna la variante SERIAL correspondiente al tipo entero, o None."""
    base = target_type.split("(")[0].upper().strip()
    return _PG_SERIAL_MAP.get(base)


class PostgreSQLDDLEmitter:
    """Genera DDL PostgreSQL desde IR canónico.

    Args:
        pg_schema: Schema PostgreSQL. Si se indica, emite ``SET search_path = schema;``
            al inicio del script (útil para ejecutar en esquemas no públicos).
    """

    def __init__(self, pg_schema: str | None = None, pg_collation: str | None = None) -> None:
        self._pg_schema = pg_schema
        self._pg_collation = pg_collation or None

    # ─── API pública ──────────────────────────────────────────────────────────

    def emit(
        self,
        tables: list[CanonicalTable],
        views: list[CanonicalView] | None = None,
        routines: list[CanonicalRoutine] | None = None,
    ) -> str:
        """Genera el script DDL completo listo para guardar en fichero .sql.

        Args:
            tables: Tablas canónicas transformadas.
            views: Vistas canónicas transformadas. Se emiten después de las tablas.
            routines: Rutinas canónicas transformadas. Se emiten al final.

        Returns:
            Script SQL con sentencias separadas por ';\\n\\n' y terminado en ';\\n'.
        """
        stmts = self.emit_statements(tables, views, routines)
        return ";\n\n".join(stmts) + ";\n"

    def emit_statements(
        self,
        tables: list[CanonicalTable],
        views: list[CanonicalView] | None = None,
        routines: list[CanonicalRoutine] | None = None,
    ) -> list[str]:
        """Genera lista de sentencias DDL individuales sin ';' al final.

        Args:
            tables: Tablas canónicas transformadas.
            views: Vistas canónicas transformadas. Se emiten después de las tablas.

        Returns:
            Lista de sentencias DDL (SET search_path, CREATE TABLE, CREATE INDEX,
            ALTER TABLE, CREATE OR REPLACE VIEW) en el orden correcto.
        """
        ordered, circular_fk_pairs = _topological_sort(tables)
        # A3: el nombre de índice es único en el schema (comparte espacio con tablas, vistas y los índices de las PK).
        taken_names: set[str] = {t.name for t in ordered} | {v.name for v in (views or [])}
        taken_names |= {_pk_constraint_name(t) for t in ordered if t.primary_key}
        keys = unique_constraints(
            ordered,
            taken_names,
            _dq,
            max_length=MAX_POSTGRESQL_IDENTIFIER_LENGTH,
            fold=str,
            target_label="PostgreSQL",
            include=True,
        )

        external_fk_pairs: list[tuple[str, CanonicalFK]] = [
            (t.name, fk) for t in ordered for fk in t.foreign_keys if fk.is_external
        ]

        statements: list[str] = []

        if self._pg_schema:
            statements.append(f"SET search_path = {_dq(self._pg_schema)}")

        for table in ordered:
            skip_fk_names = {fk.name for _, fk in circular_fk_pairs if _ == table.name}
            statements.append(
                self._emit_create_table(table, skip_fk_names=skip_fk_names, keys=keys.get(table.name, NO_KEYS))
            )

        # D3: comentarios reales en el destino (antes solo como `--` en el script)
        for table in ordered:
            statements.extend(self._emit_comments(table))

        for table in ordered:
            for stmt in self._emit_indexes(table, taken_names, keys.get(table.name, NO_KEYS)):
                statements.append(stmt)

        for table_name, fk in circular_fk_pairs:
            statements.append(self._emit_alter_table_add_fk(table_name, fk))

        for table_name, fk in external_fk_pairs:
            fk_stmt = self._emit_alter_table_add_fk(table_name, fk)
            stmt = (
                f"-- FK externa: {one_line(_dq(fk.name))} en {one_line(_dq(table_name))} referencia "
                f"{one_line(_dq(fk.ref_table))} ({external_fk_reason(fk.outside_filter)}) — verificar que existe\n"
                f"{fk_stmt}"
            )
            statements.append(stmt)

        # Vistas DESPUÉS de todas las tablas
        statements.extend(self._emit_view_statements(views))

        # Rutinas AL FINAL
        statements.extend(self._emit_routine_statements(routines))

        return statements

    def _emit_routine_statements(self, routines: list[CanonicalRoutine] | None) -> list[str]:
        return [self._emit_create_routine(r) for r in (routines or [])]

    def _emit_create_routine(self, routine: CanonicalRoutine) -> str:
        lines: list[str] = []
        if routine.is_package_member:
            pkg = routine.package_name or routine.name
            lines.append(
                f"-- PACKAGE MEMBER: {one_line(pkg)}.{one_line(routine.name)} ({one_line(routine.routine_type)})\n"
                f"-- No direct equivalent in PostgreSQL; manual migration required"
            )
        lines.append(f"-- {one_line(routine.routine_type)}: {one_line(_dq(routine.name))}")
        if routine.warnings:
            lines.append("-- NOTE: requires manual review (see migration warnings)")
        if routine.comment:
            lines.append(f"-- COMMENT: {one_line(routine.comment)}")
        if not routine.body:
            lines.append(
                f"-- TODO: {one_line(routine.routine_type)} {one_line(_dq(routine.name))} — "
                f"body not available; manual implementation required"
            )
            return "\n".join(lines)
        lines.append(routine.body)
        return "\n".join(lines)

    def _emit_view_statements(self, views: list[CanonicalView] | None) -> list[str]:
        active = [v for v in (views or []) if v.query]
        ordered, circular = _topological_sort_views(active)
        stmts: list[str] = [self._emit_create_view(v) for v in ordered]
        for v in circular:
            aviso = (
                f"-- AVISO: vista '{one_line(v.name)}' participa en una dependencia circular "
                "— verificar orden de ejecución manualmente\n"
            )
            stmts.append(aviso + self._emit_create_view(v))
        # E2 (0.22.0): comentario real de la vista, después de crearlas todas
        stmts.extend(
            f"COMMENT ON VIEW {_dq(v.name)} IS {_pg_literal(v.comment)}" for v in [*ordered, *circular] if v.comment
        )
        return stmts

    def _emit_create_view(self, view: CanonicalView) -> str:
        lines: list[str] = []
        if view.warnings:
            lines.append("-- NOTE: requires manual review (see migration warnings)")
        lines.append(f"CREATE OR REPLACE VIEW {_dq(view.name)} AS")
        lines.append(view.query)
        return "\n".join(lines)

    # ─── CREATE TABLE ─────────────────────────────────────────────────────────

    def _emit_create_table(self, table: CanonicalTable, skip_fk_names: set[str], keys: InlineKeys = NO_KEYS) -> str:
        lines: list[str] = [f"CREATE TABLE {_dq(table.name)} ("]
        comment_lines: list[str] = []
        ddl_lines: list[str] = []

        for col in table.columns:
            line = self._emit_column(col, table.name)
            if col.omit:
                comment_lines.append(line)
            else:
                ddl_lines.append(line)

        if table.primary_key:
            pk_cols = ", ".join(_dq(c) for c in table.primary_key)
            pk_name_raw = _pk_constraint_name(table)
            ddl_lines.append(f"    CONSTRAINT {_dq(pk_name_raw)} PRIMARY KEY ({pk_cols})")

        ddl_lines.extend("    " + definition for definition in keys.definitions)

        for fk in table.foreign_keys:
            if fk.is_external:
                continue
            if fk.name in skip_fk_names:
                continue
            ddl_lines.append(self._emit_fk_inline(fk))

        ddl_lines.extend("    " + check for check in check_constraints(table.checks, _dq))

        if not ddl_lines:
            comment_lines.append("    -- ERROR: tabla sin columnas activas tras omisión de tipos incompatibles")

        body_parts: list[str] = []
        if comment_lines:
            body_parts.append("\n".join(comment_lines))
        if ddl_lines:
            body_parts.append(join_definitions(ddl_lines))

        lines.append("\n".join(body_parts))
        lines.append(")")

        return "\n".join(lines)

    def _emit_column(self, col: CanonicalColumn, table_name: str) -> str:
        if col.omit:
            comment = one_line(col.ddl_comment or f"-- AVISO: columna '{col.original_name}' omitida")
            return f"    {comment}"

        generated = generated_column(col, _dq(col.name), "postgresql")
        if generated is not None:
            return f"    {generated}"

        if col.auto_increment:
            return self._emit_auto_increment_column(col)

        return self._emit_regular_column(col, table_name)

    def _emit_auto_increment_column(self, col: CanonicalColumn) -> str:
        options = sequence_options(col.identity_start, col.identity_increment)
        if options:  # SERIAL no admite inicio ni incremento (9.7.0)
            base = col.target_type.split("(")[0].upper().strip()
            integer = base if base in _PG_SERIAL_MAP else "INTEGER"
            return f"    {_dq(col.name)} {integer} GENERATED BY DEFAULT AS IDENTITY ({options})"
        serial = _serial_type(col.target_type) or "SERIAL"
        return f"    {_dq(col.name)} {serial}"

    def _emit_regular_column(self, col: CanonicalColumn, table_name: str) -> str:
        parts = [f"    {_dq(col.name)}", col.target_type]
        if self._pg_collation is not None and _TEXT_TYPE.match(col.target_type):
            parts.append(f"COLLATE {_dq(self._pg_collation)}")
        parts.append("NOT NULL" if not col.nullable else "NULL")

        if col.default is not None:
            self._handle_column_default(col, table_name, parts)
        if (check := check_in(_dq(col.name), col.check_values)) is not None:
            parts.append(check)

        line = " ".join(parts)
        trailing_items = self._build_trailing_items(col)

        if trailing_items:
            line = with_trailing_comment(line, "-- " + one_line(" | ".join(trailing_items)))

        return line

    def _handle_column_default(self, col: CanonicalColumn, table_name: str, parts: list[str]) -> None:
        default_value = col.default
        if default_value is None:
            return

        default_val = self._default_sql(default_value, col.target_type)
        # Los orígenes expresan los booleanos como 1/0 (BIT de SQL Server, TINYINT(1)...); PostgreSQL no admite un
        # entero como default de una columna BOOLEAN.
        if col.target_type.strip().upper() in {"BOOLEAN", "BOOL"} and default_val in {"1", "0"}:
            default_val = "TRUE" if default_val == "1" else "FALSE"
        parts.append(f"DEFAULT {default_val}")
        fallback_warning = default_fallback_warning(
            raw_value=default_value,
            formatted_value=default_val,
            table=table_name,
            column=col.name,
            source_type=col.source_type,
            target_type=col.target_type,
        )
        if fallback_warning is not None and fallback_warning not in col.warnings:
            col.warnings.append(fallback_warning)

    def _emit_comments(self, table: CanonicalTable) -> list[str]:
        """``COMMENT ON TABLE`` / ``COMMENT ON COLUMN`` para los comentarios no vacíos (D3)."""
        stmts: list[str] = []
        if table.comment:
            stmts.append(f"COMMENT ON TABLE {_dq(table.name)} IS {_pg_literal(table.comment)}")
        for col in table.columns:
            if col.omit or not col.comment:
                continue
            stmts.append(f"COMMENT ON COLUMN {_dq(table.name)}.{_dq(col.name)} IS {_pg_literal(col.comment)}")
        return stmts

    def _build_trailing_items(self, col: CanonicalColumn) -> list[str]:
        trailing_items: list[str] = []
        if col.ddl_comment:
            aviso = col.ddl_comment.lstrip("- ").strip()
            if aviso:
                trailing_items.append(aviso)
        return trailing_items

    def _emit_fk_inline(self, fk: CanonicalFK) -> str:
        cols = ", ".join(_dq(c) for c in fk.columns)
        ref_cols = ", ".join(_dq(c) for c in fk.ref_columns)
        stmt = f"    CONSTRAINT {_dq(fk.name)} FOREIGN KEY ({cols}) REFERENCES {_dq(fk.ref_table)} ({ref_cols})"
        if fk.on_delete and fk.on_delete.upper() not in ("NO ACTION", ""):
            stmt += f" ON DELETE {fk.on_delete.upper()}"
        if fk.on_update and fk.on_update.upper() not in ("NO ACTION", ""):
            stmt += f" ON UPDATE {fk.on_update.upper()}"
        return stmt

    def _emit_alter_table_add_fk(self, table_name: str, fk: CanonicalFK) -> str:
        fk_inline = self._emit_fk_inline(fk).strip()
        return f"ALTER TABLE {_dq(table_name)} ADD {fk_inline}"

    # ─── DEFAULT ──────────────────────────────────────────────────────────────

    def known_default(self, value: str, target_type: str) -> str | None:
        """DEFAULT ``value`` (forma canónica) en el destino; ``None`` si el emitter no lo reconoce (9.7.0)."""
        return function_default("postgresql", value, target_type) or _known_default_postgresql(value)

    def _default_sql(self, value: str, target_type: str) -> str:
        return function_default("postgresql", value, target_type) or _format_default_postgresql(value)

    # ─── Índices ──────────────────────────────────────────────────────────────

    def _emit_indexes(
        self, table: CanonicalTable, taken_names: set[str] | None = None, keys: InlineKeys = NO_KEYS
    ) -> list[str]:
        pk_set = {c.upper() for c in table.primary_key}
        omitted_cols = {col.name.upper() for col in table.columns if col.omit}
        stmts: list[str] = []

        for idx in table.indexes:
            idx_col_set = {c.upper() for c in idx.columns}
            if idx_col_set == pk_set and idx.unique:
                continue
            if idx_col_set & omitted_cols or idx.name in keys.indexes:
                continue

            name = claim_index_name(
                table,
                idx,
                taken_names if taken_names is not None else set(),
                max_length=MAX_POSTGRESQL_IDENTIFIER_LENGTH,
                fold=str,
                target_label="PostgreSQL",
            )
            stmts.append(create_index(idx, _dq(name), _dq(table.name), _dq))

        return stmts


def _pg_literal(text: str) -> str:
    """Literal de texto PostgreSQL (``standard_conforming_strings``: solo se duplica la comilla)."""
    return "'" + text.replace("'", "''") + "'"


def _pk_constraint_name(table: CanonicalTable) -> str:
    return truncate_identifier(f"PK_{table.name}", MAX_POSTGRESQL_IDENTIFIER_LENGTH)[0]


def _known_default_postgresql(value: str) -> str | None:
    """Traduce un valor DEFAULT Oracle a su equivalente PostgreSQL; ``None`` si no lo reconoce."""
    if not value:
        return "NULL"

    v = value.strip()
    upper_v = v.upper()

    if upper_v in _ORACLE_TO_PG_DEFAULTS:
        return _ORACLE_TO_PG_DEFAULTS[upper_v]

    # Funciones temporales con argumento de precisión, ej. CURRENT_TIMESTAMP(6)
    if re.match(
        r"^(NOW|CURRENT_TIMESTAMP|CURRENT_DATE|CURRENT_TIME)\s*\(\s*\d*\s*\)$",
        v,
        re.IGNORECASE,
    ):
        return v

    # Valores numéricos
    try:
        float(v)
        return v
    except ValueError:
        pass

    # String literal ya entrecomillado (Oracle almacena DATA_DEFAULT con comillas, p.ej. '6')
    if is_quoted_literal(v):
        return v

    return None


def _format_default_postgresql(value: str) -> str:
    """DEFAULT del destino; lo que :func:`_known_default_postgresql` no reconoce, como literal de texto."""
    known = _known_default_postgresql(value)
    return known if known is not None else "'" + value.strip().replace("'", "''") + "'"


__all__: list[str] = ["PostgreSQLDDLEmitter"]
