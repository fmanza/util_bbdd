"""Utilidades base compartidas entre los reporters de SchemaDiff."""

from __future__ import annotations

import re

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from util_bbdd._core.i18n import DEFAULT_LOCALE, Translator
from util_bbdd._core.markdown import escape_html
from util_bbdd._core.mermaid import escape_mermaid_label  # movida a _core en 5.3.0 (común con analysis)
from util_bbdd.comparar._ddl import DdlNormalizer

if TYPE_CHECKING:
    from collections.abc import Callable

    from util_bbdd.comparar.models import NotCompared, SchemaDiff

StatusLabel = Literal["added", "removed", "modified"]

STATUS_ES: dict[str, str] = {
    "added": "Añadido",
    "removed": "Eliminado",
    "modified": "Modificado",
}

#: Clave de catálogo (namespace ``comparar``) de cada estado; ``STATUS_ES`` se conserva por compatibilidad (5.10.0).
_STATUS_KEYS: dict[str, str] = {
    "added": "comparar.status.added",
    "removed": "comparar.status.removed",
    "modified": "comparar.status.modified",
}

STATUS_EMOJI: dict[str, str] = {
    "added": "✅",
    "removed": "❌",
    "modified": "⚠️",
}


@dataclass(frozen=True)
class DiffSummary:
    """Resumen de diferencias derivado de SchemaDiff para facilitar el rendering."""

    source_label: str
    target_label: str
    total_tables: int
    tables_added: int
    tables_removed: int
    tables_modified: int
    total_views: int
    views_added: int
    views_removed: int
    views_modified: int
    total_routines: int
    routines_added: int
    routines_removed: int
    routines_modified: int
    has_differences: bool


def build_diff_summary(diff: SchemaDiff) -> DiffSummary:
    """Construye un DiffSummary a partir de un SchemaDiff."""
    tables_added = sum(1 for t in diff.table_diffs if t.status == "added")
    tables_removed = sum(1 for t in diff.table_diffs if t.status == "removed")
    tables_modified = sum(1 for t in diff.table_diffs if t.status == "modified")
    views_added = sum(1 for v in diff.view_diffs if v.status == "added")
    views_removed = sum(1 for v in diff.view_diffs if v.status == "removed")
    views_modified = sum(1 for v in diff.view_diffs if v.status == "modified")
    routines_added = sum(1 for r in diff.routine_diffs if r.status == "added")
    routines_removed = sum(1 for r in diff.routine_diffs if r.status == "removed")
    routines_modified = sum(1 for r in diff.routine_diffs if r.status == "modified")
    return DiffSummary(
        source_label=diff.source_label,
        target_label=diff.target_label,
        total_tables=len(diff.table_diffs),
        tables_added=tables_added,
        tables_removed=tables_removed,
        tables_modified=tables_modified,
        total_views=len(diff.view_diffs),
        views_added=views_added,
        views_removed=views_removed,
        views_modified=views_modified,
        total_routines=len(diff.routine_diffs),
        routines_added=routines_added,
        routines_removed=routines_removed,
        routines_modified=routines_modified,
        has_differences=diff.has_differences,
    )


def status_labels(translator: Translator | None = None) -> dict[str, str]:
    """Etiquetas visibles de los estados (``added``/``removed``/``modified``) en el idioma de ``translator``.

    Args:
        translator: Idioma de salida; por defecto, español (los mismos valores que ``STATUS_ES``).

    Returns:
        Mapa estado → etiqueta.
    """
    tr = translator or Translator()
    return {status: tr.t(key) for status, key in _STATUS_KEYS.items()}


def _summary_text(diff: SchemaDiff, translator: Translator) -> str:
    """El resumen de ``SchemaComparator`` (``SchemaDiff.summary``) armado en el idioma de ``translator``."""
    parts: list[str] = []
    if diff.table_diffs:
        parts.append(
            translator.t(
                "comparar.summary.tables",
                added=sum(1 for t in diff.table_diffs if t.status == "added"),
                removed=sum(1 for t in diff.table_diffs if t.status == "removed"),
                modified=sum(1 for t in diff.table_diffs if t.status == "modified"),
            )
        )
    if diff.view_diffs:
        parts.append(translator.t("comparar.summary.views", count=len(diff.view_diffs)))
    if diff.routine_diffs:
        parts.append(translator.t("comparar.summary.routines", count=len(diff.routine_diffs)))
    return " | ".join(parts) if parts else translator.t("comparar.summary.none")


