"""Cambios de esquema respecto de una generación anterior (``imprimir["markdown"]["previous"]``, desde 5.3.0).

Compara el ``catalog.json`` de una generación anterior (ADR-006) con el de la actual, **sin conexión a la base de
datos**: ``SchemaComparator`` necesita dos ``Inspector`` vivos y el pasado ya no se puede consultar. El resultado es un
``SchemaDiff`` (formato público ``util_bbdd.schema_diff``, el que muestra el visor de util_bbdd_web) y una página
``changes.md`` con el escape y los enlaces del resto del sitio.

Mismas convenciones que ``SchemaComparator``: columnas casadas sin distinguir mayúsculas, ``existence`` con
``exists``/``missing``, ``nullable`` y ``primary_key`` como ``True``/``False``. Diferencias: se compara texto del mismo
motor (sin normalizar tipos ni defaults) y vistas y rutinas solo por el hash de su definición.
"""

from __future__ import annotations

import hashlib
import json

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, cast

from ....._core.exceptions import DocumentationConfigError
from ....._core.i18n import Translator
from ....._core.markdown import code_span
from .....comparar._columns import is_unread
from .....comparar._constraints import compare_primary_key_order
from .....comparar.models import (
    ColumnDiff,
    CommentDiff,
    ForeignKeyDiff,
    IndexDiff,
    NotCompared,
    RoutineDiff,
    SchemaDiff,
    TableDiff,
    ViewDiff,
)
from ....domain.table_filter import TableFilter
from ._catalog import CATALOG_FORMAT, CATALOG_FORMAT_VERSION, CatalogEntry
from ._front_matter import sha256_text
from ._slugs import sort_key
from ._text import admonition, md_link, md_table, md_text
from ._trace import error_reason

MAX_BYTES: int = 50_000_000
#: Las etiquetas de ``changes.json`` (``source_label``/``target_label``) se escriben siempre en español: son datos del
#: formato ``util_bbdd.schema_diff``, no dependen del idioma de la generación (5.10.0). ``changes.md`` usa el suyo.
_ES: Translator = Translator()
#: Estados y atributos que se muestran: claves ``doc_md.changes.status.*`` / ``doc_md.changes.attribute.*`` (5.10.0)
_STATUSES: frozenset[str] = frozenset({"added", "removed", "modified"})
#: Tipo de objeto del catálogo → clave de ``selection``
_SELECTION_KEY: dict[str, str] = {
    "table": "tables",
    "view": "views",
    "procedure": "procedures",
    "function": "functions",
}


@dataclass(frozen=True)
class PreviousCatalog:
    """Catálogo de la generación anterior y datos de su manifiesto (si estaba junto a él)."""

    catalog: dict[str, Any]
    catalog_sha256: str
    generated_at: str | None = None
    util_bbdd_version: str | None = None

    @property
    def label(self) -> str:
        return self.label_in(_ES)

    def label_in(self, tr: Translator) -> str:
        """Etiqueta de la generación anterior en el idioma de ``tr`` (5.10.0)."""
        return tr.t(
            "doc_md.changes.label.previous",
            database=self.catalog.get("database", ""),
            schema=self.catalog.get("schema", ""),
            when=self.generated_at or tr.t("doc_md.changes.unknown_date"),
        )

    def manifest_entry(self) -> dict[str, Any]:
        """Datos de la generación anterior para ``manifest.json`` (``previous``)."""
        return {
            "catalog_sha256": self.catalog_sha256,
            "generated_at": self.generated_at,
            "util_bbdd_version": self.util_bbdd_version,
        }


