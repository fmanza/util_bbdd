"""Sintaxis de cada motor para el script de nivelación: plantillas, citado de nombres y cláusulas sueltas.

Separado de ``sql_reporter`` en 9.9.2 (división de ficheros grandes) sin cambios en el script generado.
"""

from __future__ import annotations

import re

from typing import TYPE_CHECKING, ClassVar

from sqlalchemy.dialects import mssql, mysql, oracle, postgresql, sqlite as sqlite_dialect
from sqlalchemy.engine.default import DefaultDialect

from util_bbdd._core.i18n import Translator
from util_bbdd.comparar._columns import is_unread
from util_bbdd.comparar._ddl import MYSQL_ENGINES

if TYPE_CHECKING:
    from sqlalchemy.sql.compiler import IdentifierPreparer

    from util_bbdd.comparar.models import (
        ConstraintDiff,
        IndexDiff,
        RoutineDiff,
    )

#: Nombres de restricción que pone el motor (Oracle, SQL Server): no se reutilizan en otro schema.
_GENERATED_CONSTRAINT: re.Pattern[str] = re.compile(
    r"^(?:SYS_C\d+|CONSTRAINT_\d+|(?:FK|CK|UQ)__.+__[0-9A-F]{8,16})$", re.IGNORECASE
)


#: Un nombre sin comillas
_WORD: re.Pattern[str] = re.compile(r"[\w$#]+")


def commented(sql: str) -> list[str]:
    """``sql`` como comentario, línea a línea: ninguna queda fuera del ``--``."""
    return [f"-- {line}" for line in sql.splitlines()]


def one_line(value: str) -> str:
    """``value`` sin saltos de línea: dentro de un ``--``, lo que siguiera a uno sería una sentencia (10.2.0, CMP-10)."""
    return " ".join(value.splitlines())