def localized_summary(diff: SchemaDiff, translator: Translator | None = None) -> str:
    """``diff.summary`` en el idioma de salida.

    El comparador escribe el resumen en español. En otro idioma se rehace con los mismos contadores si el texto es el
    del comparador; un resumen escrito por quien llama se deja tal cual.

    Args:
        diff: Resultado de la comparación.
        translator: Idioma de salida; por defecto, español (devuelve ``diff.summary`` sin tocar).

    Returns:
        Texto del resumen (vacío si ``diff.summary`` lo está).
    """
    if translator is None or translator.locale == DEFAULT_LOCALE or not diff.summary:
        return diff.summary
    if diff.summary != _summary_text(diff, Translator(DEFAULT_LOCALE)):
        return diff.summary
    return _summary_text(diff, translator)


def definition_texts(source: str, target: str, clean: Callable[[str], str]) -> tuple[str, str]:
    """Las dos definiciones para un informe, limpias con ``clean``; las originales si la limpieza las deja iguales.

    ``clean`` quita lo que no importa entre motores (``SQL SECURITY``, por ejemplo): si la diferencia es justo eso, el
    informe enseñaría dos textos idénticos (9.8.0).
    """
    left, right = (clean(ddl) if ddl else "" for ddl in (source, target))
    return (source, target) if left == right else (left, right)


def not_compared_texts(diff: SchemaDiff, translator: Translator | None = None) -> list[str]:
    """Lo que no se ha podido comparar (``SchemaDiff.not_compared``), una línea por elemento (9.8.0)."""
    tr = translator or Translator()

    def key(note: NotCompared) -> str:
        unnamed = note.code == "OBJECTS_NOT_VISIBLE" and not note.object_name
        return f"comparar.not_compared.{note.code}{'_UNNAMED' if unnamed else ''}"

    return [
        " ".join(
            tr.t(key(n), object=n.object_name, detail=n.detail).splitlines()
        )  # un nombre con saltos de línea no puede salirse de su línea (en el script SQL, del comentario)
        for n in diff.not_compared
    ]


def sanitize_filename(label: str) -> str:
    """Convierte un label de schema en un nombre de fichero válido."""
    sanitized = re.sub(r"[^\w\-]", "_", label)
    return sanitized[:64]


def build_output_stem(diff: SchemaDiff) -> str:
    """Genera el nombre base (sin extensión) para el fichero de reporte.

    Usa ``source_short_label`` / ``target_short_label`` cuando están disponibles
    (producen nombres compactos con usuario/schema/database según motor).
    Recae en ``source_label`` / ``target_label`` para retrocompatibilidad.
    """
    src_short = diff.source_short_label
    tgt_short = diff.target_short_label
    if src_short and tgt_short:
        src = sanitize_filename(src_short)
        tgt = sanitize_filename(tgt_short)
    else:
        src = sanitize_filename(diff.source_label)
        tgt = sanitize_filename(diff.target_label)
    return f"{src}_vs_{tgt}_diff"


def escape_markdown_table_cell(value: str) -> str:
    """Escapa texto libre (p.ej. comentarios de BD) para una celda de tabla Markdown.

    BLK-07 (AUDIT_CODE 2026-09-22): un comentario de BD es texto libre sin
    restricciones — puede contener "|" (rompe la estructura de columnas de la
    tabla), backticks (abren un code span sin cerrar) o saltos de línea
    (terminan la fila antes de tiempo). Se escapan con backslash por ser
    caracteres de puntuación ASCII válidos para backslash-escape en CommonMark.

    5.3.0: también ``&``, ``<`` y ``>`` como entidades; el HTML de un comentario llegaba tal cual a la vista previa o
    al sitio que publica el informe.

    11.0.2: también ``{`` y ``}``, como en ``doc``: la extensión ``attr_list`` convierte ``{onmouseover=…}`` en un
    atributo de la celda.
    """
    if not value:
        return value
    escaped = escape_html(value).replace("\\", "\\\\").replace("|", "\\|").replace("`", "\\`")
    escaped = escaped.replace("{", "&#123;").replace("}", "&#125;")
    return escaped.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")


__all__: list[str] = [
    "STATUS_EMOJI",
    "STATUS_ES",
    "DdlNormalizer",  # reexportado desde comparar/_ddl.py
    "DiffSummary",
    "StatusLabel",
    "build_diff_summary",
    "build_output_stem",
    "escape_markdown_table_cell",
    "escape_mermaid_label",  # reexportado desde _core/mermaid.py
    "definition_texts",
    "localized_summary",
    "not_compared_texts",
    "sanitize_filename",
    "status_labels",
]