def load_previous(path: Path | str) -> PreviousCatalog:
    """Lee el ``catalog.json`` de una generación anterior: el fichero, o una carpeta ``MARKDOWN`` o ``docs``.

    Raises:
        DocumentationConfigError: No se encuentra, no se puede leer, es demasiado grande, o no es un catálogo de un
            formato y versión que esta librería sabe leer.
    """
    given = Path(path).expanduser()
    candidates = [given] if given.is_file() else [given / "docs" / "catalog.json", given / "catalog.json"]
    file = next((c for c in candidates if c.is_file()), None)
    # Los mensajes nombran la carpeta o el fichero, nunca la ruta completa (5.7.0, G49 de util_bbdd_web).
    if file is None:
        raise DocumentationConfigError(
            f"markdown.previous: no hay catalog.json en {given.name or given}",
            operation="DOCUMENTATION",
            code="DOC_PREVIOUS_NOT_FOUND",
            params={"folder": given.name or str(given)},
        )
    shown = f"{file.parent.name}/{file.name}"
    try:
        if file.stat().st_size > MAX_BYTES:
            raise DocumentationConfigError(
                f"markdown.previous: {shown} supera {MAX_BYTES} bytes",
                operation="DOCUMENTATION",
                code="DOC_PREVIOUS_TOO_LARGE",
                params={"file": shown, "max_bytes": MAX_BYTES},
            )
        raw = file.read_bytes()
        catalog: Any = json.loads(raw)
    except DocumentationConfigError:
        raise
    except (OSError, ValueError) as error:
        raise DocumentationConfigError(
            f"markdown.previous: no se puede leer {shown}: {error_reason(error)}",
            operation="DOCUMENTATION",
            code="DOC_PREVIOUS_UNREADABLE",
            params={"file": shown, "error": error_reason(error)},
        ) from error
    if not isinstance(catalog, dict) or catalog.get("format") != CATALOG_FORMAT:
        raise DocumentationConfigError(
            f"markdown.previous: {shown} no es un catálogo de util_bbdd ({CATALOG_FORMAT})",
            operation="DOCUMENTATION",
            code="DOC_PREVIOUS_NOT_A_CATALOG",
            params={"file": shown, "format": CATALOG_FORMAT},
        )
    if catalog.get("format_version") != CATALOG_FORMAT_VERSION or not isinstance(catalog.get("objects"), list):
        raise DocumentationConfigError(
            f"markdown.previous: versión {catalog.get('format_version')!r} del catálogo no soportada "
            f"(esta versión de util_bbdd lee la {CATALOG_FORMAT_VERSION})",
            operation="DOCUMENTATION",
            code="DOC_PREVIOUS_VERSION_UNSUPPORTED",
            params={"file": shown, "found": repr(catalog.get("format_version")), "supported": CATALOG_FORMAT_VERSION},
        )
    manifest = _neighbour_manifest(file)
    return PreviousCatalog(
        catalog=catalog,
        catalog_sha256=f"sha256:{hashlib.sha256(raw).hexdigest()}",
        generated_at=_str_or_none(manifest.get("generated_at")),
        util_bbdd_version=_str_or_none(manifest.get("util_bbdd_version")),
    )


def _neighbour_manifest(catalog_file: Path) -> dict[str, Any]:
    for candidate in (catalog_file.parent.parent / "manifest.json", catalog_file.parent / "manifest.json"):
        try:
            data = json.loads(candidate.read_text(encoding="utf-8"))
        except OSError, ValueError:
            continue
        if isinstance(data, dict) and data.get("format") == "util_bbdd.doc.markdown":
            return data
    return {}


def _str_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) else None


# --- Comparación ---


@dataclass
class Changes:
    """Resultado de la comparación: el ``SchemaDiff``, avisos y rutinas de otros tipos (fuera del modelo).

    ``labels`` son las etiquetas ``(anterior, actual)`` de ``changes.md`` en el idioma de la generación (5.10.0); las
    del ``SchemaDiff`` (``changes.json``) van siempre en español.
    """

    diff: SchemaDiff
    notices: list[str] = field(default_factory=list)
    other_routines: list[tuple[str, str, str]] = field(default_factory=list)  # (nombre, tipo, estado)
    labels: tuple[str, str] | None = None


