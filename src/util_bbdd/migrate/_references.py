"""Comprueba en el destino las tablas a las que apuntan las claves externas de un plan (9.11.0).

Una clave externa apunta a una tabla que el plan no crea: de otro schema del origen o fuera del filtro de tablas. El
script la escribe sin schema, así que el destino la busca donde se ejecuta. Aquí se comprueba, sin escribir nada, que
exista, que tenga las columnas y que la clave sea posible: en MariaDB y MySQL, mismo tipo e intercalación; en SQL
Server, misma intercalación. Los demás motores convierten el tipo o lo rechazan con un mensaje que ya lo explica.

Las reglas de tipos se midieron en MariaDB 11.4 y MySQL 8.4 (error 1005/150 y 3780). Lo que no se conoce no se señala:
decide el servidor al crear la clave.
"""

from __future__ import annotations

import re

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ..metadata.model import Kind, SchemaSnapshot
from ..metadata.name_resolution import (
    default_collation,
    other_visible_schemas,
    synonym_targets,
    table_names_case_sensitive,
)
from ._statements import emitted_name, external_foreign_keys
from .ir.results import MissingReference, ReferenceReason

if TYPE_CHECKING:
    from .ir.models import CanonicalFK, CanonicalTable, MigrationPlan

_MYSQL_FAMILY = frozenset({"mariadb", "mysql"})

_TYPE = re.compile(r"\s*([A-Za-z]+(?:\s+PRECISION)?)")
_TEXT_ATTRIBUTES = re.compile(r"CHARACTER SET\s+(\w+)|COLLATE\s+(\w+)", re.IGNORECASE)
_ALIASES = {"INTEGER": "INT", "BOOL": "TINYINT", "BOOLEAN": "TINYINT", "DEC": "DECIMAL", "NUMERIC": "DECIMAL",
            "FIXED": "DECIMAL", "DOUBLE PRECISION": "DOUBLE", "REAL": "DOUBLE"}  # fmt: skip
_INTEGERS = frozenset({"TINYINT", "SMALLINT", "MEDIUMINT", "INT", "BIGINT"})
_ALONE = frozenset({"DATE", "DOUBLE", "FLOAT", "YEAR"})
#: Se guardan como binario de longitud fija y InnoDB los admite entre sí.
_BINARY = frozenset({"DECIMAL", "VARBINARY", "DATETIME", "TIMESTAMP", "TIME", "BIT", "UUID"})
_TEXT = frozenset({"CHAR", "VARCHAR"})
_SQLSERVER_TEXT = frozenset({"CHAR", "VARCHAR", "NCHAR", "NVARCHAR"})


@dataclass(frozen=True, slots=True)
class _Column:
    """Columna referenciada: ``collation`` ya resuelta (``None`` si no se sabe o no es de texto)."""

    name: str
    type: str
    collation: str | None


def type_class(column_type: str) -> str | None:
    """Clase de un tipo de MariaDB/MySQL para una clave foránea: dos clases distintas no se pueden unir.

    ``None`` si no se ha medido (``ENUM``, ``BINARY``, espaciales…).

    Example:
        >>> type_class("int(11) unsigned"), type_class("INT"), type_class("varchar(20)"), type_class("ENUM('a')")
        ('INT UNSIGNED', 'INT', 'texto', None)
    """
    match = _TYPE.match(column_type)
    if match is None:
        return None
    base = " ".join(match.group(1).upper().split())
    base = _ALIASES.get(base, base)
    if base in _INTEGERS:
        return f"{base} UNSIGNED" if re.search(r"\b(UNSIGNED|ZEROFILL)\b", column_type, re.IGNORECASE) else base
    if base in _ALONE:
        return base
    if base in _BINARY:
        return "binario fijo"
    return "texto" if base in _TEXT else None


def same_collation(left: str, right: str) -> bool:
    """``True`` si son la misma: MariaDB da algunas con y sin el charset delante, y ``utf8`` es ``utf8mb3``.

    Example:
        >>> same_collation("uca1400_ai_ci", "utf8mb4_uca1400_ai_ci"), same_collation("utf8_bin", "utf8mb3_bin")
        (True, True)
    """
    a, b = (re.sub(r"^utf8_", "utf8mb3_", name.lower()) for name in (left, right))
    return (
        a == b
        or (a.startswith("uca1400_") and b.endswith(f"_{a}"))
        or (b.startswith("uca1400_") and a.endswith(f"_{b}"))
    )


