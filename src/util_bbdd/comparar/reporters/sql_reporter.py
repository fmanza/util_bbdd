"""Reporter de SchemaDiff en formato SQL — script de nivelación de esquemas.

El script generado transforma el esquema **destino** para que coincida con
el esquema **origen**, siguiendo la semántica de ``SchemaDiff``:

- ``status="added"``   → el objeto existe en source, falta en target → **CREATE** en target.
- ``status="removed"`` → el objeto existe en target, falta en source → **DROP** de target.
- ``status="modified"``→ el objeto existe en ambos con diferencias → **ALTER** en target.

Cuando se proporciona un ``source_inspector`` (``sqlalchemy.engine.Inspector``),
el script emite SQL completo y ejecutable:

- Tablas ``added``        → ``CREATE TABLE`` con columnas, tipos, NOT NULL, DEFAULT, PK e índices secundarios; sus
                            FOREIGN KEY, con ``ALTER TABLE`` al final (en SQLite, dentro del ``CREATE``).
- Columnas ``added``      → ``ALTER TABLE … ADD COLUMN col TIPO [NOT NULL] [DEFAULT val]``.
- Cambios de columna      → en MariaDB/MySQL, un solo ``MODIFY COLUMN`` por columna con su definición completa: la del
                            destino (``TableDiff.target_columns``) con los cambios encima. En SQL Server,
                            ``ALTER COLUMN`` con tipo y nulabilidad; en PostgreSQL y Oracle, una sentencia por atributo.
- ``CommentDiff``         → ``COMMENT ON TABLE/COLUMN`` (PostgreSQL/Oracle/generic),
                            ``ALTER TABLE … COMMENT`` (MariaDB/MySQL),
                            ``-- ⚠`` placeholder (SQLite/SQL Server).

Lo que no se puede escribir entero para el motor destino (un índice o un ``CHECK`` con expresiones de otro motor, un
``MODIFY COLUMN`` sin la definición de la columna) queda comentado: nunca se escribe recortado (9.8.0).

Sin ``source_inspector`` se emiten bloques de comentario ``-- ⚠`` indicando
qué información falta y dónde obtenerla.

El orden de las secciones garantiza la viabilidad de ejecución secuencial:
0. DROP de las vistas eliminadas, primero las que usan a otras (10.8.0).
1. DROP de las foreign keys de las tablas eliminadas y de las que apuntan a ellas.
2. DROP de tablas eliminadas, primero las que referencian a otras.
3. CREATE de tablas añadidas.
4. Tablas modificadas: DROP de FKs; índices y ``CHECK`` que sobran, columnas, ``CHECK``, índices y comentarios; y ADD de
   FKs al final, cuando existen todas las columnas y claves; después, las de las tablas nuevas (11.2.0).
5. Vistas, primero las que usan otras.
6. Rutinas. Una función nueva que usa una tabla o una vista va antes que ella (10.7.0).

Lo que ya existe se nombra como en el destino, que puede tener otras mayúsculas (10.8.0).

El script se ejecuta con el schema destino como schema por defecto. Los nombres van sin schema, salvo los de otro schema y, en
SQL Server, los que lo llevan en su definición (10.7.0).
"""

from __future__ import annotations

import logging

from typing import TYPE_CHECKING, LiteralString

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from sqlalchemy.engine import Inspector

    from util_bbdd.comparar.models import (
        ForeignKeyDiff,
        RoutineDiff,
        SchemaDiff,
        TableDiff,
    )


from util_bbdd._core.exceptions import SchemaDiffValidationError
from util_bbdd._core.i18n import Translator

from ._base import DdlNormalizer, not_compared_texts
from ._sql_columns import EXISTS_VALUES, ColumnSql
from ._sql_definitions import DefinitionSql
from ._sql_source import SourceSchema
from ._sql_syntax import SqlSyntax, one_line
from ._sql_tables import TableSql

# ---------------------------------------------------------------------------
# Constantes de módulo — compartidas entre varias clases (política _base.py)
# ---------------------------------------------------------------------------

#: Dialectos reconocidos por ``SqlDiffReporter``.
SUPPORTED_DIALECTS: frozenset[str] = frozenset(
    {
        "generic",
        "mariadb",
        "mysql",
        "postgresql",
        "sqlserver",
        "oracle",
        "sqlite",
    },
)


