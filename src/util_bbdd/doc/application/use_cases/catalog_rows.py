"""Filas que muestra la documentación, iguales para todos los motores, desde el snapshot de ``metadata/`` (D1, ADR-003).

Antes cada renderer leía por posición las tuplas de ``get_columns``/``get_foreign_keys``/… del manager, con forma
distinta por motor (MySQL con ``Clave``/``Extra``, Oracle con ``DATA_LENGTH``, SQLite la suya…) y cabeceras por motor
que no siempre casaban con los datos. Ahora la documentación lee el schema por lotes (una consulta por tipo de objeto,
no por tabla) y presenta lo mismo en todos los motores. Formas (texto, ``""`` si no hay valor):

- tablas ``(nombre, comentario, collation)`` · vistas ``(nombre, comentario)`` · routines ``(nombre, tipo, comentario)``
  (una sobrecarga se nombra con su firma: ``f(a integer)``);
- columnas ``(campo, tipo declarado, nulo YES/NO, por defecto, generación, comentario)``; la generación es
  ``IDENTITY (ALWAYS|BY DEFAULT)`` (con ``START WITH … INCREMENT BY …`` si no son 1 y 1), ``CALCULADA: <expresión>`` o
  ``ON UPDATE <expresión>`` (9.9.0);
- PK ``(columna,)`` · FK ``(restricción, columna, tabla ref., columna ref., ON DELETE, ON UPDATE)`` por par de
  columnas · UNIQUE ``(restricción, columna)`` · CHECK ``(restricción, expresión)`` · índices ``(índice, columna o
  expresión, Sí/No, método y detalle)``: el detalle es ``DESC`` y el prefijo de esa columna, ``INCLUDE`` y ``WHERE``
  (9.9.0);
- parámetros ``(modo, nombre, tipo, por defecto, posición)``.

``CALCULADA`` y ``Sí``/``No`` salen en el idioma del ``Translator`` que se pase (español por defecto, 5.10.0).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from typing import Any

from ...._core.exceptions import DatabaseException
from ...._core.i18n import Translator
from ...._core.names import by_any_case, named
from ....metadata.ddl import quoted_name
from ....metadata.model import (
    UNKNOWN_EXPRESSION,
    ColumnMeta,
    IdentityMeta,
    IndexMeta,
    Kind,
    ObjectCountMeta,
    RoutineMeta,
    SchemaSnapshot,
    SequenceMeta,
    TableDdlMeta,
    TriggerMeta,
    TriggerSourceMeta,
    ViewMeta,
)

Row = tuple[Any, ...]


def _text(value: Any) -> str:
    return "" if value is None else str(value)


def _generation(column: ColumnMeta, identity: IdentityMeta | None, translator: Translator) -> str:
    if column.identity:
        text = f"IDENTITY ({column.identity.upper()})"
        if identity is None or identity.start is None or (identity.start, identity.increment) == (1, 1):
            return text
        return f"{text} START WITH {identity.start} INCREMENT BY {identity.increment}"
    if column.generated:
        return translator.t("doc.catalog.generated", expression=column.generated)
    return f"ON UPDATE {column.on_update}" if column.on_update else ""


def _index_detail(index: IndexMeta, position: int, translator: Translator) -> str:
    """Método del índice y lo que lo distingue de otro con las mismas columnas (9.9.0)."""
    parts = [_text(index.method)]
    if any(index.descending[position : position + 1]):
        parts.append("DESC")
    prefix = next(iter(index.prefix_lengths[position : position + 1]), None)
    if prefix:
        parts.append(translator.t("doc.catalog.index_prefix", length=prefix))
    if index.include:
        parts.append(f"INCLUDE ({', '.join(index.include)})")
    if index.predicate == UNKNOWN_EXPRESSION:  # SQLite solo dice que lo tiene
        parts.append(translator.t("doc.catalog.index_partial"))
    elif index.predicate:
        parts.append(f"WHERE {index.predicate}")
    return " · ".join(part for part in parts if part)


def routines_by_shown_name(routines: Iterable[RoutineMeta]) -> dict[tuple[str, str], list[RoutineMeta]]:
    """``{(nombre mostrado, tipo): [routine]}`` de funciones y procedures; las sobrecargas se nombran con su firma.

    Lo usan las páginas y ``catalog.json``: con el mismo nombre se refieren a la misma routine.
    """
    documented = [r for r in routines if r.routine_type in ("FUNCTION", "PROCEDURE")]
    overloads = Counter((r.name, r.routine_type) for r in documented)
    shown: dict[tuple[str, str], list[RoutineMeta]] = {}
    for r in documented:
        name = f"{r.name}({r.signature})" if overloads[(r.name, r.routine_type)] > 1 else r.name
        shown.setdefault((name, r.routine_type), []).append(r)
    return shown


class CatalogRows:
    """Filas neutras de la documentación sobre un lector de snapshots por tipo de objeto.

    Args:
        load: ``load(kinds) -> SchemaSnapshot`` (p. ej. ``manager.get_schema_metadata``); se llama una vez por tipo.
    """

    def __init__(self, load: Callable[[frozenset[Kind]], SchemaSnapshot]) -> None:
        self._load = load
        self._snapshots: dict[Kind, SchemaSnapshot] = {}
        self._routine_names: dict[tuple[str, str], list[RoutineMeta]] | None = None
        self._views_by_name: dict[str, ViewMeta] | None = None

    def _snapshot(self, kind: Kind) -> SchemaSnapshot:
        if kind not in self._snapshots:
            self._snapshots[kind] = self._load(frozenset({kind}))
        return self._snapshots[kind]

    # ── inventario ───────────────────────────────────────────────────────────
    def tables(self) -> list[Row]:
        return [(t.name, _text(t.comment), _text(t.collation)) for t in self._snapshot(Kind.TABLES).tables()]

    def views(self, translator: Translator | None = None) -> list[Row]:
        """Vistas; las materializadas (9.9.0) lo dicen delante del comentario."""
        mark = (translator or Translator()).t("doc.catalog.materialized")
        return [
            (v.name, f"{mark} {_text(v.comment)}".rstrip() if v.materialized else _text(v.comment))
            for v in self._snapshot(Kind.VIEWS).views()
        ]

    def routines(self) -> list[Row]:
        return [(name, kind, _text(r.comment)) for (name, kind), group in self._routines().items() for r in group[:1]]

    def foreign_key_edges(self) -> list[tuple[str, str]]:
        """``(tabla con la FK, tabla referenciada)`` de todas las FK del schema (una consulta, 5.5.0: frontera)."""
        snapshot = self._snapshot(Kind.FOREIGN_KEYS)
        return [(fk.table, snapshot.referred_table(fk)) for fk in snapshot.all_foreign_keys()]

    def _routines(self) -> dict[tuple[str, str], list[RoutineMeta]]:
        """:func:`routines_by_shown_name` del schema, una vez."""
        if self._routine_names is None:
            self._routine_names = routines_by_shown_name(self._snapshot(Kind.ROUTINES).routines())
        return self._routine_names

    def _routine(self, name: str, routine_type: str) -> RoutineMeta | None:
        found = self._routines().get((name, routine_type.upper()))
        return found[0] if found else None

    # ── tablas y vistas ──────────────────────────────────────────────────────
    def table_ddl(self, table: str) -> TableDdlMeta | None:
        """``CREATE TABLE`` leído con el schema entero; ``None`` si el motor no lo da por lotes (9.9.0)."""
        return self._snapshot(Kind.TABLE_DDL).table_ddl(table)

    def _identity(self, table: str, columns: Sequence[ColumnMeta]) -> dict[str, IdentityMeta]:
        """Inicio e incremento por columna; solo se consulta si la tabla tiene alguna identidad.

        Si esa lectura falla, la columna sale como hasta 9.8.0 (``IDENTITY (ALWAYS)``): el dato no se inventa.
        """
        if not any(column.identity for column in columns):
            return {}
        try:
            return {item.column: item for item in self._snapshot(Kind.IDENTITY).identity(table)}
        except DatabaseException:
            return {}

    def columns(self, table: str, translator: Translator | None = None) -> list[Row]:
        tr = translator or Translator()
        columns = self._snapshot(Kind.COLUMNS).columns(table)
        identity = self._identity(table, columns)
        return [
            (
                c.name,
                c.data_type,
                "YES" if c.nullable else "NO",
                "" if c.identity else _text(c.default),
                _generation(c, identity.get(c.name), tr),
                _text(c.comment),
            )  # fmt: skip
            for c in columns
        ]

    def primary_keys(self, table: str) -> list[Row]:
        pk = self._snapshot(Kind.PRIMARY_KEYS).primary_key(table)
        return [(column,) for column in pk.columns] if pk else []

    def foreign_keys(self, table: str) -> list[Row]:
        """La tabla referenciada lleva su schema si es otro (10.8.0)."""
        snapshot = self._snapshot(Kind.FOREIGN_KEYS)
        return [
            (fk.name, column, snapshot.referred_table(fk), ref_column, fk.on_delete, fk.on_update)
            for fk in snapshot.foreign_keys(table)
            for column, ref_column in zip(fk.columns, fk.ref_columns, strict=False)
        ]

    def unique_constraints(self, table: str) -> list[Row]:
        return [(u.name, column) for u in self._snapshot(Kind.UNIQUES).uniques(table) for column in u.columns]

    def indices(self, table: str, translator: Translator | None = None) -> list[Row]:
        tr = translator or Translator()
        yes, no = tr.t("doc.common.yes"), tr.t("doc.common.no")
        return [
            (index.name, column, yes if index.unique else no, _index_detail(index, position, tr))
            for index in self._snapshot(Kind.INDEXES).indexes(table)
            for position, column in enumerate(index.columns)
        ]

    def checks(self, table: str) -> list[Row]:
        """Restricciones ``CHECK`` ``(nombre, expresión)`` (9.9.0)."""
        return [(c.name, c.expression) for c in self._snapshot(Kind.CHECKS).checks(table)]

    # ── objetos del esquema (9.9.0) ──────────────────────────────────────────
    def triggers(self) -> tuple[TriggerMeta, ...]:
        return self._snapshot(Kind.TRIGGERS).triggers()

    def trigger_sources(self) -> tuple[TriggerSourceMeta, ...]:
        return self._snapshot(Kind.TRIGGER_SOURCES).trigger_sources()

    def sequences(self) -> tuple[SequenceMeta, ...]:
        return self._snapshot(Kind.SEQUENCES).sequences()

    def object_counts(self) -> tuple[ObjectCountMeta, ...]:
        return self._snapshot(Kind.OBJECT_COUNTS).object_counts()

    def view_ddl(self, view: str) -> str:
        if self._views_by_name is None:  # P-03: un índice en lugar de recorrer todas las vistas en cada vista
            self._views_by_name = by_any_case(self._snapshot(Kind.VIEWS).views(), lambda item: item.name)
        found = named(self._views_by_name, view)
        definition = _text(found.definition if found else None).strip()
        if not definition or definition[:6].upper() == "CREATE":
            return definition
        kind = "MATERIALIZED VIEW" if found and found.materialized else "VIEW"
        return f"CREATE {kind} {quoted_name(found.name if found else view, self._snapshot(Kind.VIEWS).engine)} AS\n{definition}"

    # ── routines ─────────────────────────────────────────────────────────────
    def routine_ddl(self, name: str, routine_type: str) -> str:
        routine = self._routine(name, routine_type)
        return _text(routine.definition if routine else None).strip()

    def routine_parameters(self, name: str, routine_type: str) -> list[Row]:
        routine = self._routine(name, routine_type)
        if routine is None:
            return []
        return [
            (p.mode, _text(p.name), p.data_type, _text(p.default), p.ordinal)
            for p in self._snapshot(Kind.ROUTINE_PARAMETERS).routine_parameters(routine.key)
        ]


__all__: list[str] = ["CatalogRows"]