class SqlSyntax:
    """SQL suelto en el dialecto del destino y textos en el idioma de salida; no lee ningún esquema."""

    # ------------------------------------------------------------------
    # Sintaxis dialect-específica (ClassVars de estrategia)
    # ------------------------------------------------------------------

    #: Parámetros de :meth:`t` que pueden ocupar varias líneas.
    _MULTILINE_PARAMS: ClassVar[frozenset[str]] = frozenset({"definition", "expression"})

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
    DROP_TABLE: ClassVar[dict[str, str]] = {
        "generic": "DROP TABLE {table};",
        "mariadb": _DROP_TABLE_IF_EXISTS_TEMPLATE,
        "mysql": _DROP_TABLE_IF_EXISTS_TEMPLATE,
        "postgresql": _DROP_TABLE_IF_EXISTS_TEMPLATE,
        "sqlserver": _DROP_TABLE_IF_EXISTS_TEMPLATE,
        "oracle": "DROP TABLE {table};",
        "sqlite": _DROP_TABLE_IF_EXISTS_TEMPLATE,
    }

    #: DROP VIEW; algunos dialectos soportan IF EXISTS.
    DROP_VIEW: ClassVar[dict[str, str]] = {
        "generic": "DROP VIEW {name};",
        "mariadb": _DROP_VIEW_IF_EXISTS_TEMPLATE,
        "mysql": _DROP_VIEW_IF_EXISTS_TEMPLATE,
        "postgresql": _DROP_VIEW_IF_EXISTS_TEMPLATE,
        "sqlserver": _DROP_VIEW_IF_EXISTS_TEMPLATE,
        "oracle": "DROP VIEW {name};",
        "sqlite": _DROP_VIEW_IF_EXISTS_TEMPLATE,
    }

    #: DROP PROCEDURE; Oracle y SQL Server no distinguen PROCEDURE de FUNCTION en DROP.
    DROP_ROUTINE: ClassVar[dict[str, str]] = {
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
    CREATE_TABLE_PREFIX: ClassVar[dict[str, str]] = {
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
    ADD_COLUMN: ClassVar[dict[str, str]] = {
        "generic": _ADD_COLUMN_TEMPLATE,
        "mariadb": _ADD_COLUMN_TEMPLATE,
        "mysql": _ADD_COLUMN_TEMPLATE,
        "postgresql": _ADD_COLUMN_TEMPLATE,
        "sqlserver": "ALTER TABLE {table} ADD {col} {definition};",
        "oracle": "ALTER TABLE {table} ADD ({col} {definition});",
        "sqlite": _ADD_COLUMN_TEMPLATE,
    }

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

    def __init__(self, dialect: str, translator: Translator) -> None:
        self.tr: Translator = translator
        #: Aviso de SQLite y marcador de tipo en el idioma de salida (``_SQLITE_REBUILD_NOTE``/``_TYPE_PLACEHOLDER``
        #: conservan el español).
        self.sqlite_rebuild_note: str = f"-- {self.t('sql.sqlite_rebuild')}"
        self.type_placeholder: str = self.t("sql.placeholder.type")
        self.dialect: str = dialect
        self._identifier_preparer: IdentifierPreparer = self._DIALECT_FACTORY[dialect]().identifier_preparer
        #: Contador de variables T-SQL ``@df_N`` (una por DEFAULT a eliminar en SQL Server) dentro de un render.
        self._mssql_default_seq: int = 0
        #: Columnas de cada tabla que el script no crea o no cambia porque falta una definición; ``""``: la tabla entera.
        self._unread: dict[str, set[str]] = {}

    def start(self) -> None:
        """Empieza un script: la numeración de ``@df_N`` vuelve a cero y no hay nada sin leer."""
        self._mssql_default_seq = 0
        self._unread = {}

    def t(self, key: str, /, **params: object) -> str:
        """Texto ``comparar.<key>`` en el idioma de salida, para un comentario ``--``.

        Los nombres, valores y errores van en una línea. ``definition`` y ``expression`` conservan las suyas: quien las
        usa pasa el texto por :func:`commented`.
        """
        safe = {
            name: value if name in self._MULTILINE_PARAMS else one_line(str(value)) for name, value in params.items()
        }
        return self.tr.t(f"comparar.{key}", **safe)

    def comment_unread(self, table: str, lines: list[str]) -> list[str]:
        """``lines`` tal cual o, si alguna sentencia lleva la marca de lo que no se pudo leer, todas comentadas.

        Van juntas porque dependen unas de otras: en SQL Server se quita el ``DEFAULT`` antes de volver a crearlo.
        """
        if not any(is_unread(line) for line in lines if not line.startswith("--")):
            return lines
        return [f"-- {self.t('sql.unread_definition', table=table)}", *self._commented_lines(lines)]

    def comment_dependent(self, name: str, lines: list[str]) -> list[str]:
        """``lines`` comentadas: usan una tabla o una columna que el script no crea o no cambia."""
        return [f"-- {self.t('sql.unread_dependent', table=name)}", *self._commented_lines(lines)]

    @staticmethod
    def _commented_lines(lines: list[str]) -> list[str]:
        """Cada línea como comentario; una sentencia de varias puede empezar por un comentario propio."""
        texts = [text for line in lines for text in line.splitlines()]
        return [text if text.startswith("--") else f"-- {text}" for text in texts]

    def mark_unread(self, table: str, column: str = "") -> None:
        """El script no crea ``table`` o, con ``column``, no crea o no cambia esa columna."""
        self._unread.setdefault(table.lower(), set()).add(column.lower())

    def mentions_unread(self, table: str, text: str) -> bool:
        """Si ``text`` (columnas o expresión) nombra una columna de ``table`` cuyo cambio ha quedado comentado."""
        names = self._unread.get(table.lower(), set()) - {""}
        return bool(names) and self._mentions(text, names)

    def fk_uses_unread(self, table: str, columns: str, referred_table: str, referred_columns: str) -> bool:
        """Si una clave foránea usa una tabla o una columna que ha quedado comentada en cualquiera de sus dos lados."""
        return (
            "" in self._unread.get(referred_table.lower(), ())
            or self.mentions_unread(table, columns)
            or self.mentions_unread(referred_table, referred_columns)
        )

    def definition_uses_unread(self, definition: str) -> bool:
        """Si una vista o una rutina nombra una tabla que no se crea, o una tabla y una de sus columnas sin leer."""
        if not self._unread:
            return False
        words = set(_WORD.findall(definition.lower()))
        return any(
            self._mentions(definition, {table}, words) and ("" in columns or self._mentions(definition, columns, words))
            for table, columns in self._unread.items()
        )

    def _mentions(self, text: str, names: set[str], words: set[str] | None = None) -> bool:
        """Si ``text`` contiene alguno de los ``names`` (en minúsculas) como nombre completo."""
        lowered = text.lower()
        found = set(_WORD.findall(lowered)) if words is None else words
        return not names.isdisjoint(found) or any(
            name in lowered or self.quote(name).lower() in lowered for name in names if not _WORD.fullmatch(name)
        )

    def localize_template(self, tpl: str) -> str:
        """La plantilla de dialecto en el idioma de salida si es un aviso ``--``; el SQL, tal cual."""
        key: str | None = self._COMMENT_TEMPLATE_KEYS.get(tpl)
        return f"-- {self.t(key)}" if key else tpl

    def constraint_prefix(self, name: str | None) -> str:
        """``CONSTRAINT nombre `` o nada si no tiene nombre o lo puso el motor (se repetiría en el mismo schema)."""
        return f"CONSTRAINT {self.quote(name)} " if name and not _GENERATED_CONSTRAINT.match(name) else ""

    def fk_actions(self, table: str, on_delete: str, on_update: str) -> tuple[str, list[str]]:
        """`` ON DELETE … ON UPDATE …`` que admite el motor, y un aviso con lo que no admite."""
        supported = {
            "sqlserver": ({"CASCADE", "SET NULL", "SET DEFAULT"}, {"CASCADE", "SET NULL", "SET DEFAULT"}),
            "oracle": ({"CASCADE", "SET NULL"}, set()),
        }.get(self.dialect)
        sql = ""
        notes: list[str] = []
        for position, (event, action) in enumerate((("DELETE", on_delete), ("UPDATE", on_update))):
            if not action or (supported and action == "RESTRICT"):
                continue  # sin acción, o RESTRICT donde es lo que hace NO ACTION
            if supported and action not in supported[position]:
                notes.append(f"-- {self.t('sql.fk_action_unsupported', table=table, action=f'ON {event} {action}')}")
            else:
                sql += f" ON {event} {action}"
        return sql, notes

    def drop_check_clause(self, ck: ConstraintDiff) -> str:
        name = self.quote(ck.constraint_name)
        return f"DROP CHECK {name}" if self.dialect == "mysql" else f"DROP CONSTRAINT {name}"

    def comment_sql(self, table: str, column: str | None, text: str) -> list[str]:
        """Sentencia que pone el comentario ``text`` a una tabla o columna.

        * ``generic/postgresql/oracle``: ``COMMENT ON TABLE/COLUMN … IS '…'``.
        * ``mariadb/mysql``: ``ALTER TABLE … COMMENT = '…'`` (solo tablas).
        * ``sqlserver`` y ``sqlite``: ``-- ⚠`` placeholder (no soportan ``COMMENT ON``).
        """
        comment: str = self._escape_sql_string(text, self.dialect)
        target: str = f"{table}.{column}" if column else table

        if self.dialect == "sqlite":
            return [f"-- {self.t('sql.sqlite_no_comment', target=target)}"]

        if self.dialect == "sqlserver":
            return [
                f"-- {self.t('sql.mssql_comment', target=target)}",
                f"-- {self.t('sql.new_comment', comment=repr(text))}",
            ]

        table_q = self.quote(table)
        if self.dialect in MYSQL_ENGINES:
            return [f"ALTER TABLE {table_q} COMMENT = '{comment}';"]

        # generic / postgresql / oracle → COMMENT ON
        if column is None:
            return [f"COMMENT ON TABLE {table_q} IS '{comment}';"]
        return [f"COMMENT ON COLUMN {table_q}.{self.quote(column)} IS '{comment}';"]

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

    def alter_table_sql(self, table: str, clause: str) -> str:
        """``ALTER TABLE <tabla> <cláusula>;``, o la cláusula sola si es un aviso ``-- ⚠``.

        Un comentario ``--`` dentro de ``ALTER TABLE … ;`` se come el ``;`` y la sentencia se uniría a la siguiente.
        """
        if clause.startswith("--"):
            return f"{clause} — {self.t('sql.on_table', table=table)}"
        return f"ALTER TABLE {self.quote(table)} {clause};"

    def mssql_drop_default_sql(self, table: str, col: str) -> list[str]:
        """T-SQL que elimina el DEFAULT actual de ``table.col`` buscando su constraint en ``sys.default_constraints``.

        Cada bloque usa su propia variable ``@df_N`` para poder ir varios en el mismo lote. La sentencia se compone
        entera en la variable: ``EXEC(...)`` no admite llamadas a funciones (``QUOTENAME``) en su argumento.
        """
        self._mssql_default_seq += 1
        var: str = f"@df_{self._mssql_default_seq}"
        table_lit: str = self._escape_sql_string(self.quote(table))
        col_lit: str = self._escape_sql_string(col)
        return [
            f"DECLARE {var} nvarchar(max) = (SELECT N'ALTER TABLE {table_lit} DROP CONSTRAINT ' + QUOTENAME(dc.name) "
            f"FROM sys.default_constraints dc "
            f"WHERE dc.parent_object_id = OBJECT_ID(N'{table_lit}') "
            f"AND dc.parent_column_id = COLUMNPROPERTY(OBJECT_ID(N'{table_lit}'), N'{col_lit}', 'ColumnId'));",
            f"IF {var} IS NOT NULL EXEC({var});",
        ]

    def quote(self, identifier: str) -> str:
        """Cita un identificador (tabla, columna, índice, constraint) dialect-aware.

        Usa ``IdentifierPreparer.quote()`` de SQLAlchemy: solo añade comillas cuando
        el identificador las necesita (palabra reservada, espacios, mayúsculas
        sensibles, etc.), dejando los nombres simples sin decorar.
        """
        return str(self._identifier_preparer.quote(identifier))

    def quote_table(self, table: str, schema: str | None = "") -> str:
        """Tabla citada, con su schema si es otro."""
        return ".".join(self.quote(name) for name in (schema, table) if name)

    def quote_columns(self, joined: str) -> str:
        """Cita cada columna de una lista de nombres separados por comas.

        ``IndexDiff``/``ForeignKeyDiff`` almacenan sus columnas unidas con ``,`` (el
        comparador real no añade espacio, pero se admite por robustez); se citan
        individualmente y se reúnen con ``", "`` para el SQL generado.
        """
        if not joined:
            return joined
        return ", ".join(self.quote(col.strip()) for col in joined.split(","))

    def routine_statement(self, definition: str) -> list[str]:
        """La rutina con el separador que necesita el cliente del motor: su cuerpo contiene ``;`` (C-14)."""
        if self.dialect in MYSQL_ENGINES:
            delimiter = next(d for d in ("$$", "//", "||", "@@@@") if d not in definition or d == "@@@@")
            return [f"DELIMITER {delimiter}", f"{definition}{delimiter}", "DELIMITER ;"]
        if self.dialect == "oracle":
            return [f"{definition};", "/"]
        if self.dialect == "sqlserver":
            return ["GO", definition, "GO"]
        return [f"{definition};"]

    def quote_routine(self, routine: RoutineDiff) -> str:
        """Nombre de rutina citado; en las sobrecargas de PostgreSQL, seguido de sus argumentos sin citar.

        Los argumentos llegan aparte: el nombre es texto libre y puede contener paréntesis (11.0.2).
        """
        if self.dialect == "postgresql" and routine.overload_arguments is not None:
            return f"{self.quote(routine.base_name)}({routine.overload_arguments})"
        return self.quote(routine.routine_name)

    # ------------------------------------------------------------------
    # Helpers de dialecto
    # ------------------------------------------------------------------

    def modify_col_type_clause(self, col: str, new_type: str) -> str:
        tpl: str = self.localize_template(self._MODIFY_COL_TYPE.get(self.dialect, self._MODIFY_COL_TYPE["generic"]))
        return f"{tpl.format(col=self.quote(col), type=new_type)}"

    def drop_index_sql(self, idx: IndexDiff, table: str) -> str:
        name = idx.index_name
        # El índice de una restricción UNIQUE no se puede quitar con DROP INDEX
        generated = self.dialect in ("sqlserver", "oracle") and _GENERATED_CONSTRAINT.match(name)
        if (idx.target_constraint or generated) and self.dialect not in (*MYSQL_ENGINES, "sqlite"):
            return self.alter_table_sql(table, f"DROP CONSTRAINT {self.quote(name)}")
        tpl: str = self._DROP_INDEX.get(self.dialect, self._DROP_INDEX["generic"])
        return f"{tpl.format(name=self.quote(name), table=self.quote(table))}"

    def drop_fk_clause(self, name: str) -> str:
        tpl: str = self.localize_template(self._DROP_FK.get(self.dialect, self._DROP_FK["generic"]))
        return f"{tpl.format(name=self.quote(name))}"