class ReferenceChecker:
    """Claves externas de un plan que el destino no puede crear.

    Args:
        plan: Plan de migración.
        source: ``MetadataSource`` del destino.
        schema: Schema donde se ejecuta el plan, ya resuelto por ``source``.
        tables: Nombres de las tablas de ese schema.
    """

    def __init__(self, plan: MigrationPlan, source: Any, schema: str, tables: Iterable[str]) -> None:
        self._plan = plan
        self._source = source
        self._engine = plan.target_engine
        self._schema = schema
        self._tables = list(tables)
        self._planned = {emitted_name(table.name, self._engine): table for table in plan.tables}
        self._collations: dict[str, str | None] = {}
        self._database_collation: str | None = None
        self._database_read = False
        self._case_sensitive: bool | None = None
        self._case_read = False

    def missing(self) -> tuple[MissingReference, ...]:
        """Una entrada por clave externa que no se puede crear, en el orden del plan."""
        external = external_foreign_keys(self._plan)
        if not external:
            return ()
        names = {emitted_name(fk.ref_table, self._engine) for _, fk in external}
        located = self._locate(names - self._planned.keys())
        columns = self._read_columns(located)
        found = (self._check(table, fk, located, columns) for table, fk in external)
        return tuple(item for item in found if item is not None)

    # ── dónde está cada tabla ────────────────────────────────────────────────
    def _locate(self, names: set[str]) -> dict[str, tuple[str, str]]:
        """``{nombre escrito: (schema, tabla)}`` de los que resuelve el destino."""
        located = {name: (self._schema, real) for name in names if (real := self._match(name, self._tables))}
        for schema in other_visible_schemas(self._source, self._engine, self._schema) if names - located.keys() else ():
            others = [table.name for table in self._read(schema, Kind.TABLES).tables()]
            for name in names - located.keys():
                if real := self._match(name, others):
                    located[name] = (schema, real)
        if self._engine == "oracle":
            located |= synonym_targets(self._source, names - located.keys())
        return located

    def _match(self, name: str, tables: list[str]) -> str | None:
        if name in tables:
            return name
        folded = next((table for table in tables if table.casefold() == name.casefold()), None)
        return None if folded is None or self._names_are_case_sensitive() else folded

    def _names_are_case_sensitive(self) -> bool | None:
        if not self._case_read:
            collation = self._own_collation() if self._engine == "sqlserver" else None
            self._case_sensitive = table_names_case_sensitive(self._source, self._engine, collation)
            self._case_read = True
        return self._case_sensitive

    # ── lectura ──────────────────────────────────────────────────────────────
    def _read(self, schema: str, kind: Kind, tables: list[str] | None = None) -> SchemaSnapshot:
        if schema != self._schema:  # el schema del plan ya lo descartó quien llama
            self._source.invalidate(schema, kinds=(kind,))
        snapshot: SchemaSnapshot = self._source.snapshot(schema, kinds=(kind,), tables=tables)
        return snapshot

    def _own_collation(self) -> str | None:
        """Intercalación por defecto de la base (o schema) donde se ejecuta el plan."""
        if not self._database_read:
            database = self._read(self._schema, Kind.DATABASE).database()
            self._database_collation = None if database is None else database.collation
            self._database_read = True
        return self._database_collation

    def _read_columns(self, located: dict[str, tuple[str, str]]) -> dict[str, list[_Column]]:
        by_schema: dict[str, list[str]] = {}
        for schema, table in located.values():
            by_schema.setdefault(schema, []).append(table)
        snapshots = {schema: self._read(schema, Kind.COLUMNS, sorted(set(t))) for schema, t in by_schema.items()}
        return {
            name: [
                # el catálogo solo da la intercalación de la columna si no es la de la base
                _Column(column.name, column.data_type, column.collation or self._default_for(column.data_type))
                for column in snapshots[schema].columns(table)
            ]
            for name, (schema, table) in located.items()
        }

    def _default_for(self, column_type: str) -> str | None:
        return self._own_collation() if self._is_text(column_type) else None

    def _is_text(self, column_type: str) -> bool:
        if self._engine in _MYSQL_FAMILY:
            return type_class(column_type) == "texto"
        return self._engine == "sqlserver" and column_type.split("(")[0].strip().upper() in _SQLSERVER_TEXT

    # ── una clave ────────────────────────────────────────────────────────────
    def _check(
        self,
        table: CanonicalTable,
        fk: CanonicalFK,
        located: dict[str, tuple[str, str]],
        columns: dict[str, list[_Column]],
    ) -> MissingReference | None:
        def missing(reason: ReferenceReason, detail: str) -> MissingReference:
            return MissingReference(
                table.name,
                fk.name,
                tuple(fk.columns),
                fk.ref_schema,
                fk.ref_table,
                tuple(fk.ref_columns),
                reason,
                detail,
            )

        name = emitted_name(fk.ref_table, self._engine)
        planned = self._planned.get(name)
        if planned is not None:  # el plan crea una tabla con ese nombre: la clave apuntará a ella
            available = [_Column(c.name, c.target_type, self._planned_collation(c.target_type)) for c in planned.columns
                         if not c.omit]  # fmt: skip
        elif name in located:
            available = columns[name]
        else:
            similar = next((t for t in self._tables if t.casefold() == name.casefold()), None)
            hint = f"; hay una tabla '{similar}', pero el destino distingue mayúsculas" if similar else ""
            origin = f" (en el origen, del schema '{fk.ref_schema}')" if fk.ref_schema else ""
            return missing("table", f"La tabla '{name}'{origin} no existe en el destino o la conexión no la ve{hint}")
        if not available:  # sin permiso para leer sus columnas: decide el servidor
            return None
        key = self._column_key()
        by_name = {key(column.name): column for column in available}
        absent = [c for c in fk.ref_columns if key(emitted_name(c, self._engine)) not in by_name]
        if absent:
            return missing("column", f"La tabla '{name}' del destino no tiene la columna {', '.join(absent)}")
        own = {column.name.casefold(): column for column in table.columns}
        for column_name, ref_name in zip(fk.columns, fk.ref_columns, strict=False):
            column = own.get(column_name.casefold())
            if column is None:
                continue
            referenced = by_name[key(emitted_name(ref_name, self._engine))]
            problem = self._incompatible(column.name, column.target_type, referenced)
            if problem is not None:
                return missing(*problem)
        return None

    def _column_key(self) -> Callable[[str], str]:
        """MySQL, MariaDB y SQL Server no distinguen mayúsculas en las columnas (SQL Server, según la intercalación)."""
        exact = self._engine in ("postgresql", "oracle") or (
            self._engine == "sqlserver" and self._names_are_case_sensitive() is True
        )
        return str if exact else str.casefold

    def _incompatible(self, name: str, column_type: str, referenced: _Column) -> tuple[ReferenceReason, str] | None:
        if self._engine in _MYSQL_FAMILY:
            own_class, ref_class = type_class(column_type), type_class(referenced.type)
            if own_class is not None and ref_class is not None and own_class != ref_class:
                return "type", f"La columna {name} es {column_type} y {referenced.name} es {referenced.type}"
        if not self._is_text(column_type) or not self._is_text(referenced.type):
            return None
        own_collation = self._planned_collation(column_type)
        if own_collation is None or referenced.collation is None or same_collation(own_collation, referenced.collation):
            return None
        return (
            "collation",
            f"La columna {name} tendrá la intercalación {own_collation} y {referenced.name} tiene {referenced.collation}",
        )

    def _planned_collation(self, column_type: str) -> str | None:
        """Intercalación que tendrá en el destino una columna del plan; ``None`` si no es de texto o no se sabe."""
        if not self._is_text(column_type):
            return None
        emitter = self._plan.emitter
        collation: str | None = getattr(emitter, "_collation", None)
        if self._engine == "sqlserver":
            return collation or self._own_collation()
        charset: str | None = getattr(emitter, "_charset", None)
        for own_charset, own_collation in _TEXT_ATTRIBUTES.findall(column_type):
            charset, collation = own_charset or charset, own_collation or None
        if collation is not None:
            return collation
        if charset is None:
            return self._own_collation()
        if charset not in self._collations:
            self._collations[charset] = default_collation(self._source, charset)
        return self._collations[charset]


__all__: list[str] = ["ReferenceChecker", "same_collation", "type_class"]
