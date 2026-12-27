"""Cambios de columna del script de nivelación, con la forma de ``ALTER TABLE`` de cada motor.

Separado de ``sql_reporter`` en 9.9.2 (división de ficheros grandes) sin cambios en el script generado.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, ClassVar

from util_bbdd._core.names import by_any_case, named
from util_bbdd.comparar._columns import render_definition
from util_bbdd.comparar._ddl import MYSQL_ENGINES
from util_bbdd.comparar.models import ColumnDefinition

from ._sql_syntax import SqlSyntax, commented, one_line

if TYPE_CHECKING:
    from sqlalchemy.engine.interfaces import ReflectedColumn

    from util_bbdd.comparar.models import ColumnDiff, TableDiff

    from ._sql_source import SourceSchema

#: Valores ``source_value`` que indican "columna presente en origen".
#: Maneja tanto la semántica del ``SchemaComparator`` (``"exists"``) como
#: valores de fixtures legacy (``"present"``).
EXISTS_VALUES: frozenset[str] = frozenset({"present", "exists"})

#: Valores ``source_value`` que indican "columna ausente en origen".
ABSENT_VALUES: frozenset[str] = frozenset({"absent", "missing"})


class ColumnSql:
    """``ADD``, ``MODIFY``/``ALTER`` y ``DROP`` de columnas."""

    #: Literal "NOT NULL" para constraints de columna.
    _NOT_NULL: ClassVar[str] = "NOT NULL"

    def __init__(self, sql: SqlSyntax, src: SourceSchema) -> None:
        self._sql = sql
        self._src = src

    def _render_add_column_with_type(self, table: str, col_name: str, col_info: ReflectedColumn) -> list[str]:
        """Genera ``ALTER TABLE … ADD COLUMN`` con tipo y constraints reales.

        Emite un comentario ``-- ⚠`` de advertencia cuando la columna es
        ``NOT NULL`` sin ``DEFAULT``, ya que el statement fallará en una tabla
        que ya contenga filas.
        """
        nullable: bool = col_info.get("nullable", True)
        default: str | None = col_info.get("default")
        column, notes = self._src.source_definition(table, col_info)
        has_value: bool = (default is not None and str(default).strip().upper() not in ("", "NONE")) or bool(
            column.generated or column.identity
        )
        definition: str = render_definition(column, self._sql.dialect)
        tpl: str = SqlSyntax.ADD_COLUMN.get(self._sql.dialect, SqlSyntax.ADD_COLUMN["generic"])

        lines: list[str] = notes
        if not nullable and not has_value:
            lines.append(f"-- {self._sql.t('sql.not_null_no_default', column=col_name)}")
        if self._sql.dialect == "sqlite" and not nullable and not has_value:
            lines.append(f"-- {self._sql.t('sql.sqlite_add_not_null')}")
        lines.append(tpl.format(table=self._sql.quote(table), col=self._sql.quote(col_name), definition=definition))
        return lines

    # ------------------------------------------------------------------
    # Diferencias de columna
    # ------------------------------------------------------------------

    def render_column_diffs(self, td: TableDiff) -> list[str]:
        """Cambios de las columnas de una tabla.

        En MariaDB/MySQL y SQL Server los atributos de una columna se cambian juntos, porque su sentencia redefine la
        columna; en el resto, uno a uno.
        """
        changes: list[tuple[list[ColumnDiff], list[str]]] = []
        grouped: dict[str, list[ColumnDiff]] = {}
        together = self._sql.dialect in MYSQL_ENGINES or self._sql.dialect == "sqlserver"
        for cd in td.column_diffs:
            if not together or cd.attribute not in ("type", "nullable", "default", "generated", "on_update"):
                lines = self._oracle_virtual_type(td, cd)
                if lines is None:
                    lines = self._render_single_column_diff(td.table_name, cd, self._new_type(td, cd.column_name))
                changes.append(([cd], lines))
            else:
                grouped.setdefault(cd.column_name, []).append(cd)
        if self._sql.dialect in MYSQL_ENGINES:
            return self._comment_changes(td.table_name, changes) + self._render_mysql_columns(td, grouped)
        for column, diffs in grouped.items():
            changes.append((diffs, self._render_mssql_column(td, column, {d.attribute: d for d in diffs})))
        return self._comment_changes(td.table_name, changes)

    def _comment_changes(self, table: str, changes: list[tuple[list[ColumnDiff], list[str]]]) -> list[str]:
        """Las sentencias de ``changes``: comentadas las que no se han podido leer y las calculadas que las usan.

        Si solo cambia el ``DEFAULT`` o la nulabilidad, la columna sirve igual para lo que depende de ella.
        """
        written = [self._sql.comment_unread(table, lines) for _, lines in changes]
        pending = [i for i, (_, lines) in enumerate(changes) if written[i] is lines]
        for i, (diffs, _) in enumerate(changes):
            if i not in pending and any(d.attribute in ("existence", "type", "generated") for d in diffs):
                self._sql.mark_unread(table, diffs[0].column_name)
        while dependent := [
            i for i in pending if self._sql.mentions_unread(table, self._expression(table, changes[i][0]))
        ]:
            for i in dependent:
                diffs, lines = changes[i]
                written[i] = self._sql.comment_dependent(table, lines)
                self._sql.mark_unread(table, diffs[0].column_name)
            pending = [i for i in pending if i not in dependent]
        return [line for lines in written for line in lines]

    def _expression(self, table: str, diffs: list[ColumnDiff]) -> str:
        """Expresión en el origen de una columna calculada nueva o cambiada; ``""`` en el resto."""
        for diff in diffs:
            if diff.attribute == "generated":
                return diff.source_value
            if diff.attribute == "existence" and diff.source_value in EXISTS_VALUES and self._src.source_inspector:
                for column in self._src.fetch_source_columns(table):
                    if column["name"] == diff.column_name and (computed := column.get("computed")):
                        return computed["sqltext"]
        return ""

    def _target_definition(self, td: TableDiff, column: str) -> ColumnDefinition | None:
        """Definición de la columna en el destino, si el diff la trae."""
        return named(by_any_case(td.target_columns, lambda d: d.column_name), column)

    def _oracle_virtual_type(self, td: TableDiff, cd: ColumnDiff) -> list[str] | None:
        """Cambio de tipo de una columna que en el destino de Oracle es calculada; ``None`` si no lo es.

        Va con su expresión, porque sola da ORA-54027. Si la expresión también cambia, el tipo ya va en esa sentencia; si
        esa sentencia no se puede escribir, el tipo queda en un comentario.
        """
        if self._sql.dialect != "oracle" or cd.attribute != "type":
            return None
        generated = (d for d in td.column_diffs if d.attribute == "generated" and d.column_name == cd.column_name)
        change = next(generated, None)
        if change is not None and change.target_value:
            can_change = self._can_change_generated(td.table_name, change)
            return [] if can_change else self._manual_attribute(td.table_name, cd)
        current = self._target_definition(td, cd.column_name)
        if change is not None or current is None or not current.generated:
            return None
        return self._oracle_generated(td.table_name, cd.column_name, cd.source_value, current.generated)

    def _oracle_generated(self, table: str, column: str, column_type: str, generated: str) -> list[str]:
        typed = f"{self._sql.quote(column)} {column_type}".rstrip()
        expression = generated.rpartition(" ")[0]
        return [f"ALTER TABLE {self._sql.quote(table)} MODIFY ({typed} GENERATED ALWAYS AS {expression} VIRTUAL);"]

    def _new_type(self, td: TableDiff, column: str) -> str:
        """Tipo con el que queda la columna: el del origen si cambia; si no, el del destino. ``""`` si el diff no lo trae."""
        changed = (d.source_value for d in td.column_diffs if d.column_name == column and d.attribute == "type")
        current = self._target_definition(td, column)
        return next(changed, current.type if current else "")

    # ── MariaDB/MySQL: un MODIFY COLUMN por columna ──────────────────────────

    def _render_mysql_columns(self, td: TableDiff, grouped: dict[str, list[ColumnDiff]]) -> list[str]:
        """``MODIFY COLUMN`` con la definición completa del destino y todos los cambios de la columna encima (C-1).

        Lo que ``MODIFY COLUMN`` no nombra se pierde: con una sentencia por atributo, la segunda deshacía la primera y
        desaparecían el ``DEFAULT``, el comentario, ``AUTO_INCREMENT`` o la intercalación.
        """
        gone_or_new = self._existence_columns(td)
        changes: dict[str, dict[str, object]] = {column: {} for column in grouped}
        lines: list[str] = []
        for column, diffs in grouped.items():
            for cd in diffs:
                if cd.attribute == "generated" and not self._can_change_generated(td.table_name, cd):
                    lines.extend(self._manual_attribute(td.table_name, cd))
                else:
                    changes[column].update(self._mysql_change(cd))
        for cm in td.comment_diffs:
            if cm.column_name and cm.column_name.lower() not in gone_or_new:
                changes.setdefault(cm.column_name, {})["comment"] = cm.source_comment or None
        if self._src.writes_expressions(td.table_name):
            for ck in td.constraint_diffs:
                if ck.column_name and ck.column_name.lower() not in gone_or_new:
                    changes.setdefault(ck.column_name, {})["check"] = ck.source_definition or None
        for column, change in changes.items():
            if change:
                modify = self._mysql_modify(td, column, change)
                written = self._sql.comment_unread(td.table_name, modify)
                if written is not modify and change.keys() & {"type", "generated"}:
                    self._sql.mark_unread(td.table_name, column)
                lines.extend(written)
        return lines

    @staticmethod
    def _mysql_change(cd: ColumnDiff) -> dict[str, object]:
        if cd.attribute == "nullable":
            return {"nullable": cd.source_value.upper() in ("YES", "TRUE", "1", "NULL")}
        if cd.attribute == "default":
            return {"default": None if cd.source_value.upper() in ("NONE", "NULL", "") else cd.source_value}
        if cd.attribute == "type":
            return {"type": cd.source_value}
        return {cd.attribute: cd.source_value or None}

    def _mysql_modify(self, td: TableDiff, column: str, change: dict[str, object]) -> list[str]:
        table_q, col_q = self._sql.quote(td.table_name), self._sql.quote(column)
        current = self._target_definition(td, column)
        if current is None:
            known = ColumnDefinition(column, self._src.get_col_type_for_modify(td.table_name, column))
            partial_sql = render_definition(
                replace(known, **change),  # type: ignore[arg-type]
                self._sql.dialect,
                explicit_null="nullable" in change,
            )
            if "comment" in change and not change["comment"]:
                partial_sql += " COMMENT ''"
            return [
                f"-- {self._sql.t('sql.no_target_definition', table=td.table_name, column=column)}",
                *commented(f"ALTER TABLE {table_q} MODIFY COLUMN {col_q} {partial_sql};"),
            ]
        new = render_definition(replace(current, **change), self._sql.dialect, explicit_null=True)  # type: ignore[arg-type]
        return [f"-- {self._sql.t('sql.column_change', column=column, attributes=', '.join(change))}",
                f"ALTER TABLE {table_q} MODIFY COLUMN {col_q} {new};"]  # fmt: skip

    # ── SQL Server: ALTER COLUMN con tipo y nulabilidad ──────────────────────

    def _render_mssql_column(self, td: TableDiff, column: str, diffs: dict[str, ColumnDiff]) -> list[str]:
        """``ALTER COLUMN`` con tipo y ``NULL``/``NOT NULL`` (sin él, la columna pasa a admitir nulos) (C-17).

        Un ``DEFAULT`` impide cambiar el tipo: se quita antes y se vuelve a crear después.
        """
        table, lines = td.table_name, list[str]()
        if "generated" in diffs:
            return self._render_generated_diff(table, diffs["generated"])
        current = self._target_definition(td, column)
        redefine = "type" in diffs or "nullable" in diffs
        default = current.default if current else None
        if "default" in diffs:
            value = diffs["default"].source_value
            default = None if value.upper() in ("NONE", "NULL", "") else value
        touch_default = "default" in diffs or (redefine and current is not None and current.default is not None)
        if touch_default:
            lines.extend(self._sql.mssql_drop_default_sql(table, column))
        if redefine:
            lines.extend(self._mssql_alter_column(td, column, diffs, current))
        if touch_default and default is not None:
            df_name: str = self._sql.quote(f"DF_{table}_{column}")
            lines.append(
                f"ALTER TABLE {self._sql.quote(table)} ADD CONSTRAINT {df_name} DEFAULT {default} FOR {self._sql.quote(column)};"
            )
        return lines

    def _mssql_alter_column(
        self, td: TableDiff, column: str, diffs: dict[str, ColumnDiff], current: ColumnDefinition | None
    ) -> list[str]:
        table = td.table_name
        known = (
            self._src.source_column(table, column) if current is None else None
        )  # lo que no cambia es igual en el origen
        change = ""
        if "type" in diffs:
            cd = diffs["type"]
            col_type = cd.source_value
            change = "  -- " + self._sql.t(
                "sql.type_change", column=column, old=repr(cd.target_value), new=repr(col_type)
            )
        else:
            col_type = current.type if current else self._src.get_col_type_for_modify(table, column)
        nullable: bool | None = current.nullable if current else (known["nullable"] if known else None)
        if "nullable" in diffs:
            nullable = diffs["nullable"].source_value.upper() in ("YES", "TRUE", "1", "NULL")
        statement = f"ALTER TABLE {self._sql.quote(table)} ALTER COLUMN {self._sql.quote(column)} {col_type}"
        if nullable is None:
            return [
                f"-- {self._sql.t('sql.mssql_alter_needs_null', table=table, column=column)}",
                *commented(f"{statement};{change}"),
            ]
        lines: list[str] = []
        if col_type == self._sql.type_placeholder:
            lines.append(
                f"-- {self._sql.t('sql.mssql_alter_needs_type', placeholder=col_type, table=table, column=column)}"
            )
        return [*lines, f"{statement} {'NULL' if nullable else self._NOT_NULL};{change}"]

    def _can_change_generated(self, table: str, cd: ColumnDiff) -> bool:
        """Solo si es calculada en los dos lados y se guarda igual: en los demás casos se perderían datos."""
        return (
            self._src.writes_expressions(table)
            and bool(cd.source_value and cd.target_value)
            and cd.source_value.rpartition(" ")[2] == cd.target_value.rpartition(" ")[2]
        )

    def _manual_attribute(self, table: str, cd: ColumnDiff) -> list[str]:
        """Cambio que el script no hace: comentario con los dos valores."""
        text = self._sql.t(
            "sql.attribute_change",
            attribute=cd.attribute,
            table=table,
            column=cd.column_name,
            old=repr(cd.target_value),
            new=repr(cd.source_value),
        )
        return [f"-- {text}"]

    def _render_generated_diff(self, table: str, cd: ColumnDiff, column_type: str = "") -> list[str]:
        """Cambio de la expresión de una columna calculada (MariaDB/MySQL la cambian con ``MODIFY COLUMN``).

        Oracle lleva ``column_type``: sin él, deduce el tipo de la expresión y cambia el que tenía la columna (10.7.0).
        """
        table_q, col_q = self._sql.quote(table), self._sql.quote(cd.column_name)
        expression, _, storage = cd.source_value.rpartition(" ")
        if self._sql.dialect == "postgresql" and self._src.same_engine and not cd.source_value:
            return [f"ALTER TABLE {table_q} ALTER COLUMN {col_q} DROP EXPRESSION;"]  # conserva los valores
        if not self._can_change_generated(table, cd):
            return self._manual_attribute(table, cd)
        if self._sql.dialect == "postgresql":
            return [
                f"-- {self._sql.t('sql.pg_set_expression')}",
                f"ALTER TABLE {table_q} ALTER COLUMN {col_q} SET EXPRESSION AS {expression};",
            ]
        if self._sql.dialect == "oracle":
            return self._oracle_generated(table, cd.column_name, column_type, cd.source_value)
        if (
            self._sql.dialect == "sqlserver"
        ):  # no hay ALTER: se recrea, y falla sin cambiar nada si algo depende de ella
            persisted = " PERSISTED" if storage == "STORED" else ""
            return [
                f"ALTER TABLE {table_q} DROP COLUMN {col_q};",
                "GO",
                f"ALTER TABLE {table_q} ADD {col_q} AS {expression}{persisted};",
                "GO",
            ]
        return self._manual_attribute(table, cd)

    @classmethod
    def _existence_columns(cls, td: TableDiff) -> set[str]:
        """Columnas (en minúsculas) que se añaden o se quitan: su definición ya lo dice todo."""
        return {c.column_name.lower() for c in td.column_diffs if c.attribute == "existence"}

    def _render_single_column_diff(self, table: str, cd: ColumnDiff, column_type: str = "") -> list[str]:
        col: str = cd.column_name

        if cd.attribute == "existence":
            return self._render_existence_diff(table, col, cd)

        if cd.attribute == "type":
            clause: str = self._sql.modify_col_type_clause(col, cd.source_value)
            change: str = self._sql.t(
                "sql.type_change", column=col, old=repr(cd.target_value), new=repr(cd.source_value)
            )
            if clause.startswith("--"):
                return [one_line(f"{clause} — {table}, {change}")]
            return [f"ALTER TABLE {self._sql.quote(table)} {clause};  -- {change}"]

        if cd.attribute == "nullable":
            return self._render_nullable_diff(table, col, cd)

        if cd.attribute == "default":
            return self._render_default_diff(table, col, cd)

        if cd.attribute == "generated":
            return self._render_generated_diff(table, cd, column_type)

        if cd.attribute == "primary_key":
            return [
                f"-- {self._sql.t('sql.pk_changed', table=table, column=col, old=repr(cd.target_value), new=repr(cd.source_value))}",
                f"-- {self._sql.t('sql.pk_manual')}",
            ]

        return self._manual_attribute(table, cd)

    def _render_existence_diff(self, table: str, col: str, cd: ColumnDiff) -> list[str]:
        """Genera SQL para cambios de existencia de columna (ADD/DROP).

        Normaliza semántica del comparador ("exists"/"missing") y valores
        legacy de fixtures ("present"/"absent") para robustez.
        """
        src_present: bool = cd.source_value in EXISTS_VALUES
        src_absent: bool = cd.source_value in ABSENT_VALUES

        if src_present:
            # Columna existe en source, falta en target → ADD
            if self._src.source_inspector is not None:
                cols: list[ReflectedColumn] = self._src.fetch_source_columns(table)
                col_info: ReflectedColumn | None = next((c for c in cols if c["name"] == col), None)
                if col_info is not None:
                    return self._render_add_column_with_type(table, col, col_info)
            return [
                f"-- {self._sql.t('sql.add_column_no_type', column=col)}",
                f"ALTER TABLE {self._sql.quote(table)} ADD COLUMN {self._sql.quote(col)} "
                f"{self._sql.t('sql.placeholder.source_type')};  -- {self._sql.t('sql.review_type')}",
            ]
        if src_absent:
            # Columna existe en target, no en source → DROP (en SQL Server, su DEFAULT lo impide: se quita antes)
            drop_default = self._sql.mssql_drop_default_sql(table, col) if self._sql.dialect == "sqlserver" else []
            return [*drop_default, f"ALTER TABLE {self._sql.quote(table)} DROP COLUMN {self._sql.quote(col)};"]
        return [
            f"-- {self._sql.t('sql.unexpected_existence', column=col, old=repr(cd.source_value), new=repr(cd.target_value))}"
        ]

    def _render_nullable_diff(self, table: str, col: str, cd: ColumnDiff) -> list[str]:
        """Cambio de nulabilidad en PostgreSQL, Oracle, SQLite y ``generic``.

        Oracle admite ``MODIFY (col [NOT] NULL)`` sin el tipo; se añade el del origen si se puede leer.
        """
        target_null: bool = cd.source_value.upper() in ("YES", "TRUE", "1", "NULL")
        null_kw: str = "NULL" if target_null else self._NOT_NULL
        table_q, col_q = self._sql.quote(table), self._sql.quote(col)

        if self._sql.dialect == "oracle":
            col_type = (
                self._sql.type_placeholder if self._src.same_engine else self._src.get_col_type_for_modify(table, col)
            )
            if col_type != self._sql.type_placeholder:
                return [f"ALTER TABLE {table_q} MODIFY ({col_q} {col_type} {null_kw});"]
            return [f"ALTER TABLE {table_q} MODIFY ({col_q} {null_kw});"]

        if self._sql.dialect == "sqlite":
            return [one_line(f"{self._sql.sqlite_rebuild_note} — {table}.{col}: {null_kw}")]

        # Standard SQL / PostgreSQL
        if target_null:
            return [f"ALTER TABLE {table_q} ALTER COLUMN {col_q} DROP NOT NULL;"]
        return [f"ALTER TABLE {table_q} ALTER COLUMN {col_q} SET NOT NULL;"]

    def _render_default_diff(self, table: str, col: str, cd: ColumnDiff) -> list[str]:
        """Cambio de ``DEFAULT`` en PostgreSQL, Oracle, SQLite y ``generic``.

        Oracle usa ``MODIFY (col DEFAULT val)``; el resto, ``ALTER COLUMN col SET/DROP DEFAULT``.
        """
        src_default: str = cd.source_value
        is_drop: bool = src_default.upper() in ("NONE", "NULL", "")
        table_q, col_q = self._sql.quote(table), self._sql.quote(col)

        if self._sql.dialect == "oracle":
            if is_drop:
                return [f"ALTER TABLE {table_q} MODIFY ({col_q} DEFAULT NULL);"]
            return [f"ALTER TABLE {table_q} MODIFY ({col_q} DEFAULT {src_default});"]

        if self._sql.dialect == "sqlite":
            change: str = "DROP DEFAULT" if is_drop else f"DEFAULT {src_default}"
            return [one_line(f"{self._sql.sqlite_rebuild_note} — {table}.{col}: {change}")]

        # Generic / PostgreSQL
        if is_drop:
            return [f"ALTER TABLE {table_q} ALTER COLUMN {col_q} DROP DEFAULT;"]
        return [f"ALTER TABLE {table_q} ALTER COLUMN {col_q} SET DEFAULT {src_default};"]
