"""Lo que el script de nivelación lee del esquema origen: columnas, PK, FK, índices y definiciones.

Separado de ``sql_reporter`` en 9.9.2 (división de ficheros grandes) sin cambios en el script generado.
"""

from __future__ import annotations

import logging
import re

from dataclasses import replace
from typing import TYPE_CHECKING, cast

from sqlalchemy.exc import DatabaseError, OperationalError

from util_bbdd._core.names import named
from util_bbdd.comparar._columns import column_definition, unqualify
from util_bbdd.comparar._constraints import column_checks
from util_bbdd.comparar._sides import Side
from util_bbdd.comparar.models import ColumnDefinition
from util_bbdd.metadata.model import Kind
from util_bbdd.metadata.reflection import TableMetadata, prefetch_table_metadata, schema_details

from ._base import DdlNormalizer
from ._sql_names import TargetNames
from ._sql_syntax import SqlSyntax, commented

if TYPE_CHECKING:
    from sqlalchemy.engine import Inspector
    from sqlalchemy.engine.interfaces import (
        ReflectedColumn,
        ReflectedForeignKeyConstraint,
        ReflectedIndex,
        ReflectedPrimaryKeyConstraint,
    )

    from util_bbdd.comparar.models import SchemaDiff

_COLLATE: re.Pattern[str] = re.compile(r"\s+COLLATE\s+(?:\"[^\"]*\"|\S+)", re.IGNORECASE)