def build_changes(
    previous: PreviousCatalog,
    current: list[CatalogEntry],
    *,
    engine: str,
    schema: str,
    database: str,
    selection: dict[str, bool],
    table_filter: TableFilter | None = None,
    translator: Translator | None = None,
) -> Changes:
    """Compara el catálogo anterior con los objetos de la generación actual.

    Con un filtro de tablas (5.5.0) en alguna de las dos generaciones, las tablas y vistas se comparan solo si las
    documentan los filtros de ambas: lo que una dejó fuera no cuenta como añadido ni como eliminado. Los avisos y las
    etiquetas de ``changes.md`` salen en el idioma de ``translator`` (5.10.0; por defecto, español).

    Raises:
        DocumentationConfigError: El motor de la generación anterior es otro (los tipos no son comparables).
    """
    tr = translator or Translator()
    old = previous.catalog
    if old.get("engine") != engine:
        raise DocumentationConfigError(
            f"markdown.previous: la generación anterior es de otro motor ({old.get('engine')!r}, ahora {engine!r})",
            operation="DOCUMENTATION",
            code="DOC_PREVIOUS_ENGINE_MISMATCH",
            params={"previous": str(old.get("engine")), "current": engine},
        )
    notices: list[str] = []
    if old.get("schema") != schema:
        notices.append(tr.t("doc_md.changes.notice.schemas", old=old.get("schema"), new=schema))
    old_selection: dict[str, Any] = dict(old.get("selection") or {})
    compared: set[str] = set()
    for kind, key in _SELECTION_KEY.items():
        if selection.get(key) and old_selection.get(key):
            compared.add(kind)
        elif selection.get(key) or old_selection.get(key):
            where = "previous" if not old_selection.get(key) else "current"
            notices.append(tr.t(f"doc_md.changes.notice.not_compared_{where}", key=key))

    before = _by_kind(cast(list[dict[str, Any]], old["objects"]))
    after = _by_kind([{**entry.record, "path": entry.path} for entry in current])
    old_filter = TableFilter.from_catalog(old.get("filter"))
    # Por patrones: ``frontera`` no cambia lo que se documenta
    if (old_filter and old_filter.to_catalog()) != (table_filter and table_filter.to_catalog()):
        notices.append(tr.t("doc_md.changes.notice.filters"))
        filters = [f for f in (old_filter, table_filter) if f is not None]
        for kind in ("table", "view"):
            for side in (before, after):
                if kind in side:
                    side[kind] = {
                        name: obj for name, obj in side[kind].items() if all(f.matches(name) for f in filters)
                    }
    changes = Changes(
        diff=SchemaDiff(
            source_label=previous.label,
            target_label=_ES.t("doc_md.changes.label.current", database=database, schema=schema),
        ),
        labels=(previous.label_in(tr), tr.t("doc_md.changes.label.current", database=database, schema=schema)),
    )
    table_diffs = _compare(before.get("table", {}), after.get("table", {}), _table_diff) if "table" in compared else []
    hidden = _hidden_definitions(before.get("view", {}), after.get("view", {})) if "view" in compared else []
    view_diffs = _compare(before.get("view", {}), after.get("view", {}), _view_diff) if "view" in compared else []
    view_diffs = [diff for diff in view_diffs if diff.view_name not in hidden]
    unread = _unread_defaults(before.get("table", {}), after.get("table", {})) if "table" in compared else []
    routine_diffs: list[RoutineDiff] = []
    not_comparable: list[str] = []
    other_kinds = sorted((set(before) | set(after)) - {"table", "view"})
    for kind in other_kinds:
        if kind in _SELECTION_KEY and kind not in compared:
            continue
        old_routines, new_routines = before.get(kind, {}), after.get(kind, {})
        mixed = _mixed_routines(old_routines, new_routines)
        not_comparable += mixed
        unread_routines = _hidden_definitions(old_routines, new_routines)
        hidden += unread_routines
        for name, status in _statuses(old_routines, new_routines):
            if name in mixed or name in unread_routines:
                continue
            if kind in {"procedure", "function"}:
                routine_type = cast(Literal["PROCEDURE", "FUNCTION"], kind.upper())
                routine_diffs.append(RoutineDiff(routine_name=name, routine_type=routine_type, status=status))
            else:
                changes.other_routines.append((name, kind, status))
    changes.diff = SchemaDiff(
        source_label=changes.diff.source_label,
        target_label=changes.diff.target_label,
        table_diffs=tuple(table_diffs),
        view_diffs=tuple(view_diffs),
        routine_diffs=tuple(sorted(routine_diffs, key=lambda r: (sort_key(r.routine_name), r.routine_type))),
        not_compared=tuple(NotCompared("DEFINITION_UNAVAILABLE", name) for name in [*unread, *hidden, *not_comparable]),
    )
    if unread:
        notices.append(tr.t("doc_md.changes.notice.defaults", names=", ".join(unread)))
    if hidden:
        notices.append(tr.t("doc_md.changes.notice.definitions", names=", ".join(hidden)))
    if not_comparable:
        notices.append(tr.t("doc_md.changes.notice.routines", names=", ".join(not_comparable)))
    changes.notices = notices
    return changes


