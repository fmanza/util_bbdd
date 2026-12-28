"""Tablas nuevas y, en las que cambian, sus índices, restricciones, claves foráneas y comentarios.

Separado de ``sql_reporter`` en 9.9.2 (división de ficheros grandes) sin cambios en el script generado.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal, cast

from util_bbdd._core.names import named
from util_bbdd.comparar._column_list import join_columns, split_columns
from util_bbdd.comparar._columns import is_unread, render_definition
from util_bbdd.comparar._constraints import column_checks
from util_bbdd.comparar._ddl import MYSQL_ENGINES, DdlNormalizer
from util_bbdd.comparar._indexes import index_info
from util_bbdd.comparar.models import IndexDiff

from ._sql_columns import ABSENT_VALUES
from ._sql_syntax import SqlSyntax, commented, one_line

if TYPE_CHECKING:
    from sqlalchemy.engine.interfaces import (
        ReflectedColumn,
        ReflectedForeignKeyConstraint,
        ReflectedIndex,
    )

    from util_bbdd.comparar._sides import Side
    from util_bbdd.comparar.models import (
        ForeignKeyDiff,
        IndexDiff,
        TableDiff,
    )

    from ._sql_source import SourceSchema


class TableSql:
    """``CREATE TABLE`` completo y los cambios de tabla que no son de columna."""

    def __init__(self, sql: SqlSyntax, src: SourceSchema) -> None:
        self._sql = sql
        self._src = src

    def render_create_table_from_inspector(self, table_name: str) -> list[str]:
        """Genera un ``CREATE TABLE`` completo para *table_name* usando el Inspector.

        El DDL incluye:
        - Definiciones de columna (tipo, NOT NULL, DEFAULT).
        - Restricción PRIMARY KEY.
        - En SQLite, restricciones FOREIGN KEY (con nombre de constraint si disponible); en el resto, las escribe
          :meth:`new_table_fks` al final del script, cuando existen todas las tablas, columnas y claves (11.2.0).
        - ``CREATE INDEX`` / ``CREATE UNIQUE INDEX`` para índices secundarios
          (emitidos tras el cierre de paréntesis de la tabla).

        Si el Inspector no retorna columnas (error o tabla vacía), delega a
        ``render_added_table_placeholder``.

        SQLite no comprueba que exista la tabla referenciada al crear la FK. ``SqlDiffReporter._render_added_tables``
        ordena igualmente las tablas nuevas por sus FKs.
        """
        cols: list[ReflectedColumn] = self._src.fetch_source_columns(table_name)
        if not cols:
            reason = self._src.col_error_cache.get(table_name) or self._sql.t("sql.reason.empty_columns")
            return self.render_added_table_placeholder(table_name, reason=reason)

        pk_cols: list[str] = self._src.fetch_pk_columns(table_name)
        inline_fks = self._sql.dialect == "sqlite"  # no tiene ADD CONSTRAINT
        fks = self._src.fetch_source_foreign_keys(table_name) if inline_fks else []
        indexes: list[ReflectedIndex] = self._src.fetch_source_indexes(table_name)
        prefix: str = SqlSyntax.CREATE_TABLE_PREFIX.get(self._sql.dialect, SqlSyntax.CREATE_TABLE_PREFIX["generic"])

        lines: list[str] = [f"{prefix.format(table=self._sql.quote(table_name))} ("]
        warnings: list[str] = []
        col_defs: list[str] = []
        for col in cols:
            definition, notes = self._src.source_definition(table_name, col)
            col_defs.append(f"  {self._sql.quote(col['name'])} {render_definition(definition, self._sql.dialect)}")
            warnings.extend(notes)

        if pk_cols:
            quoted_pk_cols = ", ".join(self._sql.quote(c) for c in pk_cols)
            col_defs.append(f"  PRIMARY KEY ({quoted_pk_cols})")

        fk_defs, fk_notes = self._build_fk_definitions(fks)
        check_defs, check_notes = self._build_check_definitions(table_name, [c["name"] for c in cols])
        lines.extend(self._build_column_definitions_lines(col_defs + fk_defs + check_defs))
        lines.append(");")
        lines.extend(self._build_secondary_indexes_lines(indexes, table_name, [c["name"] for c in cols]))
        lines.extend(self._new_table_comments(table_name, cols))

        # Sin la tabla no hay índices ni comentarios: si hay que completarla, va todo comentado
        written = self._sql.comment_unread(table_name, lines)
        if written is lines and self._references_unread(table_name, fks):
            written = self._sql.comment_dependent(table_name, lines)
        if written is not lines:
            self._sql.mark_unread(table_name)
        return [*warnings, *fk_notes, *check_notes, *written]

    def new_table_fks(self, table: str) -> list[str]:
        """``ALTER TABLE … ADD FOREIGN KEY`` de una tabla nueva; comentadas si usan algo que el script no crea (11.2.0)."""
        if self._sql.dialect == "sqlite":
            return []
        lines: list[str] = []
        for fk in self._src.fetch_source_foreign_keys(table):
            definitions, notes = self._build_fk_definitions([fk])
            add = [*notes, *(self._sql.alter_table_sql(table, f"ADD {text.strip()}") for text in definitions)]
            if self._sql.is_unread_table(table) or self._references_unread(table, [fk]):
                add = self._sql.comment_dependent(table, add)
            lines += add
        return lines

    def _references_unread(self, table: str, fks: list[ReflectedForeignKeyConstraint]) -> bool:
        """Si alguna clave foránea de la tabla nueva va a una tabla o columna que el script no crea."""
        return any(
            self._sql.fk_uses_unread(table, "", ref, join_columns(fk.get("referred_columns")))
            for fk in fks
            if not fk.get("referred_schema") and (ref := fk.get("referred_table") or "").lower() != table.lower()
        )

    def _build_check_definitions(self, table: str, columns: list[str]) -> tuple[list[str], list[str]]:
        """``CHECK`` de una tabla nueva: en el ``CREATE TABLE`` o, si son de otro motor, como aviso."""
        source = cast("Side", self._src.source)
        column_level = column_checks(source, table, columns)
        defs: list[str] = []
        notes: list[str] = []
        for check in source.checks(table):
            if check.name.lower() in column_level:
                continue  # va en la definición de la columna
            expression = source.written(check.expression.strip())
            text = expression if expression.startswith("CHECK ") else f"CHECK ({expression})"
            if self._src.same_engine:
                defs.append(f"  {self._sql.constraint_prefix(check.name)}{text}")
            else:
                notes += commented(self._sql.t("sql.check_not_portable", table=table, name=check.name, definition=text))
        return defs, notes

    def _new_table_comments(self, table: str, cols: list[ReflectedColumn]) -> list[str]:
        """Comentarios de una tabla nueva y de sus columnas (en MySQL/MariaDB, los de columna van en su definición)."""
        source = cast("Side", self._src.source)
        if source.details is None:
            return []
        comments: list[tuple[str | None, str]] = [(None, self._src.source_meta().get("comments", table))]
        if self._sql.dialect not in MYSQL_ENGINES:
            comments += [(c["name"], str(c.get("comment") or "")) for c in cols]
        return [line for column, text in comments if text for line in self._sql.comment_sql(table, column, text)]

    def _build_fk_definitions(self, fks: list[ReflectedForeignKeyConstraint]) -> tuple[list[str], list[str]]:
        """Definiciones de FOREIGN KEY de una tabla nueva, con sus acciones, y los avisos de lo que no se admite.

        Omite las FK sin columnas origen o sin tabla referenciada.
        """
        fk_defs: list[str] = []
        notes: list[str] = []
        for fk in fks:
            constrained = fk.get("constrained_columns") or []
            ref_table = fk.get("referred_table", "")
            ref_cols = fk.get("referred_columns") or []

            if not constrained or not ref_table:
                continue

            constrained_str = ", ".join(self._sql.quote(c) for c in constrained)
            ref_cols_str = f" ({', '.join(self._sql.quote(c) for c in ref_cols)})" if ref_cols else ""
            options = fk.get("options")
            options = options if isinstance(options, dict) else {}
            on_delete, on_update = (str(options.get(k) or "").upper() for k in ("ondelete", "onupdate"))
            actions, fk_notes = self._sql.fk_actions(str(fk.get("name") or ref_table), on_delete, on_update)
            notes.extend(fk_notes)
            fk_defs.append(
                f"  {self._sql.constraint_prefix(fk.get('name'))}FOREIGN KEY ({constrained_str}) "
                f"REFERENCES {self._sql.quote_table(ref_table, fk.get('referred_schema'))}{ref_cols_str}{actions}"
            )
        return fk_defs, notes

    @staticmethod
    def _build_column_definitions_lines(col_defs: list[str]) -> list[str]:
        """Transforma lista de definiciones de columna en líneas numeradas.

        Añade coma de separación entre columnas (excepto la última).
        """
        lines: list[str] = []
        for i, col_def in enumerate(col_defs):
            sep = "," if i < len(col_defs) - 1 else ""
            lines.append(f"{col_def}{sep}")
        return lines

    def _build_secondary_indexes_lines(
        self, indexes: list[ReflectedIndex], table_name: str, columns: list[str]
    ) -> list[str]:
        """Sentencias ``CREATE INDEX`` de los índices secundarios de una tabla nueva.

        Excluye índices sin nombre o sin columnas (típicamente FK implícitos o PK). Los que no se pueden escribir enteros
        para el motor destino quedan comentados.
        """
        source = cast("Side", self._src.source)
        metas = source.indexes(table_name)
        lines: list[str] = []
        for idx in source.all_indexes(table_name, indexes):
            if not idx.get("name") or not idx.get("column_names"):
                continue
            info = index_info(
                idx,
                named(metas, str(idx["name"])),
                table=table_name,
                columns=columns,
                engine=source.engine,
                schema=source.own_schema,
                quote=source.quote,
            )
            diff = IndexDiff(
                index_name=info.name,
                table_name=table_name,
                status="added",
                source_columns=info.columns,
                source_unique=info.unique,
                source_descending=info.descending,
                source_definition=info.definition,
                source_engine_specific=info.engine_specific,
                source_constraint=info.constraint,
            )
            statement = self.index_statement(diff, table_name)
            done = DdlNormalizer.terminated(statement, self._sql.dialect) if statement else ""
            lines.extend([done] if done else self.manual_index(diff, table_name))
        return lines

    def render_added_table_placeholder(self, table_name: str, reason: str = "") -> list[str]:
        """Genera el bloque de comentario placeholder para una tabla añadida sin DDL.

        Args:
            table_name: Nombre de la tabla nueva.
            reason: Causa del fallback (p.ej. "source_inspector no proporcionado"
                o el mensaje de excepción de ``get_columns()``).  Si se proporciona
                se emite como línea ``-- Causa: …`` para facilitar el diagnóstico.
        """
        lines = [f"-- {self._sql.t('sql.new_table', table=table_name)}"]
        if reason:
            lines.append(f"-- {self._sql.t('sql.cause', reason=reason)}")
        lines += [
            f"-- {self._sql.t('sql.no_column_definition')}",
            f"-- {self._sql.t('sql.query_source_ddl')}",
            f"-- CREATE TABLE {one_line(table_name)} (",
            f"--   {self._sql.t('sql.placeholder.source_schema_columns')}",
            "-- );",
        ]
        return lines

    # ------------------------------------------------------------------
    # Diferencias de índice
    # ------------------------------------------------------------------

    def index_statement(self, idx: IndexDiff, table: str) -> str:
        """``CREATE INDEX`` del índice del origen; ``""`` si no se puede escribir entero para el motor destino (C-2)."""
        if is_unread(idx.source_definition):
            return ""
        if idx.source_engine_specific:
            return idx.source_definition if self._src.writes_expressions(table) else ""
        if not idx.source_columns:
            return ""  # diff sin las expresiones (de una versión anterior): se crearía otro índice
        unique: Literal["UNIQUE ", ""] = "UNIQUE " if idx.source_unique else ""
        descending = split_columns(idx.source_descending)
        cols = ", ".join(
            f"{self._sql.quote(c)}{' DESC' if c in descending else ''}" for c in split_columns(idx.source_columns)
        )
        if unique and not descending and self._as_constraint(idx):
            clause = f"ADD {self._sql.constraint_prefix(idx.index_name)}UNIQUE ({cols})"
            return self._sql.alter_table_sql(table, clause).removesuffix(";")
        return f"CREATE {unique}INDEX {self._sql.quote(idx.index_name)} ON {self._sql.quote(table)} ({cols})"

    def _as_constraint(self, idx: IndexDiff) -> bool:
        """Si el índice único se crea como restricción: en Oracle, una clave foránea no puede apuntar a un índice (11.2.0).

        En MySQL y MariaDB una clave única y un índice único son lo mismo.
        """
        source = self._src.source
        return self._sql.dialect == "oracle" and (
            idx.source_constraint or (source is not None and source.engine in MYSQL_ENGINES)
        )

    def index_uses_unread(self, idx: IndexDiff, table: str) -> bool:
        """Si el índice del origen usa una columna cuyo cambio ha quedado comentado."""
        text = idx.source_definition if idx.source_engine_specific else idx.source_columns
        return self._sql.mentions_unread(table, text)

    def manual_index(self, idx: IndexDiff, table: str) -> list[str]:
        """Aviso para crear a mano un índice que el script no puede escribir; el del destino, si lo hay, no se toca."""
        definition = idx.source_definition or f"({idx.source_columns or self._sql.t('sql.placeholder.columns')})"
        return [
            f"-- {self._sql.t('sql.index_manual', index=idx.index_name, table=table)}",
            *commented(f"{definition};"),
        ]

    # ------------------------------------------------------------------
    # Restricciones CHECK y clave primaria
    # ------------------------------------------------------------------

    def render_constraint_diffs(self, td: TableDiff) -> tuple[list[str], list[str]]:
        """``(DROP, ADD)`` de los ``CHECK`` de tabla; el orden de la clave primaria se avisa en el segundo."""
        drops: list[str] = []
        adds: list[str] = []
        for ck in td.constraint_diffs:
            if ck.constraint_type == "PRIMARY KEY":
                adds.append(
                    f"-- {self._sql.t('sql.pk_order', table=td.table_name, old=ck.target_definition, new=ck.source_definition)}"
                )
                adds.append(f"-- {self._sql.t('sql.pk_manual')}")
                continue
            if ck.column_name and self._sql.dialect == "mariadb" and self._src.writes_expressions(td.table_name):
                continue  # forma parte de la definición de la columna
            if self._sql.dialect == "sqlite" or (
                ck.status != "removed" and not self._src.writes_expressions(td.table_name)
            ):
                adds.extend(
                    commented(
                        self._sql.t(
                            "sql.check_not_portable",
                            table=td.table_name,
                            name=ck.constraint_name,
                            definition=ck.source_definition or f"DROP {ck.target_definition}",
                        )
                    )
                )
                continue
            drop: list[str] = []
            if ck.status != "added":
                drop = [self._sql.alter_table_sql(td.table_name, self._sql.drop_check_clause(ck))]
            if ck.status == "removed":
                drops += drop
                continue
            prefix = self._sql.constraint_prefix(ck.constraint_name)
            add = f"ALTER TABLE {self._sql.quote(td.table_name)} ADD {prefix}CHECK {ck.source_definition};"
            if is_unread(ck.source_definition):
                adds += self._sql.comment_unread(td.table_name, [*drop, add])
            elif self._sql.mentions_unread(td.table_name, ck.source_definition):
                adds += self._sql.comment_dependent(td.table_name, [*drop, add])
            else:
                drops += drop
                adds.append(add)
        return drops, adds

    # ------------------------------------------------------------------
    # Diferencias de Foreign Key
    # ------------------------------------------------------------------

    def add_fk_sql(self, table: str, fk: ForeignKeyDiff) -> list[str]:
        if self._sql.dialect == "sqlite":
            return [one_line(f"{self._sql.sqlite_rebuild_note} — {table}: ADD CONSTRAINT {fk.fk_name} FOREIGN KEY")]
        cols: str = (
            self._sql.quote_columns(fk.source_columns)
            if fk.source_columns
            else self._sql.t("sql.placeholder.source_columns")
        )
        ref_table: str = (
            self._sql.quote_table(fk.source_referred_table, fk.source_referred_schema)
            if fk.source_referred_table
            else self._sql.t("sql.placeholder.referred_table")
        )
        ref_cols: str = self._sql.quote_columns(fk.source_referred_columns)
        ref_part: str = f" ({ref_cols})" if ref_cols else ""
        actions, notes = self._sql.fk_actions(table, fk.source_on_delete, fk.source_on_update)
        return [
            *notes,
            f"ALTER TABLE {self._sql.quote(table)} ADD {self._sql.constraint_prefix(fk.fk_name)}"
            f"FOREIGN KEY ({cols}) REFERENCES {ref_table}{ref_part}{actions};",
        ]

    # ------------------------------------------------------------------
    # Diferencias de comentario
    # ------------------------------------------------------------------

    def render_comment_diffs(self, td: TableDiff) -> list[str]:
        """Comentarios de tabla y de columna que cambian.

        Los de columna de MariaDB/MySQL van en su ``MODIFY COLUMN``. Los de una columna que se elimina no se escriben.
        """
        dropped = {
            c.column_name for c in td.column_diffs if c.attribute == "existence" and c.source_value in ABSENT_VALUES
        }
        lines: list[str] = []
        for cd in td.comment_diffs:
            if cd.column_name is None or (self._sql.dialect not in MYSQL_ENGINES and cd.column_name not in dropped):
                lines.extend(self._sql.comment_sql(td.table_name, cd.column_name, cd.source_comment))
        return lines
