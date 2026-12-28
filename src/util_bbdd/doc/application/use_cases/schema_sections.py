"""Apartados del esquema que no son de una tabla: triggers, secuencias y «Qué no incluye este documento» (9.9.0).

Se preparan una vez, como filas neutras (:class:`SchemaSection`), y cada formato las pinta con su tabla. Lo que no se ha
podido leer se dice en el propio apartado: nunca se presenta como «no hay».
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any, ClassVar

from ...._core.exceptions import DatabaseException
from ...._core.i18n import Translator
from ...._core.sanitize import sanitize_error_message
from ....metadata.catalog_registry import get_catalog_dialect
from ....metadata.model import Kind
from ...domain.models import SchemaSection
from ..ports import SchemaSectionsBuilderPort, SchemaSectionsPort
from .catalog_rows import CatalogRows, Row

#: Motores que no tienen secuencias: no hay apartado que mostrar
_WITHOUT_SEQUENCES: frozenset[str] = frozenset({"mysql", "sqlite"})

#: Motores cuyo catálogo solo enseña los objetos sobre los que el usuario tiene permiso, sin decir que hay más
_HIDES_OBJECTS: frozenset[str] = frozenset({"mysql", "mariadb", "sqlserver", "oracle", "hsqldb"})
#: Motores en los que el recuento de triggers dice si se ven todos: con un número, sí
_COUNTS_ALL_TRIGGERS: frozenset[str] = frozenset({"mysql", "mariadb"})


@dataclass(slots=True, frozen=True)
class SchemaInventory:
    """Lo que hay en el esquema y lo que se documenta, para saber qué queda fuera.

    Attributes:
        tables: Tablas documentadas.
        views: Vistas documentadas.
        routines: Rutinas del esquema ``(nombre, tipo, comentario)``.
        filtered_tables: Tablas que quita el filtro.
        filtered_views: Vistas que quita el filtro.
        filtered: Hay un filtro activo.
    """

    tables: tuple[str, ...] = ()
    views: tuple[str, ...] = ()
    routines: tuple[Row, ...] = ()
    filtered_tables: int = 0
    filtered_views: int = 0
    filtered: bool = False


@dataclass(slots=True)
class SchemaSectionsBuilder:
    """Construye los apartados de una generación.

    Args:
        catalog: Filas neutras del catálogo.
        db_type: Motor.
        config: ``imprimir`` normalizado.
        inventory: Lo que se documenta y lo que no.
        unread: Lo que no se pudo leer durante la generación, ``{(tipo, objeto): motivo}``.
        translator: Idioma.
    """

    catalog: CatalogRows
    db_type: str
    config: dict[str, Any]
    inventory: SchemaInventory
    unread: dict[tuple[str, str], str]
    translator: Translator = field(default_factory=Translator)

    KEYS: ClassVar[tuple[str, ...]] = ("triggers", "sequences", "scope")

    def keys(self) -> tuple[str, ...]:
        """Apartados que se van a generar, sin consultar nada."""
        enabled = {
            "triggers": self._flag("triggers", "imprimir_triggers"),
            "sequences": self._flag("secuencias", "imprimir_secuencias") and self.db_type not in _WITHOUT_SEQUENCES,
            "scope": self._flag("alcance", "imprimir_alcance"),
        }
        return tuple(key for key in self.KEYS if enabled[key])

    def title(self, key: str) -> str:
        """Título de un apartado."""
        return self._t(f"{key}.title")

    def build(self, key: str) -> SchemaSection:
        """Un apartado de :meth:`keys`."""
        return {"triggers": self._triggers, "sequences": self._sequences, "scope": self._scope}[key]()

    def checks(self, tables: Iterable[str]) -> SchemaSection:
        """Restricciones ``CHECK`` de las tablas indicadas (con una sola, sin la columna de la tabla)."""
        names = list(tables)
        single = len(names) == 1
        headers = self._headers("name", "expression") if single else self._headers("table", "name", "expression")
        rows, notices = self._read(
            Kind.CHECKS, lambda: [(t, *row) for t in names for row in self.catalog.checks(t)], "checks.empty"
        )
        return SchemaSection(
            "checks", self.title("checks"), headers, tuple(r[1:] if single else r for r in rows), notices
        )

    def indexes(self, tables: Iterable[str], headers: list[str]) -> SchemaSection:
        """Índices de las tablas indicadas, con la tabla delante (hoja de Excel)."""
        rows, notices = self._read(
            Kind.INDEXES,
            lambda: [(t, *row) for t in tables for row in self.catalog.indices(t, self.translator)],
            "indexes.empty",
        )
        return SchemaSection(
            "indexes", self.title("indexes"), (*self._headers("table"), *headers), tuple(rows), notices
        )

    def note_unread(self, kind: str, name: str, error: BaseException) -> None:
        """Anota lo que un formato no pudo leer (``DDL``, ``COLUMNS``, ``PARAMETERS``) para «Qué no incluye…»."""
        self.unread.setdefault((kind, name), sanitize_error_message(error))

    # ── Interno ──────────────────────────────────────────────────────────────
    def _t(self, key: str, **params: Any) -> str:
        return self.translator.t(f"doc.schema.{key}", **params)

    def _headers(self, *keys: str) -> tuple[str, ...]:
        return tuple(self._t(f"col.{key}") for key in keys)

    def _flag(self, section: str, key: str) -> bool:
        return bool(dict(self.config.get(section) or {}).get(key, False))

    def _available(self, kind: Kind) -> bool:
        try:
            return get_catalog_dialect(self.db_type).query(kind) is not None
        except DatabaseException, ValueError, KeyError:  # motor sin dialecto registrado
            return False

    def _read(
        self, kind: Kind, load: Callable[[], list[Row]], empty: str
    ) -> tuple[list[tuple[str, ...]], tuple[str, ...]]:
        """Filas como texto y el aviso que explica que no haya ninguna."""
        if not self._available(kind):
            return [], (self._t("unavailable"),)
        try:
            rows = [tuple("" if value is None else str(value) for value in row) for row in load()]
        except DatabaseException as error:
            return [], (self._t("unread", error=sanitize_error_message(error)),)
        return rows, () if rows else (self._t(empty),)

    def _count_is_unknown(self, code: str) -> bool | None:
        """Si el catálogo dice que no puede contar los objetos ``code``; ``None`` si el recuento no se pudo leer."""
        if not self._available(Kind.OBJECT_COUNTS):
            return None
        try:
            counts = {item.code: item.count for item in self.catalog.object_counts()}
        except DatabaseException:
            return None
        return counts[code] is None if code in counts else None

    def _documented(self) -> set[str] | None:
        """Tablas y vistas documentadas si hay filtro (sus triggers); ``None`` = todas."""
        if not self.inventory.filtered:
            return None
        return {name.casefold() for name in (*self.inventory.tables, *self.inventory.views)}

    def _triggers(self) -> SchemaSection:
        yes, no = self.translator.t("doc.common.yes"), self.translator.t("doc.common.no")
        documented = self._documented()

        def load() -> list[Row]:
            return [
                (t.table, t.name, t.timing, ", ".join(t.events), yes if t.enabled else no)
                for t in self.catalog.triggers()
                if documented is None or t.table.casefold() in documented
            ]

        hidden = self._count_is_unknown("TRIGGERS")
        complete = self.db_type not in _HIDES_OBJECTS or (hidden is False and self.db_type in _COUNTS_ALL_TRIGGERS)
        rows, notices = self._read(Kind.TRIGGERS, load, "triggers.empty" if complete else "triggers.none_visible")
        not_all = (self._t("triggers.not_all_visible"),) if hidden else ()
        if not_all and notices == (self._t("triggers.none_visible"),):
            notices = ()  # lo dice mejor el otro aviso
        code: tuple[tuple[str, str], ...] = ()
        if rows and self._flag("triggers", "cuerpo"):
            code, notices = self._trigger_code(documented)
        elif rows:
            notices = (self._t("triggers.without_code"),)
        headers = self._headers("table", "trigger", "timing", "events", "enabled")
        return SchemaSection("triggers", self.title("triggers"), headers, tuple(rows), (*not_all, *notices), code)

    def _trigger_code(self, documented: set[str] | None) -> tuple[tuple[tuple[str, str], ...], tuple[str, ...]]:
        try:
            sources = [
                source
                for source in self.catalog.trigger_sources()
                if documented is None or source.table.casefold() in documented
            ]
        except DatabaseException as error:
            return (), (self._t("triggers.code_unread", error=sanitize_error_message(error)),)
        missing = self._t("triggers.code_hidden")
        return tuple((f"{s.table} · {s.name}", s.definition or f"-- {missing}") for s in sources), ()

    def _sequences(self) -> SchemaSection:
        unknown = self._t("unknown")

        def load() -> list[Row]:
            return [
                (
                    s.name,
                    unknown if s.start is None else s.start,
                    unknown if s.increment is None else s.increment,
                    s.data_type,
                    s.owned_by,
                )
                for s in self.catalog.sequences()
            ]

        empty = "sequences.none_visible" if self.db_type in _HIDES_OBJECTS else "sequences.empty"
        rows, notices = self._read(Kind.SEQUENCES, load, empty)
        headers = self._headers("sequence", "start", "increment", "type", "owned_by")
        return SchemaSection("sequences", self.title("sequences"), headers, tuple(rows), notices)

    def _scope(self) -> SchemaSection:
        """Qué existe y no se documenta: por la selección, por el filtro, porque no se detalla o porque no se leyó."""
        rows: list[tuple[str, str, str]] = [
            (self._t(f"object.{kind}", name=name), "1", self._t("unread", error=reason))
            for (kind, name), reason in self.unread.items()
        ]
        rows += self._scope_inventory()
        notices: list[str] = []
        if not self._available(Kind.OBJECT_COUNTS):
            notices.append(self._t("scope.not_counted"))
        else:
            try:
                rows += self._scope_counts()
            except DatabaseException as error:
                notices.append(self._t("scope.count_error", error=sanitize_error_message(error)))
        if not rows and not notices:
            notices.append(self._t("scope.nothing"))
        notices.append(self._t("scope.never"))
        headers = self._headers("object", "count", "reason")
        return SchemaSection("scope", self.title("scope"), headers, tuple(rows), tuple(notices))

    def _scope_inventory(self) -> list[tuple[str, str, str]]:
        """Tablas, vistas y rutinas que quedan fuera por el filtro o por no haberlas pedido."""
        by_type = {
            kind: sum(1 for r in self.inventory.routines if str(r[1]).upper() == kind)
            for kind in ("PROCEDURE", "FUNCTION")
        }
        left_out = (
            ("TABLES", self.inventory.filtered_tables, "filtered"),
            ("VIEWS", self.inventory.filtered_views, "filtered"),
            ("TABLES", self._unless("tablas", "imprimir_tablas", len(self.inventory.tables)), "not_requested"),
            ("VIEWS", self._unless("vistas", "imprimir_vistas", len(self.inventory.views)), "not_requested"),
            ("PROCEDURES", self._unless("rutinas", "imprimir_procedures", by_type["PROCEDURE"]), "not_requested"),
            ("FUNCTIONS", self._unless("rutinas", "imprimir_function", by_type["FUNCTION"]), "not_requested"),
        )
        return [
            (self._t(f"object.{code}"), str(count), self._t(f"reason.{reason}"))
            for code, count, reason in left_out
            if count
        ]

    def _unless(self, section: str, key: str, count: int) -> int:
        return 0 if self._flag(section, key) else count

    def _scope_counts(self) -> list[tuple[str, str, str]]:
        """Objetos que el catálogo cuenta: los que no se detallan y los apartados que no se han pedido."""
        shown = self.keys()
        rows: list[tuple[str, str, str]] = []
        for item in self.catalog.object_counts():
            label = self._t(f"object.{item.code}")
            if item.count is None:
                reason = "reason.not_readable" if item.code == "CHECKS" else "reason.not_visible"
                rows.append((label, self._t("unknown"), self._t(reason)))
            elif item.count and item.code in ("TRIGGERS", "SEQUENCES"):
                if item.code.lower() not in shown:
                    rows.append((label, str(item.count), self._t("reason.not_requested")))
            elif item.count:
                rows.append((label, str(item.count), self._t("reason.not_detailed")))
        return rows


def schema_sections_of(data_provider: object) -> SchemaSectionsBuilderPort | None:
    """Constructor de apartados de ``data_provider``; ``None`` si no los ofrece (dobles y proveedores propios)."""
    return data_provider.schema_sections() if isinstance(data_provider, SchemaSectionsPort) else None


__all__: list[str] = ["SchemaInventory", "SchemaSectionsBuilder", "schema_sections_of"]