Status = Literal["added", "removed", "modified"]


def _by_kind(objects: list[dict[str, Any]]) -> dict[str, dict[str, dict[str, Any]]]:
    grouped: dict[str, dict[str, dict[str, Any]]] = {}
    for obj in objects:
        grouped.setdefault(str(obj.get("kind")), {})[str(obj.get("name"))] = obj
    return grouped


def _mixed_routines(before: dict[str, dict[str, Any]], after: dict[str, dict[str, Any]]) -> list[str]:
    """Rutinas que el catálogo anterior no guardó por separado: no se sabe si han cambiado.

    Hasta la 10.3.0, el registro de una sobrecarga no llevaba firmas, y el de dos rutinas con el mismo nombre salvo
    mayúsculas llevaba las de las dos. Ahora cada una tiene las suyas.
    """

    def signatures(record: dict[str, Any]) -> int:
        return len(record.get("signatures") or [])

    return [
        name
        for name in sorted(set(before) & set(after), key=sort_key)
        if signatures(before[name]) != 1 and signatures(before[name]) != signatures(after[name])
    ]


def _hidden_definitions(before: dict[str, dict[str, Any]], after: dict[str, dict[str, Any]]) -> list[str]:
    """Vistas o rutinas que solo se distinguen en que una de las dos generaciones no pudo leer la definición."""
    empty = {None, sha256_text("")}

    def rest(record: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in record.items() if key not in ("hash", "definition_hash", "path")}

    return [
        name
        for name in sorted(set(before) & set(after), key=sort_key)
        if (before[name].get("definition_hash") in empty) != (after[name].get("definition_hash") in empty)
        and rest(before[name]) == rest(after[name])
    ]


def _statuses(before: dict[str, dict[str, Any]], after: dict[str, dict[str, Any]]) -> list[tuple[str, Status]]:
    """Nombre y estado de lo añadido, eliminado o con otro hash, en orden estable."""
    result: list[tuple[str, Status]] = []
    for name in sorted(set(before) | set(after), key=sort_key):
        if name not in before:
            result.append((name, "added"))
        elif name not in after:
            result.append((name, "removed"))
        elif before[name].get("hash") != after[name].get("hash") or (
            bool(before[name].get("materialized")) != bool(after[name].get("materialized"))
        ):
            result.append((name, "modified"))
    return result


def _compare(before: dict[str, Any], after: dict[str, Any], differ: Any) -> list[Any]:
    diffs = [differ(name, status, before.get(name), after.get(name)) for name, status in _statuses(before, after)]
    return [diff for diff in diffs if diff is not None]


def _view_diff(name: str, status: Status, old: dict[str, Any] | None, new: dict[str, Any] | None) -> ViewDiff:
    return ViewDiff(view_name=name, status=status)


def _table_diff(name: str, status: Status, old: dict[str, Any] | None, new: dict[str, Any] | None) -> TableDiff | None:
    if status != "modified" or old is None or new is None:
        return TableDiff(table_name=name, status=status)
    diff = TableDiff(
        table_name=name,
        status="modified",
        column_diffs=tuple(_column_diffs(old, new)),
        index_diffs=tuple(_index_diffs(name, old, new)),
        fk_diffs=tuple(_fk_diffs(name, old, new)),
        comment_diffs=tuple(_comment_diffs(name, old, new)),
        constraint_diffs=tuple(compare_primary_key_order(name, _pk_columns(old), _pk_columns(new))),
    )
    # Cambió el hash pero nada de lo que recoge el modelo (p. ej. identidad o columna calculada): sin entrada
    if not (diff.column_diffs or diff.index_diffs or diff.fk_diffs or diff.comment_diffs or diff.constraint_diffs):
        return None
    return diff


def _pk_columns(obj: dict[str, Any]) -> list[str]:
    pk = obj.get("pk") or {}
    return [str(c) for c in pk.get("columns", [])] if isinstance(pk, dict) else []


def _pk(obj: dict[str, Any]) -> set[str]:
    return {column.lower() for column in _pk_columns(obj)}