class SourceSchema:
    """Esquema origen de un script; sin ``inspector``, las lecturas devuelven listas vacías."""

    def __init__(self, sql: SqlSyntax, inspector: Inspector | None, schema: str | None) -> None:
        # Mismo logger que antes de separar este código de ``sql_reporter``: los registros no cambian de nombre.
        self.logger: logging.Logger = logging.getLogger("util_bbdd.comparar.reporters.sql_reporter")
        self._sql = sql
        self.source_inspector: Inspector | None = inspector
        self._source_schema: str | None = schema
        #: Caché de columnas SA por nombre de tabla.  Evita consultas repetidas
        #: al Inspector para la misma tabla en un mismo render.
        self._col_cache: dict[str, list[ReflectedColumn]] = {}
        #: Caché de foreign keys SA por nombre de tabla.
        self._fk_cache: dict[str, list[ReflectedForeignKeyConstraint]] = {}
        #: Caché de índices SA por nombre de tabla.
        self._idx_cache: dict[str, list[ReflectedIndex]] = {}
        #: Mensaje de error por tabla cuando get_columns() falla.  Permite
        #: incluir la causa exacta del fallback en el placeholder ``-- ⚠``.
        self.col_error_cache: dict[str, str] = {}
        #: Lecturas del origen vía ``metadata.reflection`` (ADR-003): precargadas por lotes para las tablas nuevas y,
        #: para el resto, tabla a tabla.
        self._source_tables: TableMetadata | None = None
        #: Origen con los detalles del catálogo (tipos nativos, CHECK, expresiones de índice) de las tablas que crear.
        self.source: Side | None = None
        #: Motor del origen; vacío si no se sabe.
        self.engine: str = ""
        #: SQL Server: schema del destino, que sustituye al del origen; vacío, el del origen se quita.
        self._write_as: str = ""
        #: Tablas cuyas expresiones pueden diferir solo por la versión del motor: sus cambios van comentados.
        self._review_tables: frozenset[str] = frozenset()
        #: Las tablas se piden con el nombre que tienen en el destino; aquí se cambia por el del origen (10.8.0).
        self.names = TargetNames((), "", sql.quote)

    def start(self, diff: SchemaDiff) -> None:
        """Empieza el script de ``diff``: vacía las cachés y fija el motor de origen."""
        self._col_cache = {}
        self._fk_cache = {}
        self._idx_cache = {}
        self.col_error_cache = {}
        self.source = Side(self.source_inspector, self._source_schema) if self.source_inspector else None
        self.engine = diff.source_engine or (self.source.engine if self.source else "")
        self.names = TargetNames(diff.target_names, self.engine, self._sql.quote)
        self._write_as = diff.target_schema if self.same_engine and self.engine == "sqlserver" else ""
        if self.source is not None:
            self.source.write_as = self._write_as
            self.source.also_own = diff.target_schema
        self._review_tables = frozenset(
            n.object_name for n in diff.not_compared if n.code == "EXPRESSIONS_OTHER_VERSION"
        )

    @property
    def same_engine(self) -> bool:
        """Si el script se ejecuta en el mismo motor que el origen: sus expresiones y tipos valen tal cual."""
        return self.engine == self._sql.dialect

    # ------------------------------------------------------------------
    # Acceso al Inspector origen
    # ------------------------------------------------------------------

    def source_meta(self) -> TableMetadata:
        """Lecturas del origen (``metadata.reflection``); requiere ``source_inspector``."""
        if self._source_tables is None:
            self._source_tables = TableMetadata(cast("Inspector", self.source_inspector), self._source_schema)
        return self._source_tables

    def prefetch_source(self, names: list[str]) -> None:
        """Precarga lo que hay que leer del origen con una consulta por tipo (no una por tabla)."""
        if not names or self.source is None:
            return
        kinds = self.source.detail_kinds((Kind.COLUMNS, Kind.INDEXES, Kind.CHECKS), foreign_keys=True)
        self.source.details = schema_details(self.source.inspector, self._source_schema, names, kinds=kinds)
        try:
            self._source_tables = prefetch_table_metadata(
                cast("Inspector", self.source_inspector),
                self._source_schema,
                names,
                kinds=("columns", "pk", "fks", "indexes", "comments"),
            )
        except (OperationalError, DatabaseError, NotImplementedError) as exc:
            self.logger.warning("Inspector: no se pudo precargar el origen (se lee tabla a tabla): %s", exc)

    def fetch_source_columns(self, table_name: str) -> list[ReflectedColumn]:
        """Obtiene la lista de columnas SA del esquema origen para *table_name*.

        Usa caché interna por nombre de tabla para evitar consultas repetidas
        al Inspector durante un mismo ``render()``.  Si el Inspector no está
        disponible o lanza una excepción, devuelve lista vacía y el llamador
        emite un placeholder ``-- ⚠``.
        """
        if self.source_inspector is None:
            return []
        table_name = self.names.source_table(table_name)
        if table_name not in self._col_cache:
            try:
                self._col_cache[table_name] = self.source_meta().get("columns", table_name)
            except (OperationalError, DatabaseError, NotImplementedError) as exc:
                error_msg = self._sql.t("sql.reason.get_columns_failed", error=exc)
                self.logger.warning("Inspector: no se pudieron obtener columnas de '%s': %s", table_name, exc)
                self._col_cache[table_name] = []
                self.col_error_cache[table_name] = error_msg
        return self._col_cache[table_name]

    def fetch_pk_columns(self, table_name: str) -> list[str]:
        """Devuelve los nombres de columnas PK de *table_name* desde el Inspector.

        Devuelve lista vacía si el Inspector no está disponible o falla.
        """
        if self.source_inspector is None:
            return []
        try:
            pk: ReflectedPrimaryKeyConstraint = self.source_meta().get("pk", table_name)
            return list(pk.get("constrained_columns", []))
        except OperationalError, DatabaseError, NotImplementedError:
            self.logger.warning(
                "Inspector: no se pudo obtener PK de '%s'.",
                table_name,
            )
            return []

    def fetch_source_foreign_keys(self, table_name: str) -> list[ReflectedForeignKeyConstraint]:
        """Obtiene la lista de foreign keys SA del esquema origen para *table_name*.

        ``referred_schema`` solo está si la tabla referenciada es de otro schema (:meth:`Side.with_schema`).

        Usa caché interna ``_fk_cache`` para evitar consultas repetidas al Inspector
        durante un mismo ``render()``.  Devuelve lista vacía si el Inspector no está
        disponible o lanza excepción.
        """
        if self.source_inspector is None:
            return []
        if table_name not in self._fk_cache:
            try:
                self._fk_cache[table_name] = [
                    self._as_in_target(fk)
                    for fk in cast("Side", self.source).with_schema(
                        table_name, self.source_meta().get("fks", table_name)
                    )
                ]
            except OperationalError, DatabaseError, NotImplementedError:
                self.logger.warning(
                    "Inspector: no se pudieron obtener FKs de '%s'.",
                    table_name,
                )
                self._fk_cache[table_name] = []
        return self._fk_cache[table_name]

    def _as_in_target(self, fk: ReflectedForeignKeyConstraint) -> ReflectedForeignKeyConstraint:
        """La FK de una tabla nueva, con los nombres que tienen en el destino la tabla y las columnas referenciadas."""
        referred = fk["referred_table"]
        if fk.get("referred_schema") or not referred:
            return fk
        columns = [self.names.columns(referred, c) for c in fk.get("referred_columns") or []]
        return {**fk, "referred_table": self.names.table(referred), "referred_columns": columns}

    def fetch_source_indexes(self, table_name: str) -> list[ReflectedIndex]:
        """Obtiene la lista de índices SA del esquema origen para *table_name*.

        Usa caché interna ``_idx_cache``.  Devuelve lista vacía si el Inspector
        no está disponible, el dialecto no soporta índices, o falla.
        """
        if self.source_inspector is None:
            return []
        if table_name not in self._idx_cache:
            try:
                self._idx_cache[table_name] = list(
                    self.source_meta().get("indexes", table_name),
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

    def source_definition(self, table: str, col: ReflectedColumn) -> tuple[ColumnDefinition, list[str]]:
        """Definición de una columna del origen para el motor destino, y los avisos de lo que no se traslada.

        En el mismo motor va completa. Entre motores distintos, el tipo es el de SQLAlchemy (hay que revisarlo) y una
        columna calculada queda como normal, con un aviso: su expresión es del otro motor.
        """
        source = cast("Side", self.source)
        table = self.names.source_table(table)
        meta = named(source.columns(table), col["name"])
        names = [c["name"] for c in self.fetch_source_columns(table)]
        definition = column_definition(
            col,
            meta,
            source.engine,
            schema=source.own_schema,
            check=column_checks(source, table, names).get(col["name"].lower()),
            to=source.write_as,
        )
        if self.same_engine:
            generated, check = (
                self.names.expression(table, text or "") for text in (definition.generated, definition.check)
            )
            return replace(definition, generated=generated or None, check=check or None), []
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
        text = self._sql.t(
            "sql.generated_not_portable", table=table, column=col["name"], expression=definition.generated
        )
        return plain, commented(text)

    def get_col_type_for_modify(self, table: str, col: str) -> str:
        """Tipo en el origen de una columna cuyo tipo no cambia; ``<TIPO>`` si no se puede leer."""
        if self.source_inspector is not None:
            col_info = self.source_column(table, col)
            if col_info is not None:
                return self._format_col_type(col_info)
        return self._sql.type_placeholder

    def source_column(self, table: str, col: str) -> ReflectedColumn | None:
        col = self.names.source_column(table, col)
        return next((c for c in self.fetch_source_columns(table) if c["name"] == col), None)

    # ── Columnas calculadas ──────────────────────────────────────────────────

    def writes_expressions(self, table: str) -> bool:
        """Si una expresión del origen se puede escribir en el script: mismo motor y no solo distinta por la versión."""
        return self.same_engine and self.names.source_table(table) not in self._review_tables

    def original(self, raw_ddl: str) -> str:
        """Definición del origen para el script: la original, sin ``DEFINER`` ni el nombre del schema origen (C-5).

        En SQL Server, el schema origen se cambia por el del destino.
        """
        schema = self.source.own_schema if self.source else self._source_schema
        return unqualify(DdlNormalizer.strip_definer(raw_ddl, self.engine), schema, self.engine, self._write_as)
