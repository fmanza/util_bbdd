"""Reporter de SchemaDiff en formato SQL — script de nivelación de esquemas.

El script generado transforma el esquema **destino** para que coincida con
el esquema **origen**, siguiendo la semántica de ``SchemaDiff``:

- ``status="added"``   → el objeto existe en source, falta en target → **CREATE** en target.
- ``status="removed"`` → el objeto existe en target, falta en source → **DROP** de target.
- ``status="modified"``→ el objeto existe en ambos con diferencias → **ALTER** en target.

Cuando se proporciona un ``source_inspector`` (``sqlalchemy.engine.Inspector``),
el script emite SQL completo y ejecutable:

- Tablas ``added``        → ``CREATE TABLE`` con columnas, tipos, NOT NULL, DEFAULT, PK,
                            FOREIGN KEY constraints e índices secundarios.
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
1. DROP de las foreign keys de las tablas eliminadas y de las que apuntan a ellas.
2. DROP de tablas eliminadas, primero las que referencian a otras.
3. CREATE de tablas añadidas.
4. Tablas modificadas: DROP de FKs; índices y ``CHECK`` que sobran, columnas, ``CHECK``, índices y comentarios; y ADD de
   FKs al final, cuando existen todas las columnas y claves.
5. Vistas.
6. Rutinas.

Los nombres van sin schema: el script se ejecuta con el schema destino como schema por defecto.
"""

from __future__ import annotations

import logging
import re

from dataclasses import replace
from typing import TYPE_CHECKING, ClassVar, Literal, LiteralString, cast

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from sqlalchemy.engine import Inspector
    from sqlalchemy.engine.interfaces import (
        ReflectedColumn,
        ReflectedForeignKeyConstraint,
        ReflectedIndex,
        ReflectedPrimaryKeyConstraint,
    )
    from sqlalchemy.sql.compiler import IdentifierPreparer

    from util_bbdd.comparar.models import (
        ColumnDiff,
        ConstraintDiff,
        ForeignKeyDiff,
        RoutineDiff,
        SchemaDiff,
        TableDiff,
        ViewDiff,
    )

from sqlalchemy.dialects import mssql, mysql, oracle, postgresql, sqlite as sqlite_dialect
from sqlalchemy.engine.default import DefaultDialect
from sqlalchemy.exc import DatabaseError, OperationalError

from util_bbdd._core.exceptions import SchemaDiffValidationError
from util_bbdd._core.i18n import Translator
from util_bbdd.comparar._columns import (
    MYSQL_ENGINES,
    column_definition,
    render_definition,
    unqualify,
)
from util_bbdd.comparar._constraints import column_checks
from util_bbdd.comparar._indexes import index_info
from util_bbdd.comparar._sides import Side
from util_bbdd.comparar.models import ColumnDefinition, IndexDiff
from util_bbdd.metadata.model import Kind
from util_bbdd.metadata.reflection import TableMetadata, prefetch_table_metadata, schema_details

from ._base import DdlNormalizer, not_compared_texts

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


#: Nombres de restricción que pone el motor (Oracle, SQL Server): no se reutilizan en otro schema.
_GENERATED_CONSTRAINT: re.Pattern[str] = re.compile(
    r"^(?:SYS_C\d+|CONSTRAINT_\d+|(?:FK|CK|UQ)__.+__[0-9A-F]{8,16})$", re.IGNORECASE
)
_COLLATE: re.Pattern[str] = re.compile(r"\s+COLLATE\s+(?:\"[^\"]*\"|\S+)", re.IGNORECASE)