def _columns(obj: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(c["name"]).lower(): c for c in obj.get("columns", [])}


def _column_diffs(old: dict[str, Any], new: dict[str, Any]) -> list[ColumnDiff]:
    before, after = _columns(old), _columns(new)
    diffs = [
        ColumnDiff(before[k]["name"], "existence", "exists", "missing") for k in sorted(before.keys() - after.keys())
    ]
    diffs += [
        ColumnDiff(after[k]["name"], "existence", "missing", "exists") for k in sorted(after.keys() - before.keys())
    ]
    old_pk, new_pk = _pk(old), _pk(new)
    for key in sorted(before.keys() & after.keys()):
        s, t = before[key], after[key]
        pairs: list[tuple[Literal["type", "nullable", "primary_key", "default"], str, str]] = [
            ("type", str(s.get("type") or ""), str(t.get("type") or "")),
            ("nullable", str(bool(s.get("nullable", True))), str(bool(t.get("nullable", True)))),
            ("primary_key", str(key in old_pk), str(key in new_pk)),
            ("default", str(s.get("default") or ""), str(t.get("default") or "")),
        ]
        if _default_unread(s, t):
            pairs.pop()
        diffs += [ColumnDiff(str(t["name"]), attribute, a, b) for attribute, a, b in pairs if a != b]
    return diffs


def _default_unread(old: dict[str, Any], new: dict[str, Any]) -> bool:
    """Si alguna de las dos generaciones no pudo leer el DEFAULT (SQL Server sin ``VIEW DEFINITION``).

    Hasta la 10.3.0 se guardaba como si la columna no tuviera: un valor vacío tampoco dice que lo haya ganado.
    """
    return any(is_unread(str(column.get("default") or "")) for column in (old, new))


def _unread_defaults(before: dict[str, dict[str, Any]], after: dict[str, dict[str, Any]]) -> list[str]:
    """``tabla.columna`` de los DEFAULT que no se comparan aunque salgan distintos."""
    names: list[str] = []
    for table in sorted(before.keys() & after.keys(), key=sort_key):
        old, new = _columns(before[table]), _columns(after[table])
        names += [
            f"{table}.{new[key]['name']}"
            for key in sorted(old.keys() & new.keys())
            if old[key].get("default") != new[key].get("default") and _default_unread(old[key], new[key])
        ]
    return names


def _index_diffs(table: str, old: dict[str, Any], new: dict[str, Any]) -> list[IndexDiff]:
    before = {str(i["name"]): i for i in old.get("indexes", [])}
    after = {str(i["name"]): i for i in new.get("indexes", [])}
    diffs: list[IndexDiff] = []
    for name, status in _statuses_plain(before, after):
        s, t = before.get(name, {}), after.get(name, {})
        if status == "modified" and (s.get("columns"), s.get("unique")) == (t.get("columns"), t.get("unique")):
            continue
        diffs.append(
            IndexDiff(
                index_name=name,
                table_name=table,
                status=status,
                source_columns=", ".join(s.get("columns", [])),
                target_columns=", ".join(t.get("columns", [])),
                source_unique=bool(s.get("unique", False)),
                target_unique=bool(t.get("unique", False)),
            )
        )
    return diffs


def _fk_key(fk: dict[str, Any]) -> str:
    """Nombre de la FK o, si no tiene (SQLite), sus columnas y la tabla referenciada."""
    return str(fk.get("name") or f"({', '.join(fk.get('columns', []))}) → {_ref_table(fk)}")


def _ref_table(fk: dict[str, Any]) -> str:
    """Tabla referenciada a partir del id ``table:<schema>.<nombre>``."""
    ref = str(fk.get("ref", ""))
    return ref.split(":", 1)[-1].split(".", 1)[-1]


def _fk_action(fk: dict[str, Any], event: Literal["on_delete", "on_update"]) -> str:
    """Acción de la FK como en ``ForeignKeyDiff``: vacía si es la de por defecto (``NO ACTION``)."""
    action = str(fk.get(event) or "").upper()
    return "" if action == "NO ACTION" else action