class SqlDiffReporter:
    """Genera un script ``.sql`` de nivelación a partir de un ``SchemaDiff``.

    Implementa ``DiffReporterProtocol``.

    El script producido es **orientado al motor destino**: transforma el
    esquema destino para que refleje el esquema origen.

    Cuando se proporciona ``source_inspector``, el reporter puede generar
    SQL completo y ejecutable para tablas y columnas nuevas, consultando los
    metadatos reales del esquema origen vía ``sqlalchemy.engine.Inspector``.
    Sin inspector, los bloques de creación se emiten como comentarios ``-- ⚠``
    con instrucciones para el operador.

    Args:
        dialect: Motor objetivo del script.  Controla la sintaxis de
            ``ALTER COLUMN``, ``DROP INDEX``, ``DROP FOREIGN KEY``,
            ``ADD COLUMN``, ``MODIFY COLUMN`` y ``COMMENT ON``.
            Valores aceptados: ``"generic"``, ``"mariadb"``, ``"mysql"``,
            ``"postgresql"``, ``"sqlserver"``, ``"oracle"``, ``"sqlite"``.
        source_inspector: Inspector de SQLAlchemy conectado al esquema origen.
            Cuando se proporciona, habilita la generación de ``CREATE TABLE``
            completo (columnas, PK, FK, índices), ``ADD COLUMN tipo_real``,
            ``MODIFY COLUMN`` con tipo real para cambios de nullable/DEFAULT y
            ``MODIFY COLUMN … COMMENT`` para MariaDB/MySQL.
            Si es ``None`` (por defecto), se emiten placeholders ``-- ⚠``.
        source_schema: Nombre del schema origen para ``Inspector.get_columns``
            e ``Inspector.get_pk_constraint``.  Normalmente ``None`` para el
            schema por defecto del motor.
        translator: Idioma de los comentarios ``--`` y de los marcadores para el operador (``<TIPO>``…); el SQL no se
            traduce. Por defecto, español (5.10.0).

    Raises:
        ValueError: Si ``dialect`` no es uno de los valores reconocidos.
    """

    def __init__(
        self,
        dialect: str = "generic",
        source_inspector: Inspector | None = None,
        source_schema: str | None = None,
        *,
        translator: Translator | None = None,
    ) -> None:
        normalized: str = dialect.strip().lower()
        if normalized not in SUPPORTED_DIALECTS:
            msg = f"Dialect '{dialect}' no soportado. Válidos: {sorted(SUPPORTED_DIALECTS)}"
            raise SchemaDiffValidationError(
                msg,
                operation="SqlDiffReporter.init",
                details=f"dialect={normalized}",
            )
        self.logger: logging.Logger = logging.getLogger(__name__)
        self._sql = SqlSyntax(normalized, translator or Translator())
        self._src = SourceSchema(self._sql, source_inspector, source_schema)
        self._table_sql = TableSql(self._sql, self._src)
        self._column_sql = ColumnSql(self._sql, self._src)
        self._definition_sql = DefinitionSql(self._sql, self._src)
        self._dropped_fks: set[tuple[str, str]] = set()
        self._column_lines: dict[str, list[str]] = {}

    # ------------------------------------------------------------------
    # Contrato público
    # ------------------------------------------------------------------

    def render(self, diff: SchemaDiff, output: Path) -> Path:
        """Genera el script ``.sql`` en la ruta indicada.

        Args:
            diff: Resultado de la comparación de esquemas.
            output: Ruta completa del fichero ``.sql`` a generar.

        Returns:
            La ruta del fichero generado.
        """
        self._sql.start()
        self._src.start(diff)
        diff = self._src.names.rewrite(diff)
        self._dropped_fks = set()
        output.parent.mkdir(parents=True, exist_ok=True)
        script: str = self._build_script(diff)
        output.write_text(script, encoding="utf-8")
        self.logger.info("SQL diff script generado: %s", output)
        return output

    # ------------------------------------------------------------------
    # Construcción del script
    # ------------------------------------------------------------------

    def _build_script(self, diff: SchemaDiff) -> str:
        lines: list[str] = []
        lines.extend(self._render_header(diff))

        if not diff.has_differences:
            lines.append(f"-- {self._sql.t('meta.no_differences')}")
            return "\n".join(lines) + "\n"

        removed: list[TableDiff] = [td for td in diff.table_diffs if td.status == "removed"]
        added: list[TableDiff] = [td for td in diff.table_diffs if td.status == "added"]
        modified: list[TableDiff] = [td for td in diff.table_diffs if td.status == "modified"]

        if self._src.source_inspector is not None:
            names = [self._src.names.source_table(td.table_name) for td in diff.table_diffs if self._needs_source(td)]
            self._src.prefetch_source(names)

        # Antes que el resto: lo que dependa de una columna que queda comentada tampoco se ejecuta
        self._column_lines = {td.table_name: self._column_sql.render_column_diffs(td) for td in modified}

        # Antes que las tablas: PostgreSQL no quita una tabla o una columna que usa una vista
        first_views, other_views = self._definition_sql.split_views(diff.view_diffs)
        if first_views:
            lines.extend(self._section(self._sql.t("sql.section.dropped_views")))
            lines.extend(self._definition_sql.render_view_diffs(first_views))

        if removed:
            lines.extend(self._section(self._sql.t("sql.section.dropped")))
            lines.extend(self._render_dropped_tables(removed, modified))

        tables: list[str] = []
        if added:
            tables.extend(self._section(self._sql.t("sql.section.added")))
            tables.extend(self._render_added_tables(added))

        if modified:
            tables.extend(self._section(self._sql.t("sql.section.modified")))
            tables.extend(self._render_modified_tables(modified))

        if self._src.source_inspector is not None:
            for td in added:
                fks = self._table_sql.new_table_fks(td.table_name)
                tables.extend(self._table_block(td, [("section.foreign_keys", fks)]))

        views: list[str] = []
        if other_views:
            views.extend(self._section(self._sql.t("sql.section.views")))
            views.extend(self._definition_sql.render_view_diffs(other_views))

        # Una función nueva va justo antes de lo primero que la usa: sin ella, esa sentencia falla
        routines = list(diff.routine_diffs)
        for part in (tables, views):
            first = self._definition_sql.new_functions_used(routines, part)
            lines.extend(self._routines(first))
            lines.extend(part)
            routines = [rd for rd in routines if rd not in first]
        lines.extend(self._routines(routines))

        lines_str: str = "\n".join(lines)
        return f"{lines_str}\n"

    def _routines(self, routines: Sequence[RoutineDiff]) -> list[str]:
        if not routines:
            return []
        title = self._section(self._sql.t("sql.section.routines"))
        return [*title, *self._definition_sql.render_routine_diffs(tuple(routines))]

    # ------------------------------------------------------------------
    # Secciones principales
    # ------------------------------------------------------------------

    @classmethod
    def _needs_source(cls, td: TableDiff) -> bool:
        """Si para escribir los cambios de la tabla hay que leer algo de ella en el origen."""
        return td.status == "added" or any(
            c.attribute == "existence" and c.source_value in EXISTS_VALUES for c in td.column_diffs
        )

    def _render_dropped_tables(self, tables: list[TableDiff], modified: Sequence[TableDiff] = ()) -> list[str]:
        """DROP de tablas, después de quitar las FKs propias y las que apuntan a ellas (C-6)."""
        lines: list[str] = []
        names = {td.table_name.lower() for td in tables}
        fks: list[tuple[str, ForeignKeyDiff]] = [(td.table_name, fk) for td in tables for fk in td.fk_diffs]
        fks += [
            (td.table_name, fk)
            for td in modified
            for fk in td.fk_diffs
            if fk.status != "added" and not fk.target_referred_schema and fk.target_referred_table.lower() in names
        ]
        for table_name in dict.fromkeys(table for table, _ in fks):
            lines.append(f"-- {self._sql.t('sql.fk_constraints_in', table=table_name)}")
            lines.extend(self._drop_fk_sql(table, fk) for table, fk in fks if table == table_name)
        if lines:
            lines.append("")
        tpl: str = SqlSyntax.DROP_TABLE.get(self._sql.dialect, SqlSyntax.DROP_TABLE["generic"])
        for td in self._referencing_first(tables):
            lines.append(tpl.format(table=self._sql.quote(td.table_name)))
            lines.append("")
        return lines

    @staticmethod
    def _referencing_first(tables: list[TableDiff]) -> list[TableDiff]:
        """Las tablas que referencian a otra eliminada, antes que ella; en un ciclo, en el orden recibido."""
        pending = list(tables)
        ordered: list[TableDiff] = []
        while pending:
            referenced = {
                fk.target_referred_table.lower()
                for td in pending
                for fk in td.fk_diffs
                if not fk.target_referred_schema and fk.target_referred_table.lower() != td.table_name.lower()
            }
            ready = [td for td in pending if td.table_name.lower() not in referenced] or pending
            ordered.extend(ready)
            pending = [td for td in pending if td not in ready]
        return ordered

    def _drop_fk_sql(self, table: str, fk: ForeignKeyDiff) -> str:
        self._dropped_fks.add((table, fk.fk_name))
        return self._sql.alter_table_sql(table, self._sql.drop_fk_clause(fk.fk_name))

    def _render_added_tables(self, tables: list[TableDiff]) -> list[str]:
        """Genera SQL para tablas nuevas.

        Con ``source_inspector`` disponible emite ``CREATE TABLE`` completo
        (columnas, PK e índices secundarios post-tabla; las FK van al final del script salvo en SQLite).
        Sin inspector emite un bloque de comentario ``-- ⚠`` con instrucciones
        y la causa del fallback para facilitar el diagnóstico.

        Con inspector, las tablas se crean después de las tablas nuevas a las que referencian sus FKs
        (:meth:`_order_by_foreign_keys`); las que forman un ciclo van al final (en SQLite, con un aviso).
        """
        lines: list[str] = []
        if self._src.source_inspector is not None:
            tables, cyclic = self._order_by_foreign_keys(tables)
            if cyclic and self._sql.dialect == "sqlite":
                lines.append(f"-- {self._sql.t('sql.fk_cycle', tables=', '.join(cyclic))}")
        for td in tables:
            if self._src.source_inspector is not None:
                lines.extend(self._table_sql.render_create_table_from_inspector(td.table_name))
            else:
                lines.extend(
                    self._table_sql.render_added_table_placeholder(
                        td.table_name,
                        reason=self._sql.t("sql.reason.no_inspector"),
                    ),
                )
            lines.append("")
        return lines

    def _order_by_foreign_keys(self, tables: list[TableDiff]) -> tuple[list[TableDiff], list[str]]:
        """Ordena las tablas nuevas para que cada una se cree después de las tablas nuevas que referencia.

        Kahn por niveles sobre las FKs del Inspector origen: dentro de cada nivel se conserva el orden recibido
        (alfabético, el del comparador). Solo cuentan las FKs hacia otra tabla nueva del mismo schema; las
        autorreferencias no imponen orden. Las tablas que forman un ciclo (o dependen de uno) no tienen orden
        posible y se devuelven al final, en el orden recibido.

        Returns:
            (tablas ordenadas, nombres de las tablas sin orden posible por un ciclo de FKs).
        """
        by_lower: dict[str, str] = {td.table_name.lower(): td.table_name for td in tables}
        deps: dict[str, set[str]] = {}
        for td in tables:
            deps[td.table_name] = {
                by_lower[ref.lower()]
                for fk in self._src.fetch_source_foreign_keys(td.table_name)
                if (ref := fk.get("referred_table"))
                and ref.lower() in by_lower
                and by_lower[ref.lower()] != td.table_name
                and not fk.get("referred_schema")
            }

        done: set[str] = set()
        ordered: list[TableDiff] = []
        pending: list[TableDiff] = list(tables)
        while pending:
            ready: list[TableDiff] = [td for td in pending if deps[td.table_name] <= done]
            if not ready:
                break
            ordered.extend(ready)
            done.update(td.table_name for td in ready)
            pending = [td for td in pending if td.table_name not in done]
        return ordered + pending, [td.table_name for td in pending]

    def _render_modified_tables(self, tables: list[TableDiff]) -> list[str]:
        """Tablas modificadas en tres pasadas: quitar FKs, cambiar cada tabla y añadir FKs."""
        lines: list[str] = []
        for td in tables:
            drops = [
                self._drop_fk_sql(td.table_name, fk)
                for fk in td.fk_diffs
                if self._has_fk_to_drop(td.table_name, fk) and not self._fk_uses_unread(td.table_name, fk)
            ]
            lines.extend(self._table_block(td, [("section.foreign_keys", drops)]))
        for td in tables:
            lines.extend(self._render_modified_table(td))
        for td in tables:
            adds = [
                line for fk in td.fk_diffs if fk.status != "removed" for line in self._add_fk_lines(td.table_name, fk)
            ]
            lines.extend(self._table_block(td, [("section.foreign_keys", adds)]))
        return lines

    def _has_fk_to_drop(self, table: str, fk: ForeignKeyDiff) -> bool:
        return fk.status != "added" and (table, fk.fk_name) not in self._dropped_fks

    def _fk_uses_unread(self, table: str, fk: ForeignKeyDiff) -> bool:
        referred = (
            "" if fk.source_referred_schema else fk.source_referred_table
        )  # la de otro schema no la crea el script
        return fk.status != "removed" and self._sql.fk_uses_unread(
            table, fk.source_columns, referred, fk.source_referred_columns
        )

    def _add_fk_lines(self, table: str, fk: ForeignKeyDiff) -> list[str]:
        """``ADD`` de la clave; si usa algo que ha quedado comentado, también comentada y con su ``DROP`` si no se hizo."""
        add = self._table_sql.add_fk_sql(table, fk)
        if not self._fk_uses_unread(table, fk):
            return add
        drop = [self._sql.alter_table_sql(table, self._sql.drop_fk_clause(fk.fk_name))]
        return self._sql.comment_dependent(table, [*(drop if self._has_fk_to_drop(table, fk) else []), *add])

    def _table_block(self, td: TableDiff, sections: list[tuple[str, list[str]]]) -> list[str]:
        """``-- Tabla: x`` y sus apartados con contenido; nada si no hay ninguno."""
        lines: list[str] = []
        for key, content in sections:
            if content:
                lines += [f"-- {self._sql.t(key)}:", *content]
        return [f"-- {self._sql.t('sql.table', table=td.table_name)}", *lines, ""] if lines else []

    def _render_modified_table(self, td: TableDiff) -> list[str]:
        table = td.table_name
        kept_indexes = [i for i in td.index_diffs if i.status == "removed" or self._table_sql.index_statement(i, table)]
        manual_indexes = [i for i in td.index_diffs if i not in kept_indexes]
        dependent = [i for i in kept_indexes if i.status != "removed" and self._table_sql.index_uses_unread(i, table)]
        kept_indexes = [i for i in kept_indexes if i not in dependent]
        drop_indexes = [self._sql.drop_index_sql(i, table) for i in kept_indexes if i.status != "added"]
        create_indexes = [
            DdlNormalizer.terminated(self._table_sql.index_statement(i, table), self._sql.dialect)
            for i in kept_indexes
            if i.status != "removed"
        ]
        create_indexes += [line for i in manual_indexes for line in self._table_sql.manual_index(i, table)]
        for i in dependent:
            drop = [self._sql.drop_index_sql(i, table)] if i.status != "added" else []
            create = DdlNormalizer.terminated(self._table_sql.index_statement(i, table), self._sql.dialect)
            create_indexes += self._sql.comment_dependent(table, [*drop, create])
        drop_checks, add_checks = self._table_sql.render_constraint_diffs(td)
        return self._table_block(
            td,
            [
                ("section.indexes", drop_indexes),
                ("section.constraints", drop_checks),
                ("section.columns", self._column_lines[table]),
                ("section.constraints", add_checks),
                ("section.indexes", create_indexes),
                ("section.comments", self._table_sql.render_comment_diffs(td)),
            ],
        )

    # ------------------------------------------------------------------
    # Helpers de formato
    # ------------------------------------------------------------------

    def _render_header(self, diff: SchemaDiff) -> list[str]:
        sep: LiteralString = "-" * 70
        inspector_note = (
            self._sql.t("sql.header.mode_with_inspector")
            if self._src.source_inspector is not None
            else self._sql.t("sql.header.mode_without_inspector")
        )
        unread = not_compared_texts(diff, self._sql.tr)
        return [
            f"-- {sep}",
            f"-- {self._sql.t('sql.header.title')}",
            f"-- {self._sql.t('sql.header.source', label=diff.source_label)}",
            f"-- {self._sql.t('sql.header.target', label=diff.target_label)}",
            f"-- {self._sql.t('sql.header.engine', dialect=self._sql.dialect)}",
            f"-- {self._sql.t('sql.header.mode', mode=inspector_note)}",
            f"-- {self._sql.t('sql.header.note_1')}",
            f"-- {self._sql.t('sql.header.note_2')}",
            f"-- {self._sql.t('sql.header.note_3')}",
            f"-- {self._sql.t('sql.header.note_4')}",
            *([f"-- {self._sql.t('sql.header.not_compared')}"] if unread else []),
            *(f"--   · {one_line(text)}" for text in unread),
            f"-- {sep}",
            "",
        ]

    @staticmethod
    def _section(title: str) -> list[str]:
        return [
            f"-- {'=' * 66}",
            f"-- {title}",
            f"-- {'=' * 66}",
            "",
        ]