def _commented(sql: str) -> list[str]:
    """``sql`` como comentario, línea a línea: ninguna queda fuera del ``--``."""
    return [f"-- {line}" for line in sql.splitlines()]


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

    # ------------------------------------------------------------------
    # Sintaxis dialect-específica (ClassVars de estrategia)
    # ------------------------------------------------------------------

    #: Template estándar para MODIFY COLUMN (generic, mariadb, mysql).
    _MODIFY_COL_TEMPLATE: ClassVar[str] = "MODIFY COLUMN {col} {type}"

    #: Template estándar para DROP INDEX (mariadb, mysql, sqlserver).
    _DROP_INDEX_ON_TABLE_TEMPLATE: ClassVar[str] = "DROP INDEX {name} ON {table};"

    #: Template estándar para DROP TABLE con IF EXISTS.
    _DROP_TABLE_IF_EXISTS_TEMPLATE: ClassVar[str] = "DROP TABLE IF EXISTS {table};"

    #: Template estándar para DROP VIEW con IF EXISTS.
    _DROP_VIEW_IF_EXISTS_TEMPLATE: ClassVar[str] = "DROP VIEW IF EXISTS {name};"

    #: Template estándar para DROP CONSTRAINT.
    _DROP_CONSTRAINT_TEMPLATE: ClassVar[str] = "DROP CONSTRAINT {name}"

    #: Template estándar para DROP ROUTINE con IF EXISTS.
    _DROP_ROUTINE_IF_EXISTS_TEMPLATE: ClassVar[str] = "DROP {rtype} IF EXISTS {name};"

    #: Template base para CREATE TABLE sin IF NOT EXISTS.
    _CREATE_TABLE_TEMPLATE: ClassVar[str] = "CREATE TABLE {table}"

    #: Template para CREATE TABLE IF NOT EXISTS (mariadb, mysql, postgresql, sqlite).
    _CREATE_TABLE_IF_NOT_EXISTS_TEMPLATE: ClassVar[str] = "CREATE TABLE IF NOT EXISTS {table}"

    #: Template base para ADD COLUMN (generic, mariadb, mysql, postgresql, sqlite).
    _ADD_COLUMN_TEMPLATE: ClassVar[str] = "ALTER TABLE {table} ADD COLUMN {col} {definition};"

    #: Template para cambiar el tipo de una columna existente.
    #: Placeholders: {col}, {type}
    _MODIFY_COL_TYPE: ClassVar[dict[str, str]] = {
        "generic": _MODIFY_COL_TEMPLATE,
        "mariadb": _MODIFY_COL_TEMPLATE,
        "mysql": _MODIFY_COL_TEMPLATE,
        "postgresql": "ALTER COLUMN {col} TYPE {type}",
        "sqlserver": "ALTER COLUMN {col} {type}",
        "oracle": "MODIFY ({col} {type})",
        "sqlite": "-- ⚠ SQLite: ALTER COLUMN no soportado; recrear tabla manualmente",
    }

    #: Template para DROP INDEX.  Placeholders: {name}, {table}
    _DROP_INDEX: ClassVar[dict[str, str]] = {
        "generic": "DROP INDEX {name};",
        "mariadb": _DROP_INDEX_ON_TABLE_TEMPLATE,
        "mysql": _DROP_INDEX_ON_TABLE_TEMPLATE,
        "postgresql": "DROP INDEX IF EXISTS {name};",
        "sqlserver": _DROP_INDEX_ON_TABLE_TEMPLATE,
        "oracle": "DROP INDEX {name};",
        "sqlite": "DROP INDEX IF EXISTS {name};",
    }

    #: Template para eliminar una FK dentro de ALTER TABLE.  Placeholder: {name}
    _DROP_FK: ClassVar[dict[str, str]] = {
        "generic": _DROP_CONSTRAINT_TEMPLATE,
        "mariadb": "DROP FOREIGN KEY {name}",
        "mysql": "DROP FOREIGN KEY {name}",
        "postgresql": "DROP CONSTRAINT IF EXISTS {name}",
        "sqlserver": _DROP_CONSTRAINT_TEMPLATE,
        "oracle": _DROP_CONSTRAINT_TEMPLATE,
        "sqlite": "-- ⚠ SQLite: DROP CONSTRAINT no soportado; recrear tabla manualmente",
    }

    #: Prefijo DROP TABLE; los dialectos compatibles añaden IF EXISTS.
    _DROP_TABLE: ClassVar[dict[str, str]] = {
        "generic": "DROP TABLE {table};",
        "mariadb": _DROP_TABLE_IF_EXISTS_TEMPLATE,
        "mysql": _DROP_TABLE_IF_EXISTS_TEMPLATE,
        "postgresql": _DROP_TABLE_IF_EXISTS_TEMPLATE,
        "sqlserver": _DROP_TABLE_IF_EXISTS_TEMPLATE,
        "oracle": "DROP TABLE {table};",
        "sqlite": _DROP_TABLE_IF_EXISTS_TEMPLATE,
    }

    #: DROP VIEW; algunos dialectos soportan IF EXISTS.
    _DROP_VIEW: ClassVar[dict[str, str]] = {
        "generic": "DROP VIEW {name};",
        "mariadb": _DROP_VIEW_IF_EXISTS_TEMPLATE,
        "mysql": _DROP_VIEW_IF_EXISTS_TEMPLATE,
        "postgresql": _DROP_VIEW_IF_EXISTS_TEMPLATE,
        "sqlserver": _DROP_VIEW_IF_EXISTS_TEMPLATE,
        "oracle": "DROP VIEW {name};",
        "sqlite": _DROP_VIEW_IF_EXISTS_TEMPLATE,
    }

    #: DROP PROCEDURE; Oracle y SQL Server no distinguen PROCEDURE de FUNCTION en DROP.
    _DROP_ROUTINE: ClassVar[dict[str, str]] = {
        "generic": "DROP {rtype} {name};",
        "mariadb": _DROP_ROUTINE_IF_EXISTS_TEMPLATE,
        "mysql": _DROP_ROUTINE_IF_EXISTS_TEMPLATE,
        "postgresql": _DROP_ROUTINE_IF_EXISTS_TEMPLATE,
        "sqlserver": _DROP_ROUTINE_IF_EXISTS_TEMPLATE,
        "oracle": "DROP {rtype} {name};",
        "sqlite": "-- ⚠ SQLite: rutinas no soportadas nativamente",
    }

    #: Prefijo CREATE TABLE por dialecto.  Los dialectos que soportan
    #: ``IF NOT EXISTS`` lo incluyen; Oracle y SQL Server no lo tienen.
    _CREATE_TABLE_PREFIX: ClassVar[dict[str, str]] = {
        "generic": _CREATE_TABLE_TEMPLATE,
        "mariadb": _CREATE_TABLE_IF_NOT_EXISTS_TEMPLATE,
        "mysql": _CREATE_TABLE_IF_NOT_EXISTS_TEMPLATE,
        "postgresql": _CREATE_TABLE_IF_NOT_EXISTS_TEMPLATE,
        "sqlserver": _CREATE_TABLE_TEMPLATE,
        "oracle": _CREATE_TABLE_TEMPLATE,
        "sqlite": _CREATE_TABLE_IF_NOT_EXISTS_TEMPLATE,
    }

    #: Template ADD COLUMN por dialecto.
    #: Placeholder ``{definition}`` = tipo + NOT NULL + DEFAULT concatenados.
    #: SQL Server omite la palabra ``COLUMN``; Oracle envuelve en paréntesis.
    _ADD_COLUMN: ClassVar[dict[str, str]] = {
        "generic": _ADD_COLUMN_TEMPLATE,
        "mariadb": _ADD_COLUMN_TEMPLATE,
        "mysql": _ADD_COLUMN_TEMPLATE,
        "postgresql": _ADD_COLUMN_TEMPLATE,
        "sqlserver": "ALTER TABLE {table} ADD {col} {definition};",
        "oracle": "ALTER TABLE {table} ADD ({col} {definition});",
        "sqlite": _ADD_COLUMN_TEMPLATE,
    }

    #: Valores ``source_value`` que indican "columna presente en origen".
    #: Maneja tanto la semántica del ``SchemaComparator`` (``"exists"``) como
    #: valores de fixtures legacy (``"present"``).
    _EXISTS_VALUES: ClassVar[frozenset[str]] = frozenset({"present", "exists"})

    #: Valores ``source_value`` que indican "columna ausente en origen".
    _ABSENT_VALUES: ClassVar[frozenset[str]] = frozenset({"absent", "missing"})

    #: Literal "NOT NULL" para constraints de columna.
    _NOT_NULL: ClassVar[str] = "NOT NULL"

    #: Placeholder del tipo de columna cuando no hay Inspector origen o la columna no aparece en él.
    _TYPE_PLACEHOLDER: ClassVar[str] = "<TIPO>"

    #: Aviso para los cambios que ``ALTER TABLE`` de SQLite no admite (solo RENAME, ADD COLUMN y DROP COLUMN).
    _SQLITE_REBUILD_NOTE: ClassVar[str] = "-- ⚠ SQLite: ALTER TABLE no admite este cambio; recrear la tabla manualmente"

    #: Clave de catálogo (namespace ``comparar``) de las plantillas que son un aviso ``--`` en lugar de SQL: las
    #: ClassVar conservan el texto español (compatibilidad) y la salida usa el del idioma (5.10.0).
    _COMMENT_TEMPLATE_KEYS: ClassVar[dict[str, str]] = {
        "-- ⚠ SQLite: ALTER COLUMN no soportado; recrear tabla manualmente": "sql.sqlite_alter_column",
        "-- ⚠ SQLite: DROP CONSTRAINT no soportado; recrear tabla manualmente": "sql.sqlite_drop_constraint",
        "-- ⚠ SQLite: rutinas no soportadas nativamente": "sql.sqlite_routines",
    }

    #: Factoría de ``Dialect`` de SQLAlchemy por dialecto, usada solo para obtener su
    #: ``identifier_preparer`` (citado de identificadores dialect-aware). No se usa para
    #: compilar ni ejecutar SQL.
    _DIALECT_FACTORY: ClassVar[dict[str, type[DefaultDialect]]] = {
        "generic": DefaultDialect,
        "mariadb": mysql.dialect,
        "mysql": mysql.dialect,
        "postgresql": postgresql.dialect,
        "sqlserver": mssql.dialect,
        "oracle": oracle.dialect,
        "sqlite": sqlite_dialect.dialect,
    }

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
        self._tr: Translator = translator or Translator()
        #: Aviso de SQLite y marcador de tipo en el idioma de salida (``_SQLITE_REBUILD_NOTE``/``_TYPE_PLACEHOLDER``
        #: conservan el español).
        self._sqlite_rebuild_note: str = f"-- {self._t('sql.sqlite_rebuild')}"
        self._type_placeholder: str = self._t("sql.placeholder.type")
        self._dialect: str = normalized
        self._identifier_preparer: IdentifierPreparer = self._DIALECT_FACTORY[normalized]().identifier_preparer
        self._source_inspector: Inspector | None = source_inspector
        self._source_schema: str | None = source_schema
        #: Caché de columnas SA por nombre de tabla.  Evita consultas repetidas
        #: al Inspector para la misma tabla en un mismo render.
        self._col_cache: dict[str, list[ReflectedColumn]] = {}
        #: Caché de foreign keys SA por nombre de tabla.
        self._fk_cache: dict[str, list[ReflectedForeignKeyConstraint]] = {}
        #: Caché de índices SA por nombre de tabla.
        self._idx_cache: dict[str, list[ReflectedIndex]] = {}
        #: Mensaje de error por tabla cuando get_columns() falla.  Permite
        #: incluir la causa exacta del fallback en el placeholder ``-- ⚠``.
        self._col_error_cache: dict[str, str] = {}
        #: Contador de variables T-SQL ``@df_N`` (una por DEFAULT a eliminar en SQL Server) dentro de un render.
        self._mssql_default_seq: int = 0
        #: Lecturas del origen vía ``metadata.reflection`` (ADR-003): precargadas por lotes para las tablas nuevas y,
        #: para el resto, tabla a tabla.
        self._source_tables: TableMetadata | None = None
        #: Origen con los detalles del catálogo (tipos nativos, CHECK, expresiones de índice) de las tablas que crear.
        self._source: Side | None = None
        self._source_engine: str = ""
        #: Tablas cuyas expresiones pueden diferir solo por la versión del motor: sus cambios van comentados.
        self._review_tables: frozenset[str] = frozenset()
        self._dropped_fks: set[tuple[str, str]] = set()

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
        self._col_cache = {}
        self._fk_cache = {}
        self._idx_cache = {}
        self._col_error_cache = {}
        self._mssql_default_seq = 0
        self._source = Side(self._source_inspector, self._source_schema) if self._source_inspector else None
        self._source_engine = diff.source_engine or (self._source.engine if self._source else "")
        self._review_tables = frozenset(
            n.object_name for n in diff.not_compared if n.code == "EXPRESSIONS_OTHER_VERSION"
        )
        self._dropped_fks = set()
        output.parent.mkdir(parents=True, exist_ok=True)
        script: str = self._build_script(diff)
        output.write_text(script, encoding="utf-8")
        self.logger.info("SQL diff script generado: %s", output)
        return output

    def _t(self, key: str, /, **params: object) -> str:
        """Texto ``comparar.<key>`` en el idioma de salida."""
        return self._tr.t(f"comparar.{key}", **params)

    def _localize_template(self, tpl: str) -> str:
        """La plantilla de dialecto en el idioma de salida si es un aviso ``--``; el SQL, tal cual."""
        key: str | None = self._COMMENT_TEMPLATE_KEYS.get(tpl)
        return f"-- {self._t(key)}" if key else tpl

    # ------------------------------------------------------------------
    # Construcción del script
    # ------------------------------------------------------------------

    def _build_script(self, diff: SchemaDiff) -> str:
        lines: list[str] = []
        lines.extend(self._render_header(diff))

        if not diff.has_differences:
            lines.append(f"-- {self._t('meta.no_differences')}")
            return "\n".join(lines) + "\n"

        removed: list[TableDiff] = [td for td in diff.table_diffs if td.status == "removed"]
        added: list[TableDiff] = [td for td in diff.table_diffs if td.status == "added"]
        modified: list[TableDiff] = [td for td in diff.table_diffs if td.status == "modified"]

        if self._source_inspector is not None:
            self._prefetch_source([td.table_name for td in diff.table_diffs if self._needs_source(td)])

        if removed:
            lines.extend(self._section(self._t("sql.section.dropped")))
            lines.extend(self._render_dropped_tables(removed, modified))

        if added:
            lines.extend(self._section(self._t("sql.section.added")))
            lines.extend(self._render_added_tables(added))

        if modified:
            lines.extend(self._section(self._t("sql.section.modified")))
            lines.extend(self._render_modified_tables(modified))

        if diff.view_diffs:
            lines.extend(self._section(self._t("sql.section.views")))
            lines.extend(self._render_view_diffs(diff.view_diffs))

        if diff.routine_diffs:
            lines.extend(self._section(self._t("sql.section.routines")))
            lines.extend(self._render_routine_diffs(diff.routine_diffs))

        lines_str: str = "\n".join(lines)
        return f"{lines_str}\n"

    # ------------------------------------------------------------------
    # Secciones principales
    # ------------------------------------------------------------------

    @property
    def _same_engine(self) -> bool:
        """Si el script se ejecuta en el mismo motor que el origen: sus expresiones y tipos valen tal cual."""
        return self._source_engine == self._dialect

    @classmethod
    def _needs_source(cls, td: TableDiff) -> bool:
        """Si para escribir los cambios de la tabla hay que leer algo de ella en el origen."""
        return td.status == "added" or any(
            c.attribute == "existence" and c.source_value in cls._EXISTS_VALUES for c in td.column_diffs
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
            if fk.status != "added" and fk.target_referred_table.lower() in names
        ]
        for table_name in dict.fromkeys(table for table, _ in fks):
            lines.append(f"-- {self._t('sql.fk_constraints_in', table=table_name)}")
            lines.extend(self._drop_fk_sql(table, fk) for table, fk in fks if table == table_name)
        if lines:
            lines.append("")
        tpl: str = self._DROP_TABLE.get(self._dialect, self._DROP_TABLE["generic"])
        for td in self._referencing_first(tables):
            lines.append(tpl.format(table=self._quote(td.table_name)))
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
                if fk.target_referred_table.lower() != td.table_name.lower()
            }
            ready = [td for td in pending if td.table_name.lower() not in referenced] or pending
            ordered.extend(ready)
            pending = [td for td in pending if td not in ready]
        return ordered

    def _drop_fk_sql(self, table: str, fk: ForeignKeyDiff) -> str:
        self._dropped_fks.add((table.lower(), fk.fk_name.lower()))
        return self._alter_table_sql(table, self._drop_fk_clause(fk.fk_name))

    def _render_added_tables(self, tables: list[TableDiff]) -> list[str]:
        """Genera SQL para tablas nuevas.

        Con ``source_inspector`` disponible emite ``CREATE TABLE`` completo
        (columnas, PK, FK inline, e índices secundarios post-tabla).
        Sin inspector emite un bloque de comentario ``-- ⚠`` con instrucciones
        y la causa del fallback para facilitar el diagnóstico.

        Con inspector, las tablas se crean después de las tablas nuevas a las que referencian sus FKs
        (:meth:`_order_by_foreign_keys`); las que forman un ciclo van al final con un aviso.
        """
        lines: list[str] = []
        if self._source_inspector is not None:
            tables, cyclic = self._order_by_foreign_keys(tables)
            if cyclic:
                lines.append(f"-- {self._t('sql.fk_cycle', tables=', '.join(cyclic))}")
        for td in tables:
            if self._source_inspector is not None:
                lines.extend(self._render_create_table_from_inspector(td.table_name))
            else:
                lines.extend(
                    self._render_added_table_placeholder(
                        td.table_name,
                        reason=self._t("sql.reason.no_inspector"),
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
                for fk in self._fetch_source_foreign_keys(td.table_name)
                if (ref := fk.get("referred_table"))
                and ref.lower() in by_lower
                and by_lower[ref.lower()] != td.table_name
                and self._same_source_schema(fk.get("referred_schema"))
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

    def _same_source_schema(self, referred_schema: str | None) -> bool:
        """Si una FK con ``referred_schema`` apunta al schema origen comparado (``None``: el mismo)."""
        if referred_schema is None:
            return True
        return self._source_schema is not None and referred_schema.lower() == self._source_schema.lower()

    def _render_modified_tables(self, tables: list[TableDiff]) -> list[str]:
        """Tablas modificadas en tres pasadas: quitar FKs, cambiar cada tabla y añadir FKs."""
        lines: list[str] = []
        for td in tables:
            drops = [
                self._drop_fk_sql(td.table_name, fk)
                for fk in td.fk_diffs
                if fk.status != "added" and (td.table_name.lower(), fk.fk_name.lower()) not in self._dropped_fks
            ]
            lines.extend(self._table_block(td, [("section.foreign_keys", drops)]))
        for td in tables:
            lines.extend(self._render_modified_table(td))
        for td in tables:
            adds = [
                line for fk in td.fk_diffs if fk.status != "removed" for line in self._add_fk_sql(td.table_name, fk)
            ]
            lines.extend(self._table_block(td, [("section.foreign_keys", adds)]))
        return lines

    def _table_block(self, td: TableDiff, sections: list[tuple[str, list[str]]]) -> list[str]:
        """``-- Tabla: x`` y sus apartados con contenido; nada si no hay ninguno."""
        lines: list[str] = []
        for key, content in sections:
            if content:
                lines += [f"-- {self._t(key)}:", *content]
        return [f"-- {self._t('sql.table', table=td.table_name)}", *lines, ""] if lines else []

    def _render_modified_table(self, td: TableDiff) -> list[str]:
        table = td.table_name
        kept_indexes = [i for i in td.index_diffs if i.status == "removed" or self._index_statement(i, table)]
        manual_indexes = [i for i in td.index_diffs if i not in kept_indexes]
        drop_indexes = [self._drop_index_sql(i, table) for i in kept_indexes if i.status != "added"]
        create_indexes = [f"{self._index_statement(i, table)};" for i in kept_indexes if i.status != "removed"]
        create_indexes += [line for i in manual_indexes for line in self._manual_index(i, table)]
        drop_checks, add_checks = self._render_constraint_diffs(td)
        return self._table_block(
            td,
            [
                ("section.indexes", drop_indexes),
                ("section.constraints", drop_checks),
                ("section.columns", self._render_column_diffs(td)),
                ("section.constraints", add_checks),
                ("section.indexes", create_indexes),
                ("section.comments", self._render_comment_diffs(td)),
            ],
        )

    # ------------------------------------------------------------------
    # Acceso al Inspector origen
    # ------------------------------------------------------------------

    def _source_meta(self) -> TableMetadata:
        """Lecturas del origen (``metadata.reflection``); requiere ``source_inspector``."""
        if self._source_tables is None:
            self._source_tables = TableMetadata(cast("Inspector", self._source_inspector), self._source_schema)
        return self._source_tables

    def _prefetch_source(self, names: list[str]) -> None:
        """Precarga lo que hay que leer del origen con una consulta por tipo (no una por tabla)."""
        if not names or self._source is None:
            return
        self._source.details = schema_details(
            self._source.inspector, self._source_schema, names, kinds=(Kind.COLUMNS, Kind.INDEXES, Kind.CHECKS)
        )
        try:
            self._source_tables = prefetch_table_metadata(
                cast("Inspector", self._source_inspector),
                self._source_schema,
                names,
                kinds=("columns", "pk", "fks", "indexes", "comments"),
            )
        except (OperationalError, DatabaseError, NotImplementedError) as exc:
            self.logger.warning("Inspector: no se pudo precargar el origen (se lee tabla a tabla): %s", exc)

    def _fetch_source_columns(self, table_name: str) -> list[ReflectedColumn]:
        """Obtiene la lista de columnas SA del esquema origen para *table_name*.

        Usa caché interna por nombre de tabla para evitar consultas repetidas
        al Inspector durante un mismo ``render()``.  Si el Inspector no está
        disponible o lanza una excepción, devuelve lista vacía y el llamador
        emite un placeholder ``-- ⚠``.
        """
        if self._source_inspector is None:
            return []
        if table_name not in self._col_cache:
            try:
                self._col_cache[table_name] = self._source_meta().get("columns", table_name)
            except (OperationalError, DatabaseError, NotImplementedError) as exc:
                error_msg = self._t("sql.reason.get_columns_failed", error=exc)
                self.logger.warning("Inspector: no se pudieron obtener columnas de '%s': %s", table_name, exc)
                self._col_cache[table_name] = []
                self._col_error_cache[table_name] = error_msg
        return self._col_cache[table_name]

    def _fetch_pk_columns(self, table_name: str) -> list[str]:
        """Devuelve los nombres de columnas PK de *table_name* desde el Inspector.

        Devuelve lista vacía si el Inspector no está disponible o falla.
        """
        if self._source_inspector is None:
            return []
        try:
            pk: ReflectedPrimaryKeyConstraint = self._source_meta().get("pk", table_name)
            return list(pk.get("constrained_columns", []))
        except OperationalError, DatabaseError, NotImplementedError:
            self.logger.warning(
                "Inspector: no se pudo obtener PK de '%s'.",
                table_name,
            )
            return []

    def _fetch_source_foreign_keys(self, table_name: str) -> list[ReflectedForeignKeyConstraint]:
        """Obtiene la lista de foreign keys SA del esquema origen para *table_name*.

        Usa caché interna ``_fk_cache`` para evitar consultas repetidas al Inspector
        durante un mismo ``render()``.  Devuelve lista vacía si el Inspector no está
        disponible o lanza excepción.
        """
        if self._source_inspector is None:
            return []
        if table_name not in self._fk_cache:
            try:
                self._fk_cache[table_name] = list(
                    self._source_meta().get("fks", table_name),
                )
            except OperationalError, DatabaseError, NotImplementedError:
                self.logger.warning(
                    "Inspector: no se pudieron obtener FKs de '%s'.",
                    table_name,
                )
                self._fk_cache[table_name] = []
        return self._fk_cache[table_name]

    def _fetch_source_indexes(self, table_name: str) -> list[ReflectedIndex]:
        """Obtiene la lista de índices SA del esquema origen para *table_name*.

        Usa caché interna ``_idx_cache``.  Devuelve lista vacía si el Inspector
        no está disponible, el dialecto no soporta índices, o falla.
        """
        if self._source_inspector is None:
            return []
        if table_name not in self._idx_cache:
            try:
                self._idx_cache[table_name] = list(
                    self._source_meta().get("indexes", table_name),
                )
            except OperationalError, DatabaseError, NotImplementedError:
                self.logger.warning(
                    "Inspector: no se pudieron obtener índices de '%s'.",
                    table_name,
                )
                self._idx_cache[table_name] = []
        return self._idx_cache[table_name]

    @staticmethod
    def _format_col_type(col: ReflectedColumn) -> str:
        """Devuelve la representación de cadena del tipo SQLAlchemy de *col*.

        Usa ``str(col["type"])`` que produce p.ej. ``"VARCHAR(100)"``,
        ``"INTEGER"``, ``"TEXT"``.  El resultado es **best-effort**: puede no
        ser 100 % portable entre dialectos distintos al motor origen; el
        operador debe revisar el script antes de ejecutarlo en producción.
        """
        return str(col.get("type", "TEXT"))

    def _source_definition(self, table: str, col: ReflectedColumn) -> tuple[ColumnDefinition, list[str]]:
        """Definición de una columna del origen para el motor destino, y los avisos de lo que no se traslada.

        En el mismo motor va completa. Entre motores distintos, el tipo es el de SQLAlchemy (hay que revisarlo) y una
        columna calculada queda como normal, con un aviso: su expresión es del otro motor.
        """
        source = cast("Side", self._source)
        meta = source.columns(table).get(col["name"].lower())
        names = [c["name"] for c in self._fetch_source_columns(table)]
        definition = column_definition(
            col,
            meta,
            source.engine,
            schema=source.own_schema,
            check=column_checks(source, table, names).get(col["name"].lower()),
        )
        if self._same_engine:
            return definition, []
        plain = replace(
            definition,
            type=_COLLATE.sub("", self._format_col_type(col)),
            generated=None,
            on_update=None,
            extra=None,
            check=None,
        )
        if definition.generated is None:
            return plain, []
        text = self._t("sql.generated_not_portable", table=table, column=col["name"], expression=definition.generated)
        return plain, _commented(text)

    def _get_col_type_for_modify(self, table: str, col: str) -> str:
        """Tipo en el origen de una columna cuyo tipo no cambia; ``<TIPO>`` si no se puede leer."""
        if self._source_inspector is not None:
            col_info = self._source_column(table, col)
            if col_info is not None:
                return self._format_col_type(col_info)
        return self._type_placeholder

    def _source_column(self, table: str, col: str) -> ReflectedColumn | None:
        return next((c for c in self._fetch_source_columns(table) if c["name"] == col), None)

    def _render_create_table_from_inspector(self, table_name: str) -> list[str]:
        """Genera un ``CREATE TABLE`` completo para *table_name* usando el Inspector.

        El DDL incluye:
        - Definiciones de columna (tipo, NOT NULL, DEFAULT).
        - Restricción PRIMARY KEY.
        - Restricciones FOREIGN KEY (con nombre de constraint si disponible).
        - ``CREATE INDEX`` / ``CREATE UNIQUE INDEX`` para índices secundarios
          (emitidos tras el cierre de paréntesis de la tabla).

        Si el Inspector no retorna columnas (error o tabla vacía), delega a
        ``_render_added_table_placeholder``.

        Nota: las FKs referencian tablas que deben existir en el momento de
        ejecución. ``_render_added_tables`` ordena las tablas nuevas por sus FKs;
        con un ciclo de FKs entre tablas nuevas emite un aviso ``-- ⚠``.
        """
        cols: list[ReflectedColumn] = self._fetch_source_columns(table_name)
        if not cols:
            reason = self._col_error_cache.get(table_name) or self._t("sql.reason.empty_columns")
            return self._render_added_table_placeholder(table_name, reason=reason)

        pk_cols: list[str] = self._fetch_pk_columns(table_name)
        fks: list[ReflectedForeignKeyConstraint] = self._fetch_source_foreign_keys(table_name)
        indexes: list[ReflectedIndex] = self._fetch_source_indexes(table_name)
        prefix: str = self._CREATE_TABLE_PREFIX.get(self._dialect, self._CREATE_TABLE_PREFIX["generic"])

        lines: list[str] = [f"{prefix.format(table=self._quote(table_name))} ("]
        warnings: list[str] = []
        col_defs: list[str] = []
        for col in cols:
            definition, notes = self._source_definition(table_name, col)
            col_defs.append(f"  {self._quote(col['name'])} {render_definition(definition, self._dialect)}")
            warnings.extend(notes)

        if pk_cols:
            quoted_pk_cols = ", ".join(self._quote(c) for c in pk_cols)
            col_defs.append(f"  PRIMARY KEY ({quoted_pk_cols})")

        fk_defs, fk_notes = self._build_fk_definitions(fks)
        check_defs, check_notes = self._build_check_definitions(table_name, [c["name"] for c in cols])
        lines.extend(self._build_column_definitions_lines(col_defs + fk_defs + check_defs))
        lines.append(");")
        lines.extend(self._build_secondary_indexes_lines(indexes, table_name, [c["name"] for c in cols]))
        lines.extend(self._new_table_comments(table_name, cols))

        return [*warnings, *fk_notes, *check_notes, *lines]

    def _build_check_definitions(self, table: str, columns: list[str]) -> tuple[list[str], list[str]]:
        """``CHECK`` de una tabla nueva: en el ``CREATE TABLE`` o, si son de otro motor, como aviso."""
        source = cast("Side", self._source)
        column_level = column_checks(source, table, columns)
        defs: list[str] = []
        notes: list[str] = []
        for check in source.checks(table):
            if check.name.lower() in column_level:
                continue  # va en la definición de la columna
            expression = unqualify(check.expression.strip(), source.own_schema)
            text = expression if expression.startswith("CHECK ") else f"CHECK ({expression})"
            if self._same_engine:
                defs.append(f"  {self._constraint_prefix(check.name)}{text}")
            else:
                notes += _commented(self._t("sql.check_not_portable", table=table, name=check.name, definition=text))
        return defs, notes

    def _new_table_comments(self, table: str, cols: list[ReflectedColumn]) -> list[str]:
        """Comentarios de una tabla nueva y de sus columnas (en MySQL/MariaDB, los de columna van en su definición)."""
        source = cast("Side", self._source)
        if source.details is None:
            return []
        comments: list[tuple[str | None, str]] = [(None, self._source_meta().get("comments", table))]
        if self._dialect not in MYSQL_ENGINES:
            comments += [(c["name"], str(c.get("comment") or "")) for c in cols]
        return [line for column, text in comments if text for line in self._comment_sql(table, column, text)]

    def _constraint_prefix(self, name: str | None) -> str:
        """``CONSTRAINT nombre `` o nada si no tiene nombre o lo puso el motor (se repetiría en el mismo schema)."""
        return f"CONSTRAINT {self._quote(name)} " if name and not _GENERATED_CONSTRAINT.match(name) else ""

    def _fk_actions(self, table: str, on_delete: str, on_update: str) -> tuple[str, list[str]]:
        """`` ON DELETE … ON UPDATE …`` que admite el motor, y un aviso con lo que no admite."""
        supported = {
            "sqlserver": ({"CASCADE", "SET NULL", "SET DEFAULT"}, {"CASCADE", "SET NULL", "SET DEFAULT"}),
            "oracle": ({"CASCADE", "SET NULL"}, set()),
        }.get(self._dialect)
        sql = ""
        notes: list[str] = []
        for position, (event, action) in enumerate((("DELETE", on_delete), ("UPDATE", on_update))):
            if not action or (supported and action == "RESTRICT"):
                continue  # sin acción, o RESTRICT donde es lo que hace NO ACTION
            if supported and action not in supported[position]:
                notes.append(f"-- {self._t('sql.fk_action_unsupported', table=table, action=f'ON {event} {action}')}")
            else:
                sql += f" ON {event} {action}"
        return sql, notes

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

            constrained_str = ", ".join(self._quote(c) for c in constrained)
            ref_cols_str = f" ({', '.join(self._quote(c) for c in ref_cols)})" if ref_cols else ""
            options = fk.get("options")
            options = options if isinstance(options, dict) else {}
            on_delete, on_update = (str(options.get(k) or "").upper() for k in ("ondelete", "onupdate"))
            actions, fk_notes = self._fk_actions(str(fk.get("name") or ref_table), on_delete, on_update)
            notes.extend(fk_notes)
            fk_defs.append(
                f"  {self._constraint_prefix(fk.get('name'))}FOREIGN KEY ({constrained_str}) "
                f"REFERENCES {self._quote(ref_table)}{ref_cols_str}{actions}"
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
        source = cast("Side", self._source)
        metas = source.indexes(table_name)
        lines: list[str] = []
        for idx in source.all_indexes(table_name, indexes):
            if not idx.get("name") or not idx.get("column_names"):
                continue
            info = index_info(
                idx,
                metas.get(str(idx["name"]).lower()),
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
            )
            statement = self._index_statement(diff, table_name)
            lines.extend([f"{statement};"] if statement else self._manual_index(diff, table_name))
        return lines

    def _render_added_table_placeholder(self, table_name: str, reason: str = "") -> list[str]:
        """Genera el bloque de comentario placeholder para una tabla añadida sin DDL.

        Args:
            table_name: Nombre de la tabla nueva.
            reason: Causa del fallback (p.ej. "source_inspector no proporcionado"
                o el mensaje de excepción de ``get_columns()``).  Si se proporciona
                se emite como línea ``-- Causa: …`` para facilitar el diagnóstico.
        """
        lines = [f"-- {self._t('sql.new_table', table=table_name)}"]
        if reason:
            lines.append(f"-- {self._t('sql.cause', reason=reason)}")
        lines += [
            f"-- {self._t('sql.no_column_definition')}",
            f"-- {self._t('sql.query_source_ddl')}",
            f"-- CREATE TABLE {table_name} (",
            f"--   {self._t('sql.placeholder.source_schema_columns')}",
            "-- );",
        ]
        return lines

    def _render_add_column_with_type(self, table: str, col_name: str, col_info: ReflectedColumn) -> list[str]:
        """Genera ``ALTER TABLE … ADD COLUMN`` con tipo y constraints reales.

        Emite un comentario ``-- ⚠`` de advertencia cuando la columna es
        ``NOT NULL`` sin ``DEFAULT``, ya que el statement fallará en una tabla
        que ya contenga filas.
        """
        nullable: bool = col_info.get("nullable", True)
        default: str | None = col_info.get("default")
        column, notes = self._source_definition(table, col_info)
        has_value: bool = (default is not None and str(default).strip().upper() not in ("", "NONE")) or bool(
            column.generated or column.identity
        )
        definition: str = render_definition(column, self._dialect)
        tpl: str = self._ADD_COLUMN.get(self._dialect, self._ADD_COLUMN["generic"])

        lines: list[str] = notes
        if not nullable and not has_value:
            lines.append(f"-- {self._t('sql.not_null_no_default', column=col_name)}")
        if self._dialect == "sqlite" and not nullable and not has_value:
            lines.append(f"-- {self._t('sql.sqlite_add_not_null')}")
        lines.append(tpl.format(table=self._quote(table), col=self._quote(col_name), definition=definition))
        return lines

    # ------------------------------------------------------------------
    # Diferencias de columna
    # ------------------------------------------------------------------

    def _render_column_diffs(self, td: TableDiff) -> list[str]:
        """Cambios de las columnas de una tabla.

        En MariaDB/MySQL y SQL Server los atributos de una columna se cambian juntos, porque su sentencia redefine la
        columna; en el resto, uno a uno.
        """
        lines: list[str] = []
        grouped: dict[str, list[ColumnDiff]] = {}
        together = self._dialect in MYSQL_ENGINES or self._dialect == "sqlserver"
        for cd in td.column_diffs:
            if not together or cd.attribute not in ("type", "nullable", "default", "generated", "on_update"):
                lines.extend(self._render_single_column_diff(td.table_name, cd))
            else:
                grouped.setdefault(cd.column_name, []).append(cd)
        if self._dialect in MYSQL_ENGINES:
            return lines + self._render_mysql_columns(td, grouped)
        for column, diffs in grouped.items():
            lines.extend(self._render_mssql_column(td, column, {d.attribute: d for d in diffs}))
        return lines

    def _target_definition(self, td: TableDiff, column: str) -> ColumnDefinition | None:
        """Definición de la columna en el destino, si el diff la trae."""
        return next((d for d in td.target_columns if d.column_name.lower() == column.lower()), None)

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
        if self._writes_expressions(td.table_name):
            for ck in td.constraint_diffs:
                if ck.column_name and ck.column_name.lower() not in gone_or_new:
                    changes.setdefault(ck.column_name, {})["check"] = ck.source_definition or None
        for column, change in changes.items():
            if change:
                lines.extend(self._mysql_modify(td, column, change))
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
        table_q, col_q = self._quote(td.table_name), self._quote(column)
        current = self._target_definition(td, column)
        if current is None:
            known = ColumnDefinition(column, self._get_col_type_for_modify(td.table_name, column))
            partial_sql = render_definition(replace(known, **change), self._dialect, explicit_null="nullable" in change)  # type: ignore[arg-type]
            if "comment" in change and not change["comment"]:
                partial_sql += " COMMENT ''"
            return [
                f"-- {self._t('sql.no_target_definition', table=td.table_name, column=column)}",
                *_commented(f"ALTER TABLE {table_q} MODIFY COLUMN {col_q} {partial_sql};"),
            ]
        new = render_definition(replace(current, **change), self._dialect, explicit_null=True)  # type: ignore[arg-type]
        return [f"-- {self._t('sql.column_change', column=column, attributes=', '.join(change))}",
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
            lines.extend(self._mssql_drop_default_sql(table, column))
        if redefine:
            lines.extend(self._mssql_alter_column(td, column, diffs, current))
        if touch_default and default is not None:
            df_name: str = self._quote(f"DF_{table}_{column}")
            lines.append(
                f"ALTER TABLE {self._quote(table)} ADD CONSTRAINT {df_name} DEFAULT {default} FOR {self._quote(column)};"
            )
        return lines

    def _mssql_alter_column(
        self, td: TableDiff, column: str, diffs: dict[str, ColumnDiff], current: ColumnDefinition | None
    ) -> list[str]:
        table = td.table_name
        known = (
            self._source_column(table, column) if current is None else None
        )  # lo que no cambia es igual en el origen
        change = ""
        if "type" in diffs:
            cd = diffs["type"]
            col_type = cd.source_value
            change = "  -- " + self._t("sql.type_change", column=column, old=repr(cd.target_value), new=repr(col_type))
        else:
            col_type = current.type if current else self._get_col_type_for_modify(table, column)
        nullable: bool | None = current.nullable if current else (known["nullable"] if known else None)
        if "nullable" in diffs:
            nullable = diffs["nullable"].source_value.upper() in ("YES", "TRUE", "1", "NULL")
        statement = f"ALTER TABLE {self._quote(table)} ALTER COLUMN {self._quote(column)} {col_type}"
        if nullable is None:
            return [
                f"-- {self._t('sql.mssql_alter_needs_null', table=table, column=column)}",
                *_commented(f"{statement};{change}"),
            ]
        lines: list[str] = []
        if col_type == self._type_placeholder:
            lines.append(
                f"-- {self._t('sql.mssql_alter_needs_type', placeholder=col_type, table=table, column=column)}"
            )
        return [*lines, f"{statement} {'NULL' if nullable else self._NOT_NULL};{change}"]

    # ── Columnas calculadas ──────────────────────────────────────────────────

    def _writes_expressions(self, table: str) -> bool:
        """Si una expresión del origen se puede escribir en el script: mismo motor y no solo distinta por la versión."""
        return self._same_engine and table not in self._review_tables

    def _can_change_generated(self, table: str, cd: ColumnDiff) -> bool:
        """Solo si es calculada en los dos lados y se guarda igual: en los demás casos se perderían datos."""
        return (
            self._writes_expressions(table)
            and bool(cd.source_value and cd.target_value)
            and cd.source_value.rpartition(" ")[2] == cd.target_value.rpartition(" ")[2]
        )

    def _manual_attribute(self, table: str, cd: ColumnDiff) -> list[str]:
        """Cambio que el script no hace: comentario con los dos valores."""
        text = self._t(
            "sql.attribute_change",
            attribute=cd.attribute,
            table=table,
            column=cd.column_name,
            old=repr(cd.target_value),
            new=repr(cd.source_value),
        )
        return [f"-- {text}"]

    def _render_generated_diff(self, table: str, cd: ColumnDiff) -> list[str]:
        """Cambio de la expresión de una columna calculada (MariaDB/MySQL la cambian con ``MODIFY COLUMN``)."""
        table_q, col_q = self._quote(table), self._quote(cd.column_name)
        expression, _, storage = cd.source_value.rpartition(" ")
        if self._dialect == "postgresql" and self._same_engine and not cd.source_value:
            return [f"ALTER TABLE {table_q} ALTER COLUMN {col_q} DROP EXPRESSION;"]  # conserva los valores
        if not self._can_change_generated(table, cd):
            return self._manual_attribute(table, cd)
        if self._dialect == "postgresql":
            return [
                f"-- {self._t('sql.pg_set_expression')}",
                f"ALTER TABLE {table_q} ALTER COLUMN {col_q} SET EXPRESSION AS {expression};",
            ]
        if self._dialect == "oracle":
            return [f"ALTER TABLE {table_q} MODIFY ({col_q} GENERATED ALWAYS AS {expression} VIRTUAL);"]
        if self._dialect == "sqlserver":  # no hay ALTER: se recrea, y falla sin cambiar nada si algo depende de ella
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

    def _render_single_column_diff(self, table: str, cd: ColumnDiff) -> list[str]:
        col: str = cd.column_name

        if cd.attribute == "existence":
            return self._render_existence_diff(table, col, cd)

        if cd.attribute == "type":
            clause: str = self._modify_col_type_clause(col, cd.source_value)
            change: str = self._t("sql.type_change", column=col, old=repr(cd.target_value), new=repr(cd.source_value))
            if clause.startswith("--"):
                return [f"{clause} — {table}, {change}"]
            return [f"ALTER TABLE {self._quote(table)} {clause};  -- {change}"]

        if cd.attribute == "nullable":
            return self._render_nullable_diff(table, col, cd)

        if cd.attribute == "default":
            return self._render_default_diff(table, col, cd)

        if cd.attribute == "generated":
            return self._render_generated_diff(table, cd)

        if cd.attribute == "primary_key":
            return [
                f"-- {self._t('sql.pk_changed', table=table, column=col, old=repr(cd.target_value), new=repr(cd.source_value))}",
                f"-- {self._t('sql.pk_manual')}",
            ]

        return self._manual_attribute(table, cd)

    def _render_existence_diff(self, table: str, col: str, cd: ColumnDiff) -> list[str]:
        """Genera SQL para cambios de existencia de columna (ADD/DROP).

        Normaliza semántica del comparador ("exists"/"missing") y valores
        legacy de fixtures ("present"/"absent") para robustez.
        """
        src_present: bool = cd.source_value in self._EXISTS_VALUES
        src_absent: bool = cd.source_value in self._ABSENT_VALUES

        if src_present:
            # Columna existe en source, falta en target → ADD
            if self._source_inspector is not None:
                cols: list[ReflectedColumn] = self._fetch_source_columns(table)
                col_info: ReflectedColumn | None = next((c for c in cols if c["name"] == col), None)
                if col_info is not None:
                    return self._render_add_column_with_type(table, col, col_info)
            return [
                f"-- {self._t('sql.add_column_no_type', column=col)}",
                f"ALTER TABLE {self._quote(table)} ADD COLUMN {self._quote(col)} "
                f"{self._t('sql.placeholder.source_type')};  -- {self._t('sql.review_type')}",
            ]
        if src_absent:
            # Columna existe en target, no en source → DROP (en SQL Server, su DEFAULT lo impide: se quita antes)
            drop_default = self._mssql_drop_default_sql(table, col) if self._dialect == "sqlserver" else []
            return [*drop_default, f"ALTER TABLE {self._quote(table)} DROP COLUMN {self._quote(col)};"]
        return [
            f"-- {self._t('sql.unexpected_existence', column=col, old=repr(cd.source_value), new=repr(cd.target_value))}"
        ]

    def _render_nullable_diff(self, table: str, col: str, cd: ColumnDiff) -> list[str]:
        """Cambio de nulabilidad en PostgreSQL, Oracle, SQLite y ``generic``.

        Oracle admite ``MODIFY (col [NOT] NULL)`` sin el tipo; se añade el del origen si se puede leer.
        """
        target_null: bool = cd.source_value.upper() in ("YES", "TRUE", "1", "NULL")
        null_kw: str = "NULL" if target_null else self._NOT_NULL
        table_q, col_q = self._quote(table), self._quote(col)

        if self._dialect == "oracle":
            col_type = self._type_placeholder if self._same_engine else self._get_col_type_for_modify(table, col)
            if col_type != self._type_placeholder:
                return [f"ALTER TABLE {table_q} MODIFY ({col_q} {col_type} {null_kw});"]
            return [f"ALTER TABLE {table_q} MODIFY ({col_q} {null_kw});"]

        if self._dialect == "sqlite":
            return [f"{self._sqlite_rebuild_note} — {table}.{col}: {null_kw}"]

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
        table_q, col_q = self._quote(table), self._quote(col)

        if self._dialect == "oracle":
            if is_drop:
                return [f"ALTER TABLE {table_q} MODIFY ({col_q} DEFAULT NULL);"]
            return [f"ALTER TABLE {table_q} MODIFY ({col_q} DEFAULT {src_default});"]

        if self._dialect == "sqlite":
            change: str = "DROP DEFAULT" if is_drop else f"DEFAULT {src_default}"
            return [f"{self._sqlite_rebuild_note} — {table}.{col}: {change}"]

        # Generic / PostgreSQL
        if is_drop:
            return [f"ALTER TABLE {table_q} ALTER COLUMN {col_q} DROP DEFAULT;"]
        return [f"ALTER TABLE {table_q} ALTER COLUMN {col_q} SET DEFAULT {src_default};"]

    # ------------------------------------------------------------------
    # Diferencias de índice
    # ------------------------------------------------------------------

    def _index_statement(self, idx: IndexDiff, table: str) -> str:
        """``CREATE INDEX`` del índice del origen; ``""`` si no se puede escribir entero para el motor destino (C-2)."""
        if idx.source_engine_specific:
            return idx.source_definition if self._writes_expressions(table) else ""
        if not idx.source_columns:
            return ""  # diff sin las expresiones (de una versión anterior): se crearía otro índice
        unique: Literal["UNIQUE ", ""] = "UNIQUE " if idx.source_unique else ""
        descending = {c.strip() for c in idx.source_descending.split(",")}
        cols = ", ".join(
            f"{self._quote(c.strip())}{' DESC' if c.strip() in descending else ''}"
            for c in idx.source_columns.split(",")
        )
        return f"CREATE {unique}INDEX {self._quote(idx.index_name)} ON {self._quote(table)} ({cols})"

    def _manual_index(self, idx: IndexDiff, table: str) -> list[str]:
        """Aviso para crear a mano un índice que el script no puede escribir; el del destino, si lo hay, no se toca."""
        definition = idx.source_definition or f"({idx.source_columns or self._t('sql.placeholder.columns')})"
        return [
            f"-- {self._t('sql.index_manual', index=idx.index_name, table=table)}",
            *_commented(f"{definition};"),
        ]

    # ------------------------------------------------------------------
    # Restricciones CHECK y clave primaria
    # ------------------------------------------------------------------

    def _render_constraint_diffs(self, td: TableDiff) -> tuple[list[str], list[str]]:
        """``(DROP, ADD)`` de los ``CHECK`` de tabla; el orden de la clave primaria se avisa en el segundo."""
        drops: list[str] = []
        adds: list[str] = []
        for ck in td.constraint_diffs:
            if ck.constraint_type == "PRIMARY KEY":
                adds.append(
                    f"-- {self._t('sql.pk_order', table=td.table_name, old=ck.target_definition, new=ck.source_definition)}"
                )
                adds.append(f"-- {self._t('sql.pk_manual')}")
                continue
            if ck.column_name and self._dialect == "mariadb" and self._writes_expressions(td.table_name):
                continue  # forma parte de la definición de la columna
            if self._dialect == "sqlite" or (ck.status != "removed" and not self._writes_expressions(td.table_name)):
                adds.extend(
                    _commented(
                        self._t(
                            "sql.check_not_portable",
                            table=td.table_name,
                            name=ck.constraint_name,
                            definition=ck.source_definition or f"DROP {ck.target_definition}",
                        )
                    )
                )
                continue
            if ck.status != "added":
                drops.append(self._alter_table_sql(td.table_name, self._drop_check_clause(ck)))
            if ck.status != "removed":
                prefix = self._constraint_prefix(ck.constraint_name)
                adds.append(f"ALTER TABLE {self._quote(td.table_name)} ADD {prefix}CHECK {ck.source_definition};")
        return drops, adds

    def _drop_check_clause(self, ck: ConstraintDiff) -> str:
        name = self._quote(ck.constraint_name)
        return f"DROP CHECK {name}" if self._dialect == "mysql" else f"DROP CONSTRAINT {name}"

    # ------------------------------------------------------------------
    # Diferencias de Foreign Key
    # ------------------------------------------------------------------

    def _add_fk_sql(self, table: str, fk: ForeignKeyDiff) -> list[str]:
        if self._dialect == "sqlite":
            return [f"{self._sqlite_rebuild_note} — {table}: ADD CONSTRAINT {fk.fk_name} FOREIGN KEY"]
        cols: str = (
            self._quote_columns(fk.source_columns) if fk.source_columns else self._t("sql.placeholder.source_columns")
        )
        ref_table: str = (
            self._quote(fk.source_referred_table)
            if fk.source_referred_table
            else self._t("sql.placeholder.referred_table")
        )
        ref_cols: str = self._quote_columns(fk.source_referred_columns)
        ref_part: str = f" ({ref_cols})" if ref_cols else ""
        actions, notes = self._fk_actions(table, fk.source_on_delete, fk.source_on_update)
        return [
            *notes,
            f"ALTER TABLE {self._quote(table)} ADD {self._constraint_prefix(fk.fk_name)}"
            f"FOREIGN KEY ({cols}) REFERENCES {ref_table}{ref_part}{actions};",
        ]

    # ------------------------------------------------------------------
    # Diferencias de comentario
    # ------------------------------------------------------------------

    def _render_comment_diffs(self, td: TableDiff) -> list[str]:
        """Comentarios de tabla y de columna que cambian.

        Los de columna de MariaDB/MySQL van en su ``MODIFY COLUMN``. Los de una columna que se elimina no se escriben.
        """
        dropped = {
            c.column_name.lower()
            for c in td.column_diffs
            if c.attribute == "existence" and c.source_value in self._ABSENT_VALUES
        }
        lines: list[str] = []
        for cd in td.comment_diffs:
            if cd.column_name is None or (self._dialect not in MYSQL_ENGINES and cd.column_name.lower() not in dropped):
                lines.extend(self._comment_sql(td.table_name, cd.column_name, cd.source_comment))
        return lines

    def _comment_sql(self, table: str, column: str | None, text: str) -> list[str]:
        """Sentencia que pone el comentario ``text`` a una tabla o columna.

        * ``generic/postgresql/oracle``: ``COMMENT ON TABLE/COLUMN … IS '…'``.
        * ``mariadb/mysql``: ``ALTER TABLE … COMMENT = '…'`` (solo tablas).
        * ``sqlserver`` y ``sqlite``: ``-- ⚠`` placeholder (no soportan ``COMMENT ON``).
        """
        comment: str = self._escape_sql_string(text, self._dialect)
        target: str = f"{table}.{column}" if column else table

        if self._dialect == "sqlite":
            return [f"-- {self._t('sql.sqlite_no_comment', target=target)}"]

        if self._dialect == "sqlserver":
            return [
                f"-- {self._t('sql.mssql_comment', target=target)}",
                f"-- {self._t('sql.new_comment', comment=repr(text))}",
            ]

        table_q = self._quote(table)
        if self._dialect in MYSQL_ENGINES:
            return [f"ALTER TABLE {table_q} COMMENT = '{comment}';"]

        # generic / postgresql / oracle → COMMENT ON
        if column is None:
            return [f"COMMENT ON TABLE {table_q} IS '{comment}';"]
        return [f"COMMENT ON COLUMN {table_q}.{self._quote(column)} IS '{comment}';"]

    @staticmethod
    def _escape_sql_string(value: str, dialect: str = "generic") -> str:
        """Escapa un string para embeberlo en SQL como literal entre comillas simples.

        Convención estándar ``'`` → ``''``. En MariaDB/MySQL la barra invertida también escapa (salvo con
        ``NO_BACKSLASH_ESCAPES``): sin duplicarla, un comentario del catálogo terminado en ``\\`` dejaría el literal
        abierto y el SQL siguiente quedaría dentro o, con un comentario manipulado, se ejecutaría como SQL propio.
        """
        if dialect in ("mariadb", "mysql"):
            value = value.replace("\\", "\\\\")
        return value.replace("'", "''")

    def _alter_table_sql(self, table: str, clause: str) -> str:
        """``ALTER TABLE <tabla> <cláusula>;``, o la cláusula sola si es un aviso ``-- ⚠``.

        Un comentario ``--`` dentro de ``ALTER TABLE … ;`` se come el ``;`` y la sentencia se uniría a la siguiente.
        """
        if clause.startswith("--"):
            return f"{clause} — {self._t('sql.on_table', table=table)}"
        return f"ALTER TABLE {self._quote(table)} {clause};"

    def _mssql_drop_default_sql(self, table: str, col: str) -> list[str]:
        """T-SQL que elimina el DEFAULT actual de ``table.col`` buscando su constraint en ``sys.default_constraints``.

        Cada bloque usa su propia variable ``@df_N`` para poder ir varios en el mismo lote. La sentencia se compone
        entera en la variable: ``EXEC(...)`` no admite llamadas a funciones (``QUOTENAME``) en su argumento.
        """
        self._mssql_default_seq += 1
        var: str = f"@df_{self._mssql_default_seq}"
        table_lit: str = self._escape_sql_string(self._quote(table))
        col_lit: str = self._escape_sql_string(col)
        return [
            f"DECLARE {var} nvarchar(max) = (SELECT N'ALTER TABLE {table_lit} DROP CONSTRAINT ' + QUOTENAME(dc.name) "
            f"FROM sys.default_constraints dc "
            f"WHERE dc.parent_object_id = OBJECT_ID(N'{table_lit}') "
            f"AND dc.parent_column_id = COLUMNPROPERTY(OBJECT_ID(N'{table_lit}'), N'{col_lit}', 'ColumnId'));",
            f"IF {var} IS NOT NULL EXEC({var});",
        ]

    def _quote(self, identifier: str) -> str:
        """Cita un identificador (tabla, columna, índice, constraint) dialect-aware.

        Usa ``IdentifierPreparer.quote()`` de SQLAlchemy: solo añade comillas cuando
        el identificador las necesita (palabra reservada, espacios, mayúsculas
        sensibles, etc.), dejando los nombres simples sin decorar.
        """
        return str(self._identifier_preparer.quote(identifier))

    def _quote_columns(self, joined: str) -> str:
        """Cita cada columna de una lista de nombres separados por comas.

        ``IndexDiff``/``ForeignKeyDiff`` almacenan sus columnas unidas con ``,`` (el
        comparador real no añade espacio, pero se admite por robustez); se citan
        individualmente y se reúnen con ``", "`` para el SQL generado.
        """
        if not joined:
            return joined
        return ", ".join(self._quote(col.strip()) for col in joined.split(","))

    # ------------------------------------------------------------------
    # Vistas
    # ------------------------------------------------------------------

    def _original(self, raw_ddl: str) -> str:
        """Definición del origen para el script: la original, sin ``DEFINER`` ni el nombre del schema origen (C-5)."""
        schema = self._source.own_schema if self._source else self._source_schema
        return DdlNormalizer.map_code(DdlNormalizer.strip_definer(raw_ddl), lambda code: unqualify(code, schema))

    def _build_view_create_sql(self, view_name: str, raw_ddl: str, or_replace: bool = False) -> str:
        """``CREATE [OR REPLACE] VIEW`` con el cuerpo original de la vista, sin punto y coma final.

        En el mismo motor, si el catálogo da la sentencia ``CREATE VIEW`` entera (SQL Server, SQLite), se usa tal cual;
        si no, se rehace la cabecera y se conserva la lista de columnas que tuviera.

        Args:
            view_name: Nombre de la vista (sin comillas).
            raw_ddl: DDL crudo procedente de ``ViewDiff.source_definition``.
            or_replace: Si ``True`` genera ``CREATE OR REPLACE VIEW``. SQL Server y SQLite no lo tienen: se elimina antes
                la vista.
        """
        original: str = self._original(raw_ddl).rstrip(";").rstrip()
        columns, body = DdlNormalizer.split_view(original)
        if self._same_engine and self._dialect in ("sqlserver", "sqlite") and body != original:
            return original
        header = (
            "CREATE OR REPLACE VIEW" if or_replace and self._dialect not in ("sqlserver", "sqlite") else "CREATE VIEW"
        )
        return f"{header} {self._quote(view_name)}{f' {columns}' if columns else ''} AS\n{body}"

    def _render_view_diffs(self, view_diffs: tuple[ViewDiff, ...]) -> list[str]:
        lines: list[str] = []
        for vd in view_diffs:
            lines.extend(self._render_single_view_diff(vd))
        return lines

    def _render_single_view_diff(self, vd: ViewDiff) -> list[str]:
        drop_tpl: str = self._DROP_VIEW.get(self._dialect, self._DROP_VIEW["generic"])

        if vd.status == "removed":
            return [drop_tpl.format(name=self._quote(vd.view_name)), ""]

        if vd.status == "added" and not vd.source_definition:
            return [
                f"-- {self._t('sql.new_view', view=vd.view_name)}",
                f"-- {self._t('sql.definition_unavailable')}",
                f"-- CREATE VIEW {vd.view_name} AS {self._t('sql.placeholder.source_definition')};",
                "",
            ]
        if not vd.source_definition:
            return [f"-- {self._t('sql.view_modified_no_definition', view=vd.view_name)}", ""]

        modified = vd.status == "modified"
        create = f"{self._build_view_create_sql(vd.view_name, vd.source_definition, or_replace=modified)};"
        drop = [drop_tpl.format(name=self._quote(vd.view_name))]
        if self._dialect == "sqlserver":  # CREATE VIEW tiene que ser la primera sentencia de su lote (C-7)
            return [*(drop if modified else []), "GO", create.removesuffix(";"), "GO", ""]
        return [*(drop if modified and self._dialect == "sqlite" else []), create, ""]

    # ------------------------------------------------------------------
    # Rutinas
    # ------------------------------------------------------------------

    def _render_routine_diffs(self, routine_diffs: tuple[RoutineDiff, ...]) -> list[str]:
        lines: list[str] = []
        for rd in routine_diffs:
            lines.extend(self._render_single_routine_diff(rd))
        return lines

    def _render_single_routine_diff(self, rd: RoutineDiff) -> list[str]:
        drop_tpl: str = self._localize_template(self._DROP_ROUTINE.get(self._dialect, self._DROP_ROUTINE["generic"]))
        rtype: Literal["PROCEDURE", "FUNCTION"] = rd.routine_type  # "PROCEDURE" | "FUNCTION"

        if rd.status == "removed":
            return [drop_tpl.format(rtype=rtype, name=self._quote_routine(rd.routine_name)), ""]

        if rd.status == "added" and not rd.source_definition:
            return [
                f"-- {self._t('sql.new_routine', routine=rd.routine_name, rtype=rtype)}",
                f"-- {self._t('sql.definition_unavailable')}",
                "",
            ]
        if not rd.source_definition:
            return [f"-- {self._t('sql.routine_modified_no_definition', routine=rd.routine_name)}", ""]

        # Dialectos sin CREATE OR REPLACE PROCEDURE (mariadb, mysql, sqlserver, generic)
        # requieren DROP previo para evitar error si la rutina ya existe en destino.
        lines: list[str] = []
        if rd.status == "modified" and self._dialect in ("mariadb", "mysql", "sqlserver", "generic"):
            lines.append(drop_tpl.format(rtype=rtype, name=self._quote_routine(rd.routine_name)))
        return [*lines, *self._routine_statement(self._original(rd.source_definition).rstrip(";").rstrip()), ""]

    def _routine_statement(self, definition: str) -> list[str]:
        """La rutina con el separador que necesita el cliente del motor: su cuerpo contiene ``;`` (C-14)."""
        if self._dialect in MYSQL_ENGINES:
            delimiter = next(d for d in ("$$", "//", "||", "@@@@") if d not in definition or d == "@@@@")
            return [f"DELIMITER {delimiter}", f"{definition}{delimiter}", "DELIMITER ;"]
        if self._dialect == "oracle":
            return [f"{definition};", "/"]
        if self._dialect == "sqlserver":
            return ["GO", definition, "GO"]
        return [f"{definition};"]

    def _quote_routine(self, name: str) -> str:
        """Nombre de rutina citado; en las sobrecargas de PostgreSQL (``f(integer)``), sin citar los argumentos."""
        base, paren, arguments = name.partition("(")
        return f"{self._quote(base)}{paren}{arguments}" if self._dialect == "postgresql" else self._quote(name)

    # ------------------------------------------------------------------
    # Helpers de dialecto
    # ------------------------------------------------------------------

    def _modify_col_type_clause(self, col: str, new_type: str) -> str:
        tpl: str = self._localize_template(self._MODIFY_COL_TYPE.get(self._dialect, self._MODIFY_COL_TYPE["generic"]))
        return f"{tpl.format(col=self._quote(col), type=new_type)}"

    def _drop_index_sql(self, idx: IndexDiff, table: str) -> str:
        name = idx.index_name
        # El índice de una restricción UNIQUE no se puede quitar con DROP INDEX
        generated = self._dialect in ("sqlserver", "oracle") and _GENERATED_CONSTRAINT.match(name)
        if (idx.target_constraint or generated) and self._dialect not in (*MYSQL_ENGINES, "sqlite"):
            return self._alter_table_sql(table, f"DROP CONSTRAINT {self._quote(name)}")
        tpl: str = self._DROP_INDEX.get(self._dialect, self._DROP_INDEX["generic"])
        return f"{tpl.format(name=self._quote(name), table=self._quote(table))}"

    def _drop_fk_clause(self, name: str) -> str:
        tpl: str = self._localize_template(self._DROP_FK.get(self._dialect, self._DROP_FK["generic"]))
        return f"{tpl.format(name=self._quote(name))}"

    # ------------------------------------------------------------------
    # Helpers de formato
    # ------------------------------------------------------------------

    def _render_header(self, diff: SchemaDiff) -> list[str]:
        sep: LiteralString = "-" * 70
        inspector_note = (
            self._t("sql.header.mode_with_inspector")
            if self._source_inspector is not None
            else self._t("sql.header.mode_without_inspector")
        )
        unread = not_compared_texts(diff, self._tr)
        return [
            f"-- {sep}",
            f"-- {self._t('sql.header.title')}",
            f"-- {self._t('sql.header.source', label=diff.source_label)}",
            f"-- {self._t('sql.header.target', label=diff.target_label)}",
            f"-- {self._t('sql.header.engine', dialect=self._dialect)}",
            f"-- {self._t('sql.header.mode', mode=inspector_note)}",
            f"-- {self._t('sql.header.note_1')}",
            f"-- {self._t('sql.header.note_2')}",
            f"-- {self._t('sql.header.note_3')}",
            f"-- {self._t('sql.header.note_4')}",
            *([f"-- {self._t('sql.header.not_compared')}"] if unread else []),
            *(f"--   · {text}" for text in unread),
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