def _fk_diffs(table: str, old: dict[str, Any], new: dict[str, Any]) -> list[ForeignKeyDiff]:
    before = {_fk_key(fk): fk for fk in old.get("fk_out", [])}
    after = {_fk_key(fk): fk for fk in new.get("fk_out", [])}
    diffs: list[ForeignKeyDiff] = []
    for name, status in _statuses_plain(before, after):
        s, t = before.get(name, {}), after.get(name, {})
        fields_ = ("columns", "ref", "ref_columns", "on_delete", "on_update")
        if status == "modified" and all(s.get(f) == t.get(f) for f in fields_):
            continue
        diffs.append(
            ForeignKeyDiff(
                fk_name=name,
                table_name=table,
                status=status,
                source_columns=", ".join(s.get("columns", [])),
                target_columns=", ".join(t.get("columns", [])),
                source_referred_table=_ref_table(s) if s else "",
                target_referred_table=_ref_table(t) if t else "",
                source_referred_columns=", ".join(s.get("ref_columns", [])),
                target_referred_columns=", ".join(t.get("ref_columns", [])),
                source_on_delete=_fk_action(s, "on_delete"),
                target_on_delete=_fk_action(t, "on_delete"),
                source_on_update=_fk_action(s, "on_update"),
                target_on_update=_fk_action(t, "on_update"),
            )
        )
    return diffs


def _statuses_plain(before: dict[str, Any], after: dict[str, Any]) -> list[tuple[str, Status]]:
    """Como :func:`_statuses` pero todo lo común es candidato a ``modified`` (quien llama decide)."""
    result: list[tuple[str, Status]] = []
    for name in sorted(set(before) | set(after), key=sort_key):
        status: Status = "added" if name not in before else "removed" if name not in after else "modified"
        result.append((name, status))
    return result


def _comment_diffs(table: str, old: dict[str, Any], new: dict[str, Any]) -> list[CommentDiff]:
    diffs: list[CommentDiff] = []
    if (old.get("comment") or "") != (new.get("comment") or ""):
        diffs.append(CommentDiff(table, None, str(old.get("comment") or ""), str(new.get("comment") or "")))
    before, after = _columns(old), _columns(new)
    for key in sorted(before.keys() & after.keys()):
        s, t = str(before[key].get("comment") or ""), str(after[key].get("comment") or "")
        if s != t:
            diffs.append(CommentDiff(table, str(after[key]["name"]), s, t))
    return diffs


# --- Salida ---


