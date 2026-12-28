"""Modelo neutro de metadatos de un schema (ADR-003).

Tipos inmutables (``frozen``, ``slots``) e independientes del motor: los produce el ``CatalogDialect`` de cada motor
a partir de su catálogo y los consumen managers, ``doc``, ``analysis``, ``migrate``, ``dump``, ``bulk`` y ``comparar``.

Un :class:`SchemaSnapshot` contiene solo los tipos de objeto (:class:`Kind`) que se pidieron: pedir uno que no se cargó
es un error explícito (:class:`KindNotLoadedError`), nunca una lista vacía silenciosa. Los nombres se guardan tal como
los devuelve el motor; las búsquedas por tabla aceptan otra capitalización si no hay ambigüedad.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal

from .._core.exceptions import MetadataError


class Kind(StrEnum):
    """Tipo de objeto del catálogo que se lee con una consulta por schema."""

    TABLES = "tables"
    VIEWS = "views"
    COLUMNS = "columns"
    PRIMARY_KEYS = "primary_keys"
    UNIQUES = "uniques"
    CHECKS = "checks"
    FOREIGN_KEYS = "foreign_keys"
    INDEXES = "indexes"
    IDENTITY = "identity"
    ROUTINES = "routines"
    ROUTINE_PARAMETERS = "routine_parameters"
    DATABASE = "database"
    #: Solo si se piden (``EXTRA_KINDS``, 9.9.0)
    TABLE_DDL = "table_ddl"
    TRIGGERS = "triggers"
    TRIGGER_SOURCES = "trigger_sources"
    SEQUENCES = "sequences"
    OBJECT_COUNTS = "object_counts"


#: Tipos que hay que pedir expresamente: ``ALL_KINDS`` no los incluye, para que una lectura completa no haga más
#: consultas que antes (9.9.0).
EXTRA_KINDS: frozenset[Kind] = frozenset(
    {Kind.TABLE_DDL, Kind.TRIGGERS, Kind.TRIGGER_SOURCES, Kind.SEQUENCES, Kind.OBJECT_COUNTS}
)
ALL_KINDS: frozenset[Kind] = frozenset(Kind) - EXTRA_KINDS

#: Tipos de objeto que pertenecen a una tabla (o vista) y admiten filtrar la lectura por nombre de tabla.
TABLE_SCOPED_KINDS: frozenset[Kind] = frozenset(
    {
        Kind.TABLES,
        Kind.VIEWS,
        Kind.COLUMNS,
        Kind.PRIMARY_KEYS,
        Kind.UNIQUES,
        Kind.CHECKS,
        Kind.FOREIGN_KEYS,
        Kind.INDEXES,
        Kind.IDENTITY,
        Kind.TABLE_DDL,
        Kind.TRIGGERS,
        Kind.TRIGGER_SOURCES,
    }
)


class KindNotLoadedError(MetadataError):
    """Se pidió al snapshot un tipo de objeto que no se cargó (``snapshot(kinds=...)``)."""


#: Lo que devuelve un catálogo que sabe que hay una expresión pero no su texto. SQLite: índices parciales y calculadas.
#: SQL Server sin permiso ``VIEW DEFINITION``: DEFAULT, calculadas, CHECK e índices filtrados.
UNKNOWN_EXPRESSION: str = "<expresión>"


@dataclass(frozen=True, slots=True)
class TableMeta:
    """Tabla del schema; ``collation`` es la de la tabla donde el motor la tiene por tabla (MySQL/MariaDB)."""

    name: str
    comment: str | None = None
    collation: str | None = None


@dataclass(frozen=True, slots=True)
class ViewMeta:
    """Vista del schema con su definición tal como la guarda el motor.

    ``definition`` es el ``SELECT`` en PostgreSQL, Oracle y MySQL/MariaDB, y la sentencia ``CREATE VIEW`` completa en
    SQL Server y SQLite; ``None`` si el motor no la expone (permisos, vistas cifradas). En PostgreSQL,
    ``pg_get_viewdef`` omite el schema de las tablas que están en el ``search_path`` de la sesión: la misma vista puede
    leerse con o sin nombres calificados según la conexión.
    """

    name: str
    definition: str | None = None
    comment: str | None = None
    materialized: bool = False


@dataclass(frozen=True, slots=True)
class ColumnMeta:
    """Columna de una tabla o vista.

    Attributes:
        table: Tabla o vista a la que pertenece.
        data_type: Tipo completo como lo escribe el motor (``character varying(50)``, ``numeric(12,2)``).
        base_type: Tipo sin modificadores con el nombre de ``information_schema.columns.data_type`` donde el motor
            lo tiene (``character varying``, ``numeric``; en PostgreSQL ``ARRAY``/``USER-DEFINED`` y el tipo base de
            los dominios; en SQL Server el tipo de sistema de los tipos alias; en Oracle ``TIMESTAMP WITH TIME ZONE``).
        length: Longitud en caracteres de los tipos de texto con longitud declarada (en bits en ``bit(n)`` de
            PostgreSQL).
        precision: Precisión declarada de los tipos numéricos exactos.
        scale: Escala declarada de los tipos numéricos exactos.
        default: Expresión SQL por defecto tal como la devuelve el catálogo (en MySQL, los literales entre comillas
            como en el resto de motores).
        identity: ``"always"``/``"by default"`` en columnas identidad; ``None`` en el resto.
        generated: Expresión de las columnas calculadas; ``None`` en el resto.
        on_update: Expresión ``ON UPDATE`` de la columna (solo MySQL/MariaDB, p.ej. ``current_timestamp()``).
        extra: Atributos sin campo propio que hay que repetir al redefinir la columna: ``INVISIBLE`` en MariaDB, MySQL y
            Oracle (10.8.0), ``WITHOUT SYSTEM VERSIONING`` en MariaDB; ``None`` si no tiene (9.8.0).
    """

    table: str
    name: str
    ordinal: int
    data_type: str
    base_type: str
    nullable: bool
    length: int | None = None
    precision: int | None = None
    scale: int | None = None
    default: str | None = None
    comment: str | None = None
    collation: str | None = None
    identity: str | None = None
    generated: str | None = None
    on_update: str | None = None
    extra: str | None = None


@dataclass(frozen=True, slots=True)
class PrimaryKeyMeta:
    """Clave primaria de una tabla (columnas en orden de la clave)."""

    table: str
    name: str
    columns: tuple[str, ...]
    #: Desactivada o sin validar en el origen, como en :class:`CheckMeta`. Solo Oracle lo permite (11.2.0).
    disabled: bool = False
    validated: bool = True


@dataclass(frozen=True, slots=True)
class UniqueMeta:
    """Restricción ``UNIQUE`` (no incluye los índices únicos sin restricción: ver :class:`IndexMeta`)."""

    table: str
    name: str
    columns: tuple[str, ...]
    #: Como en :class:`PrimaryKeyMeta`: solo Oracle (11.2.0).
    disabled: bool = False
    validated: bool = True


@dataclass(frozen=True, slots=True)
class CheckMeta:
    """Restricción ``CHECK``."""

    table: str
    name: str
    expression: str
    #: Desactivada en el origen: el motor no la comprueba. SQL Server, Oracle y MySQL (``NOT ENFORCED``) (11.2.0).
    disabled: bool = False
    #: ``False``: el motor no ha comprobado las filas que ya había. PostgreSQL (``NOT VALID``), SQL Server
    #: (``WITH NOCHECK``) y Oracle (``NOVALIDATE``) (11.2.0).
    validated: bool = True


@dataclass(frozen=True, slots=True)
class ForeignKeyMeta:
    """Clave foránea; ``on_delete``/``on_update`` con el nombre SQL de la regla (``NO ACTION``, ``CASCADE``…)."""

    table: str
    name: str
    columns: tuple[str, ...]
    ref_schema: str
    ref_table: str
    ref_columns: tuple[str, ...]
    on_delete: str = "NO ACTION"
    on_update: str = "NO ACTION"
    #: Como en :class:`CheckMeta` (11.2.0).
    disabled: bool = False
    validated: bool = True


@dataclass(frozen=True, slots=True)
class IndexMeta:
    """Índice; ``columns`` contiene nombres de columna o expresiones (índices funcionales)."""

    table: str
    name: str
    columns: tuple[str, ...]
    unique: bool
    primary: bool = False
    method: str | None = None
    predicate: str | None = None
    #: Columnas ``INCLUDE`` (PostgreSQL 11+, SQL Server); no forman parte de la clave (9.7.0).
    include: tuple[str, ...] = ()
    #: Por columna de ``columns``, si va en orden descendente; vacío si ninguna (9.7.0).
    descending: tuple[bool, ...] = ()
    #: Por columna de ``columns``, caracteres indexados de un prefijo de MySQL/MariaDB (``c(10)`` → 10); vacío si
    #: ninguna lo tiene (9.7.0).
    prefix_lengths: tuple[int | None, ...] = ()
    #: Sentencia ``CREATE INDEX`` completa si el catálogo la da (PostgreSQL: ``pg_get_indexdef``, con clases de operador
    #: y opciones que no tienen campo propio; SQLite: la original) (9.8.0).
    definition: str | None = None


@dataclass(frozen=True, slots=True)
class IdentityMeta:
    """Generador de valores de una columna: identidad o secuencia asociada (``serial``)."""

    table: str
    column: str
    kind: str  # "identity" | "sequence"
    sequence: str | None = None
    sequence_schema: str | None = None
    #: Primer valor e incremento (PostgreSQL, SQL Server, Oracle); ``None`` si el catálogo no los da (9.7.0).
    start: int | None = None
    increment: int | None = None


@dataclass(frozen=True, slots=True)
class RoutineKey:
    """Identifica una routine aunque haya sobrecargas: nombre + firma de argumentos (vacía si el motor no tiene).

    ``routine_type`` vacío vale para cualquier tipo: solo lo rellenan los motores en los que una ``FUNCTION`` y una
    ``PROCEDURE`` pueden llamarse igual (MySQL/MariaDB). Para emparejar claves usa :meth:`matches`, no ``==``.
    """

    name: str
    signature: str = ""
    routine_type: str = ""

    def matches(self, other: RoutineKey) -> bool:
        """Misma routine: nombre y firma iguales y tipo igual si las dos claves lo tienen.

        Args:
            other: Clave con la que comparar.
        """
        return (
            self.name == other.name
            and self.signature == other.signature
            and (not self.routine_type or not other.routine_type or self.routine_type == other.routine_type)
        )


@dataclass(frozen=True, slots=True)
class RoutineMeta:
    """Función o procedure del schema con su definición completa (``CREATE …``) si el motor la expone."""

    name: str
    routine_type: str  # "FUNCTION" | "PROCEDURE" | "PACKAGE" (Oracle, sin definición)
    signature: str = ""
    return_type: str | None = None
    definition: str | None = None
    comment: str | None = None
    language: str | None = None

    @property
    def key(self) -> RoutineKey:
        """Clave de la routine para emparejarla con sus parámetros."""
        return RoutineKey(self.name, self.signature, self.routine_type)


@dataclass(frozen=True, slots=True)
class RoutineParameterMeta:
    """Parámetro de una routine (``mode``: ``IN``/``OUT``/``INOUT``/``VARIADIC``/``TABLE``)."""

    routine: RoutineKey
    ordinal: int
    name: str | None
    mode: str
    data_type: str
    default: str | None = None


@dataclass(frozen=True, slots=True)
class DatabaseMeta:
    """Información de la base de datos: versión del servidor, juego de caracteres y collation por defecto."""

    version: str
    charset: str | None = None
    collation: str | None = None


@dataclass(frozen=True, slots=True)
class TableDdlMeta:
    """``CREATE TABLE`` de una tabla y de dónde sale (9.9.0).

    Attributes:
        text: Sentencia; ``""`` si la tabla no existe.
        origin: ``"engine"``, el texto que da el motor; ``"rebuilt"``, reconstruido desde el catálogo con columnas,
            restricciones e índices; ``"partial"``, reconstruido solo con columnas y clave primaria.
    """

    table: str
    text: str
    origin: Literal["engine", "rebuilt", "partial"]


@dataclass(frozen=True, slots=True)
class TriggerMeta:
    """Trigger de una tabla o vista (``timing``: ``BEFORE``, ``AFTER``, ``INSTEAD OF`` o, en Oracle, ``COMPOUND``)."""

    table: str
    name: str
    timing: str
    events: tuple[str, ...]
    enabled: bool = True


@dataclass(frozen=True, slots=True)
class TriggerSourceMeta:
    """Código de un trigger: la sentencia completa o, en MySQL, MariaDB, Oracle y HSQLDB, su cuerpo."""

    table: str
    name: str
    definition: str | None = None


@dataclass(frozen=True, slots=True)
class SequenceMeta:
    """Secuencia, sin las internas de columnas identidad.

    ``start`` e ``increment`` son ``None`` si el catálogo no los da (MariaDB; el inicio, tampoco en Oracle).
    ``owned_by`` es ``tabla.columna`` en las ``serial`` de PostgreSQL.
    """

    name: str
    start: int | None = None
    increment: int | None = None
    data_type: str | None = None
    owned_by: str | None = None


@dataclass(frozen=True, slots=True)
class ObjectCountMeta:
    """Cuántos objetos hay de un tipo (``TRIGGERS``, ``ENUM_TYPES``…); ``count`` es ``None`` si no se puede saber."""

    code: str
    count: int | None


def _group(items: Iterable[Any], attr: str) -> dict[str, tuple[Any, ...]]:
    grouped: dict[str, list[Any]] = {}
    for item in items:
        grouped.setdefault(getattr(item, attr), []).append(item)
    return {key: tuple(values) for key, values in grouped.items()}


@dataclass(frozen=True)
class SchemaSnapshot:
    """Metadatos de un schema leídos con una consulta por tipo de objeto.

    Attributes:
        engine: ``db_type`` de la librería (``postgresql``, ``oracle``…).
        schema: Schema, owner o base de datos leído.
        loaded: Tipos de objeto cargados; los demás lanzan :class:`KindNotLoadedError`.
        tables_filter: Si la lectura se limitó a unas tablas, cuáles (``None`` = schema completo).

    Examples:
        >>> snapshot = source.snapshot("ventas", kinds={Kind.TABLES, Kind.COLUMNS})
        >>> [c.name for c in snapshot.columns("clientes")]
        ['id', 'nombre']
    """

    engine: str
    schema: str
    data: Mapping[Kind, tuple[Any, ...]]
    tables_filter: frozenset[str] | None = None
    _by_table: dict[Kind, dict[str, tuple[Any, ...]]] = field(default_factory=dict, init=False, repr=False)
    _folded: dict[Kind, dict[str, str]] = field(default_factory=dict, init=False, repr=False)
    # Nombres de tabla o vista que da cada tipo de objeto, tal como los guarda el catálogo
    _names: list[frozenset[str]] = field(default_factory=list, init=False, repr=False)
    # Parámetros por (nombre, firma) de la routine: antes se recorrían todos en cada routine (F7: 2000 routines, 0,9 s)
    _params_by_routine: dict[tuple[str, str], list[RoutineParameterMeta]] = field(
        default_factory=dict, init=False, repr=False
    )

    def __post_init__(self) -> None:
        for parameter in self.data.get(Kind.ROUTINE_PARAMETERS, ()):
            self._params_by_routine.setdefault((parameter.routine.name, parameter.routine.signature), []).append(
                parameter
            )
        for kind, items in self.data.items():
            if kind in (Kind.TABLES, Kind.VIEWS):
                self._names.append(frozenset(item.name for item in items))
            elif kind in TABLE_SCOPED_KINDS:
                grouped = _group(items, "table")
                self._names.append(frozenset(grouped))
                self._by_table[kind] = grouped
                folded: dict[str, str] = {}
                for name in grouped:
                    folded.setdefault(name.casefold(), name)
                    if folded[name.casefold()] != name:
                        folded[name.casefold()] = ""  # ambiguo: solo búsqueda exacta
                self._folded[kind] = folded

    @property
    def loaded(self) -> frozenset[Kind]:
        """Tipos de objeto cargados en el snapshot."""
        return frozenset(self.data)

    def _all(self, kind: Kind) -> tuple[Any, ...]:
        if kind not in self.data:
            raise KindNotLoadedError(
                f"El snapshot de '{self.schema}' no cargó '{kind.value}' (kinds={sorted(self.data)})"
            )
        return self.data[kind]

    def _for_table(self, kind: Kind, table: str) -> tuple[Any, ...]:
        self._all(kind)
        grouped = self._by_table[kind]
        if table in grouped:
            return grouped[table]
        exact = self._folded[kind].get(table.casefold())
        # Si las dos existen, los objetos de «exact» no son de «table» (10.8.0)
        if not exact or any(table in names and exact in names for names in self._names):
            return ()
        return grouped[exact]

    def referred_table(self, fk: ForeignKeyMeta) -> str:
        """Tabla a la que apunta ``fk``; con su schema (``archivo.clientes``) si no es el leído (10.8.0)."""
        if not fk.ref_schema or fk.ref_schema.casefold() == self.schema.casefold():
            return fk.ref_table
        return f"{fk.ref_schema}.{fk.ref_table}"

    # ── listados del schema ──────────────────────────────────────────────────
    # Todos lanzan KindNotLoadedError si su Kind no se cargó.
    def tables(self) -> tuple[TableMeta, ...]:
        """Tablas del schema (``Kind.TABLES``)."""
        return self._all(Kind.TABLES)

    def views(self) -> tuple[ViewMeta, ...]:
        """Vistas del schema (``Kind.VIEWS``)."""
        return self._all(Kind.VIEWS)

    def routines(self) -> tuple[RoutineMeta, ...]:
        """Funciones y procedures del schema (``Kind.ROUTINES``)."""
        return self._all(Kind.ROUTINES)

    def database(self) -> DatabaseMeta | None:
        """Versión, charset y collation de la base de datos (``Kind.DATABASE``); ``None`` si el motor no la da."""
        items = self._all(Kind.DATABASE)
        return items[0] if items else None

    def all_foreign_keys(self) -> tuple[ForeignKeyMeta, ...]:
        """Claves foráneas de todas las tablas del schema (``Kind.FOREIGN_KEYS``)."""
        return self._all(Kind.FOREIGN_KEYS)

    # ── por tabla ────────────────────────────────────────────────────────────
    # ``table`` admite otra capitalización si no es ambigua; una tabla sin objetos de ese tipo devuelve ``()``/``None``.
    def columns(self, table: str) -> tuple[ColumnMeta, ...]:
        """Columnas de ``table`` (``Kind.COLUMNS``; posición en ``ColumnMeta.ordinal``)."""
        return self._for_table(Kind.COLUMNS, table)

    def primary_key(self, table: str) -> PrimaryKeyMeta | None:
        """Clave primaria de ``table`` (``Kind.PRIMARY_KEYS``); ``None`` si no tiene."""
        items = self._for_table(Kind.PRIMARY_KEYS, table)
        return items[0] if items else None

    def uniques(self, table: str) -> tuple[UniqueMeta, ...]:
        """Restricciones ``UNIQUE`` de ``table`` (``Kind.UNIQUES``)."""
        return self._for_table(Kind.UNIQUES, table)

    def checks(self, table: str) -> tuple[CheckMeta, ...]:
        """Restricciones ``CHECK`` de ``table`` (``Kind.CHECKS``)."""
        return self._for_table(Kind.CHECKS, table)

    def foreign_keys(self, table: str) -> tuple[ForeignKeyMeta, ...]:
        """Claves foráneas definidas en ``table`` (``Kind.FOREIGN_KEYS``)."""
        return self._for_table(Kind.FOREIGN_KEYS, table)

    def indexes(self, table: str) -> tuple[IndexMeta, ...]:
        """Índices de ``table`` (``Kind.INDEXES``)."""
        return self._for_table(Kind.INDEXES, table)

    def identity(self, table: str) -> tuple[IdentityMeta, ...]:
        """Columnas identidad o con secuencia asociada de ``table`` (``Kind.IDENTITY``)."""
        return self._for_table(Kind.IDENTITY, table)

    def table_ddl(self, table: str) -> TableDdlMeta | None:
        """``CREATE TABLE`` de ``table`` (``Kind.TABLE_DDL``; solo PostgreSQL y SQL Server); ver ``metadata.ddl``."""
        items = self._for_table(Kind.TABLE_DDL, table)
        return items[0] if items else None

    def triggers(self, table: str | None = None) -> tuple[TriggerMeta, ...]:
        """Triggers de ``table`` o de todo el schema (``Kind.TRIGGERS``)."""
        return self._all(Kind.TRIGGERS) if table is None else self._for_table(Kind.TRIGGERS, table)

    def trigger_sources(self) -> tuple[TriggerSourceMeta, ...]:
        """Código de los triggers del schema (``Kind.TRIGGER_SOURCES``)."""
        return self._all(Kind.TRIGGER_SOURCES)

    def sequences(self) -> tuple[SequenceMeta, ...]:
        """Secuencias del schema (``Kind.SEQUENCES``)."""
        return self._all(Kind.SEQUENCES)

    def object_counts(self) -> tuple[ObjectCountMeta, ...]:
        """Recuento de los objetos sin modelo propio (``Kind.OBJECT_COUNTS``)."""
        return self._all(Kind.OBJECT_COUNTS)

    def routine_parameters(self, routine: RoutineKey) -> tuple[RoutineParameterMeta, ...]:
        """Parámetros de ``routine`` (``Kind.ROUTINE_PARAMETERS``), emparejados con :meth:`RoutineKey.matches`."""
        self._all(Kind.ROUTINE_PARAMETERS)
        candidates = self._params_by_routine.get((routine.name, routine.signature), [])
        return tuple(p for p in candidates if p.routine.matches(routine))


__all__: list[str] = [
    "ALL_KINDS",
    "EXTRA_KINDS",
    "TABLE_SCOPED_KINDS",
    "CheckMeta",
    "ColumnMeta",
    "DatabaseMeta",
    "ForeignKeyMeta",
    "IdentityMeta",
    "IndexMeta",
    "Kind",
    "KindNotLoadedError",
    "ObjectCountMeta",
    "PrimaryKeyMeta",
    "RoutineKey",
    "RoutineMeta",
    "RoutineParameterMeta",
    "SchemaSnapshot",
    "SequenceMeta",
    "TableDdlMeta",
    "TableMeta",
    "TriggerMeta",
    "TriggerSourceMeta",
    "UniqueMeta",
    "ViewMeta",
]