def changes_json(changes: Changes) -> str:
    """``changes.json``: ``SchemaDiff.to_dict()`` (formato ``util_bbdd.schema_diff`` v1)."""
    return json.dumps(changes.diff.to_dict(), ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def changes_page(
    changes: Changes, links: dict[tuple[str, str], str], translator: Translator | None = None
) -> list[str]:
    """``changes.md``: cabecera, avisos, resumen y una sección por tipo con enlaces a las páginas actuales.

    Args:
        changes: Resultado de :func:`build_changes`.
        links: Página actual de cada objeto, por ``(kind, nombre)`` (relativa a ``docs/``).
        translator: Idioma de los textos fijos (5.10.0); por defecto, español.
    """
    tr = translator or Translator()

    def t(key: str) -> str:
        return tr.t(f"doc_md.{key}")

    diff = changes.diff
    source, target = changes.labels or (diff.source_label, diff.target_label)
    lines = [
        f"# {t('title.changes')}",
        "",
        *md_table(["", ""], [[t("changes.row.previous"), source], [t("changes.row.current"), target]]),
        "",
    ]
    for notice in changes.notices:
        lines += admonition("warning", notice)
    summary = [
        [t("nav.tables"), *_counts([table.status for table in diff.table_diffs])],
        [t("nav.views"), *_counts([v.status for v in diff.view_diffs])],
        [
            t("nav.routines"),
            *_counts([r.status for r in diff.routine_diffs] + [s for _, _, s in changes.other_routines]),
        ],
    ]
    headers = [t("col.kind"), t("col.added"), t("col.removed"), t("col.modified")]
    lines += [f"## {t('changes.summary')}", "", *md_table(headers, summary), ""]
    if not diff.has_differences and not changes.other_routines:
        return [*lines, t("changes.none"), ""]
    for table in diff.table_diffs:
        link = links.get(("table", table.table_name))
        lines += _object_heading(t("changes.kind.table"), table.table_name, table.status, link, tr)
        lines += _table_details(table, tr)
    for view in diff.view_diffs:
        lines += _object_heading(
            t("changes.kind.view"), view.view_name, view.status, links.get(("view", view.view_name)), tr
        )
        if view.status == "modified":
            lines += [t("changes.view_modified"), ""]
    routines = [(r.routine_name, r.routine_type.lower(), r.status) for r in diff.routine_diffs] + changes.other_routines
    for name, kind, status in routines:
        lines += _object_heading(kind.title(), name, status, links.get((kind, name)), tr)
    return lines


def _counts(statuses: list[str]) -> list[int]:
    return [statuses.count("added"), statuses.count("removed"), statuses.count("modified")]


def _status(status: str, tr: Translator) -> str:
    """Estado visible (``added`` → «Añadida» / «Added»); uno desconocido, tal cual."""
    return tr.t(f"doc_md.changes.status.{status}") if status in _STATUSES else status


def _object_heading(kind: str, name: str, status: str, link: str | None, tr: Translator) -> list[str]:
    title = md_link(name, link) if link and status != "removed" else md_text(name)
    return [f"## {kind} {title}: {_status(status, tr).lower()}", ""]


def _cell(value: Any) -> str:
    text = "" if value is None else str(value)
    return code_span(text, in_table=True) if text else ""


def _table_details(table: TableDiff, tr: Translator) -> list[str]:
    def t(key: str) -> str:
        return tr.t(f"doc_md.{key}")

    before, after = t("col.before"), t("col.after")
    lines: list[str] = []
    if table.column_diffs:
        rows = [
            [c.column_name, t(f"changes.attribute.{c.attribute}"), c.source_value, c.target_value]
            for c in table.column_diffs
        ]
        lines += [
            f"### {t('changes.section.columns')}",
            "",
            *md_table([t("col.column"), t("col.change"), before, after], rows, cell_renderers=_CODE_COLS),
            "",
        ]
    if table.constraint_diffs:  # solo el orden de la clave primaria
        rows = [[k.source_definition, k.target_definition] for k in table.constraint_diffs]
        lines += [
            f"### {t('changes.section.primary_key')}",
            "",
            *md_table([before, after], rows, cell_renderers={0: _cell, 1: _cell}),
            "",
        ]
    if table.index_diffs:
        rows = [[i.index_name, _status(i.status, tr), i.source_columns, i.target_columns] for i in table.index_diffs]
        lines += [
            f"### {t('changes.section.indices')}",
            "",
            *md_table([t("col.index"), t("col.status"), before, after], rows, cell_renderers=_CODE_COLS),
            "",
        ]
    if table.fk_diffs:
        rows = [
            [
                f.fk_name,
                _status(f.status, tr),
                _fk_text(
                    f.source_columns,
                    f.source_referred_table,
                    f.source_referred_columns,
                    f.source_on_delete,
                    f.source_on_update,
                ),
                _fk_text(
                    f.target_columns,
                    f.target_referred_table,
                    f.target_referred_columns,
                    f.target_on_delete,
                    f.target_on_update,
                ),
            ]
            for f in table.fk_diffs
        ]
        lines += [
            f"### {t('changes.section.fks')}",
            "",
            *md_table(["FK", t("col.status"), before, after], rows, cell_renderers=_CODE_COLS),
            "",
        ]
    if table.comment_diffs:
        rows = [
            [c.column_name or t("changes.table_comment"), c.source_comment, c.target_comment]
            for c in table.comment_diffs
        ]
        lines += [f"### {t('changes.section.comments')}", "", *md_table([t("col.object"), before, after], rows), ""]
    return lines


def _fk_text(columns: str, table: str, ref_columns: str, on_delete: str, on_update: str) -> str:
    if not columns and not table:
        return ""
    actions = (f" ON {event} {action}" for event, action in (("DELETE", on_delete), ("UPDATE", on_update)) if action)
    return f"({columns}) → {table}({ref_columns}){''.join(actions)}"


#: Columnas de las tablas de detalle que se muestran como código (nombres y valores del catálogo)
_CODE_COLS: dict[int, Any] = {0: _cell, 2: _cell, 3: _cell}


__all__: list[str] = [
    "Changes",
    "PreviousCatalog",
    "build_changes",
    "changes_json",
    "changes_page",
    "load_previous",
]
