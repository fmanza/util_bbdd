"""Reporters de migración en Excel: el plan, para revisarlo, y lo que pasó en el destino, para corregirlo (10.0.0)."""

from __future__ import annotations

import re

from collections import Counter
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Final

from ..._core.exceptions import InvalidArgumentError
from ..._core.i18n import Locale, Translator
from ..._core.sanitize import sanitize_error_message
from .._statements import first_sql_line
from .._warning_texts import translate, translate_items

if TYPE_CHECKING:
    from ..._core.excel_sheets import CellValue, SheetWriter
    from ..ir.models import MigrationPlan
    from ..ir.results import ExecutionResult, MissingReference, TargetCheck, UndoResult

_SEVERITY_FILL: Final[dict[str, str]] = {"ERROR": "FFFEE2E2", "WARNING": "FFFEF3C7", "INFO": "FFDDEBF7"}
_ENGINE_DETAIL: Final = re.compile(r"\s(?:DETAIL|ORA-03301):")
_VIEW_STATES: Final[dict[bool | None, str]] = {True: "valid", False: "invalid", None: "unchecked"}


def write_plan_excel(plan: MigrationPlan, output: str | Path, *, locale: Locale = "es") -> Path:
    """Escribe el plan de migración en un libro de Excel.

    Hojas, siempre las seis y en este orden: Resumen, Tablas, Columnas (con el tipo en el origen y en el destino), Avisos
    (con código y propuestas), Vistas y Rutinas. No lleva SQL: el script está en :meth:`MigrationPlan.emit_ddl`.

    Los avisos son los de ``plan.warnings`` en ese momento. Algunos solo se descubren al emitir el DDL: llama antes a
    ``emit_ddl()`` o ``emit_statements()`` para que salgan también. ``locale`` traduce hojas, cabeceras, textos fijos y los
    avisos (:meth:`MigrationWarning.translated`), también los de un plan guardado.

    Args:
        plan: Plan de ``MigrationPlanner.plan()``. No se modifica.
        output: Ruta del ``.xlsx``. Se crea su carpeta si no existe y se sobrescribe el fichero.
        locale: Idioma del libro, ``"es"`` o ``"en"``.

    Returns:
        La ruta del fichero escrito.

    Raises:
        ValueError: ``locale`` no soportado.
        OSError: No se puede escribir el fichero (permisos, disco lleno o abierto en Excel).

    Example:
        >>> plan = planner.plan(manager, "VENTAS")  # doctest: +SKIP
        >>> ddl = plan.emit_ddl()  # doctest: +SKIP
        >>> write_plan_excel(plan, "informes/plan.xlsx")  # doctest: +SKIP
    """
    # Aquí y no arriba: openpyxl y pandas duplicarían lo que tarda ``import util_bbdd.migrate`` sin pedir ningún Excel.
    from ..._core.excel_sheets import SheetWriter, new_workbook

    tr = Translator(locale)
    path = Path(output)
    workbook = new_workbook()
    writer = SheetWriter(workbook, tr)
    # Un aviso nombra el objeto como está en el origen o en el destino, según dónde se genera.
    by_object = Counter(warning.table.lower() for warning in plan.warnings)

    def warnings_of(name: str, original_name: str) -> int:
        return sum(by_object[key] for key in {name.lower(), original_name.lower()})

    def headers(*keys: str) -> list[str]:
        return [tr.t(f"migrate.col.{key}") for key in keys]

    writer.add_table(
        tr.t("migrate.sheet.summary"), headers("concept", "value"), _summary(plan, tr), wrap={1}, autofilter=False
    )
    writer.add_table(
        tr.t("migrate.sheet.tables"),
        headers("table", "original_table", "columns", "primary_key", "indexes", "foreign_keys", "warnings", "comment"),
        (
            (
                table.name, table.original_name, len(table.columns), ", ".join(table.primary_key), len(table.indexes),
                len(table.foreign_keys), warnings_of(table.name, table.original_name), table.comment,
            )
            for table in plan.tables
        ),
        wrap={7},
    )  # fmt: skip
    writer.add_table(
        tr.t("migrate.sheet.columns"),
        headers(
            "table", "position", "column", "original_column", "source_type", "target_type", "nullable", "default",
            "primary_key", "auto_increment", "omitted", "comment",
        ),
        (
            (
                table.name, position, column.name, column.original_name, column.source_type, column.target_type,
                column.nullable, column.default, column.is_primary_key or column.name in table.primary_key,
                column.auto_increment, column.omit, column.comment,
            )
            for table in plan.tables
            for position, column in enumerate(table.columns, 1)
        ),
        wrap={11},
    )  # fmt: skip
    writer.add_table(
        tr.t("migrate.sheet.warnings"),
        headers("severity", "category", "code", "object", "column", "source_type", "target", "message", "proposals"),
        (
            (
                warning.severity, warning.category, warning.code, warning.table, warning.column, warning.source_type,
                warning.target_type, warning.message, "\n".join(warning.proposals),
            )
            for warning in (original.translated(locale) for original in plan.warnings)
        ),
        fills={0: _SEVERITY_FILL},
        wrap={7, 8},
    )  # fmt: skip
    writer.add_table(
        tr.t("migrate.sheet.views"),
        headers("view", "original_view", "warnings", "comment"),
        (
            (view.name, view.original_name, warnings_of(view.name, view.original_name), view.comment)
            for view in plan.views
        ),
        wrap={3},
    )
    writer.add_table(
        tr.t("migrate.sheet.routines"),
        headers("routine", "original_routine", "type", "package", "body_available", "warnings", "comment"),
        (
            (
                routine.name, routine.original_name, routine.routine_type, routine.package_name, bool(routine.body),
                warnings_of(routine.name, routine.original_name), routine.comment,
            )
            for routine in plan.routines
        ),
        wrap={6},
    )  # fmt: skip

    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)
    return path


def write_target_excel(
    output: str | Path,
    *,
    check: TargetCheck | None = None,
    result: ExecutionResult | None = None,
    undo: UndoResult | None = None,
    locale: Locale = "es",
) -> Path:
    """Escribe en Excel la comprobación del destino, el resultado de aplicar el plan y el de deshacerlo.

    Hojas, en este orden: Resumen; con ``check``, Conflictos, Objetos rechazados, Vistas, Claves que no encajan (las que
    apuntan a tablas que el plan no crea) y Claves largas; con ``result``, Sentencias con error y Claves omitidas; con ``undo``,
    Objetos borrados y Objetos que se quedan.

    De cada sentencia sale solo la primera línea, y de cada error, su primera línea sin los datos que el motor añade.
    ``locale`` traduce lo que escribe la librería; los errores del motor llegan en el idioma del servidor.

    Args:
        output: Ruta del ``.xlsx``. Se crea su carpeta si no existe y se sobrescribe el fichero.
        check: Resultado de :meth:`MigrationPlan.check_target`. Sin ``validate_objects`` ni ``validate_views``, sus hojas
            salen vacías; el resumen dice si se pidió la de objetos y cuántas vistas se comprobaron.
        result: Resultado de :meth:`MigrationPlan.execute`. Si se detuvo, está en ``error.result``.
        undo: Resultado de :meth:`MigrationPlan.undo`.
        locale: Idioma del libro, ``"es"`` o ``"en"``.

    Returns:
        La ruta del fichero escrito.

    Raises:
        ValueError: ``locale`` no soportado, o sin ``check``, ``result`` ni ``undo``.
        OSError: No se puede escribir el fichero (permisos, disco lleno o abierto en Excel).

    Example:
        >>> check = plan.check_target(target, validate_objects=True)  # doctest: +SKIP
        >>> write_target_excel("informes/destino.xlsx", check=check)  # doctest: +SKIP
    """
    from ..._core.excel_sheets import SheetWriter, new_workbook

    tr = Translator(locale)
    if check is None and result is None and undo is None:
        raise InvalidArgumentError(
            "write_target_excel necesita check, result o undo", code="MIGRATE_TARGET_EXCEL_EMPTY"
        )
    path = Path(output)
    workbook = new_workbook()
    writer = SheetWriter(workbook, tr)

    def headers(*keys: str) -> list[str]:
        return [tr.t(f"migrate.col.{key}") for key in keys]

    writer.add_table(
        tr.t("migrate.sheet.summary"),
        headers("concept", "value"),
        _target_summary(check, result, undo, tr),
        wrap={1},
        autofilter=False,
    )
    if check is not None:
        _add_check_sheets(writer, check, tr, headers)
    if result is not None:
        _add_result_sheets(writer, result, tr, headers)
    if undo is not None:
        _add_undo_sheets(writer, undo, tr, headers)
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)
    return path


def _add_check_sheets(
    writer: SheetWriter, check: TargetCheck, tr: Translator, headers: Callable[..., list[str]]
) -> None:
    """Hojas de :class:`TargetCheck`."""
    kinds = {kind: tr.t(f"migrate.kind.{kind}") for kind in ("table", "view")}
    writer.add_table(
        tr.t("migrate.sheet.conflicts"),
        headers("object", "type", "existing_object", "existing_type"),
        ((c.name, kinds[c.kind], c.existing_name, kinds[c.existing_kind]) for c in check.conflicts),
    )
    writer.add_table(
        tr.t("migrate.sheet.rejected_objects"),
        headers("object", "error"),
        ((translate_items(o.statement, tr.locale), _error(o.error, tr)) for o in check.objects),
        wrap={0, 1},
    )
    states = {state: tr.t(f"migrate.view_state.{key}") for state, key in _VIEW_STATES.items()}
    writer.add_table(
        tr.t("migrate.sheet.views"),
        headers("view", "state", "method", "error"),
        ((v.view, states[v.valid], tr.t(f"migrate.method.{v.method}"), _error(v.error, tr)) for v in check.views),
        fills={1: {states[False]: _SEVERITY_FILL["ERROR"], states[None]: _SEVERITY_FILL["WARNING"]}},
        wrap={3},
    )
    writer.add_table(
        tr.t("migrate.sheet.missing_references"),
        headers("table", "foreign_key", "columns", "ref_schema", "ref_table", "ref_columns", "reason", "detail"),
        (
            (*_reference(reference), tr.t(f"migrate.reason.{reference.reason}"), translate(reference.detail, tr.locale))
            for reference in check.missing_references
        ),
        wrap={7},
    )
    writer.add_table(
        tr.t("migrate.sheet.long_keys"),
        headers("table", "key", "columns", "size", "limit", "effect"),
        (
            (key.table, key.key, ", ".join(key.columns), key.size, key.limit, tr.t(f"migrate.effect.{key.effect}"))
            for key in check.long_keys
        ),
        fills={5: {tr.t("migrate.effect.rejected"): _SEVERITY_FILL["ERROR"]}},
        wrap={5},
    )


def _add_result_sheets(
    writer: SheetWriter, result: ExecutionResult, tr: Translator, headers: Callable[..., list[str]]
) -> None:
    """Hojas de :class:`ExecutionResult`."""
    writer.add_table(
        tr.t("migrate.sheet.failures"),
        headers("position", "statement", "error_type", "error", "detail", "caused_by"),
        (
            (
                failure.position, first_sql_line(failure.statement), failure.error_type, _error(failure.message, tr),
                _error(failure.detail, tr), failure.caused_by,
            )
            for failure in result.failures
        ),
        wrap={1, 3, 4},
    )  # fmt: skip
    writer.add_table(
        tr.t("migrate.sheet.skipped_keys"),
        headers(
            "position", "table", "foreign_key", "columns", "ref_schema", "ref_table", "ref_columns", "reason", "detail"
        ),
        (
            (
                skipped.position, *_reference(skipped.reference), tr.t(f"migrate.reason.{skipped.reference.reason}"),
                translate(skipped.reference.detail, tr.locale),
            )
            for skipped in result.skipped
        ),
        wrap={8},
    )  # fmt: skip


def _add_undo_sheets(writer: SheetWriter, undo: UndoResult, tr: Translator, headers: Callable[..., list[str]]) -> None:
    """Hojas de :class:`UndoResult`."""
    writer.add_table(
        tr.t("migrate.sheet.would_undo" if undo.dry_run else "migrate.sheet.undone"),
        headers("type", "object"),
        ((tr.t(f"migrate.kind.{item.kind}"), item.name) for item in undo.undone),
    )
    writer.add_table(
        tr.t("migrate.sheet.kept"),
        headers("type", "object", "reason", "detail"),
        (
            (
                tr.t(f"migrate.kind.{item.kind}"), item.name, tr.t(f"migrate.undo_reason.{item.reason}"),
                # undo() une en una línea el mensaje del motor: sus líneas de detalle pueden llevar valores de filas.
                _error(_ENGINE_DETAIL.split(item.detail)[0], tr),
            )
            for item in undo.kept
        ),
        wrap={1, 3},
    )  # fmt: skip


def _reference(reference: MissingReference) -> tuple[CellValue, ...]:
    """Celdas comunes de una clave que no encaja."""
    return (
        reference.table, reference.constraint, ", ".join(reference.columns), reference.ref_schema, reference.ref_table,
        ", ".join(reference.ref_columns),
    )  # fmt: skip


def _error(message: str | None, tr: Translator) -> str | None:
    """Error del motor saneado, o motivo de la librería en el idioma del libro."""
    return translate(sanitize_error_message(message), tr.locale) if message else None


def _target_summary(
    check: TargetCheck | None, result: ExecutionResult | None, undo: UndoResult | None, tr: Translator
) -> Iterator[tuple[str, CellValue]]:
    """Filas de la hoja Resumen de :func:`write_target_excel`."""

    def label(key: str) -> str:
        return tr.t(f"migrate.{key}")

    if check is not None:
        yield label("target.check_ok"), check.ok
        yield label("target.schema"), check.schema
        if check.database is not None:
            yield label("target.database"), check.database
        coverage = "not_requested" if check.objects_method is None else "partial" if check.partial else "complete"
        yield label("target.objects_check"), label(f"target.objects_{coverage}")
        yield label("sheet.conflicts"), len(check.conflicts)
        yield label("sheet.rejected_objects"), len(check.objects)
        yield label("target.checked_views"), sum(view.valid is not None for view in check.views)
        yield label("target.invalid_views"), len(check.invalid_views)
        yield label("target.unchecked_views"), sum(view.valid is None for view in check.views)
        yield label("sheet.missing_references"), len(check.missing_references)
        yield label("sheet.long_keys"), len(check.long_keys)
        if check.text is not None:
            yield label("target.charset"), check.text.charset
            yield label("target.collation"), check.text.collation
            yield label("target.text_exists"), check.text.exists
            yield label("target.unicode"), check.text.unicode
    if result is not None:
        yield label("target.result_ok"), result.ok
        yield label("target.dry_run"), result.dry_run
        yield label("target.statements"), result.total
        yield label("target.applied"), result.applied
        yield label("sheet.failures"), len(result.failures)
        yield label("sheet.skipped_keys"), len(result.skipped)
    if undo is not None:
        yield label("target.undo_complete"), undo.complete
        yield label("target.undo_schema"), undo.schema
        yield label("target.undo_dry_run"), undo.dry_run
        yield label("sheet.would_undo" if undo.dry_run else "sheet.undone"), len(undo.undone)
        yield label("sheet.kept"), len(undo.kept)


def _summary(plan: MigrationPlan, tr: Translator) -> Iterator[tuple[str, CellValue]]:
    """Filas de la hoja Resumen."""

    def label(key: str) -> str:
        return tr.t(f"migrate.{key}")

    columns = [column for table in plan.tables for column in table.columns]
    yield label("summary.source_engine"), plan.source_engine
    yield label("summary.target_engine"), plan.target_engine
    yield label("summary.source_schema"), plan.source_schema
    yield label("sheet.tables"), len(plan.tables)
    yield label("sheet.columns"), len(columns)
    yield label("summary.omitted_columns"), sum(column.omit for column in columns)
    yield label("sheet.views"), len(plan.views)
    yield label("sheet.routines"), len(plan.routines)
    yield label("summary.errors"), plan.error_count
    yield label("summary.warnings"), plan.warning_count
    yield label("summary.infos"), plan.info_count
    if plan.table_filter is not None:
        yield label("summary.include"), ", ".join(plan.table_filter.include)
        yield label("summary.exclude"), ", ".join(plan.table_filter.exclude)
    if plan.frontier:
        yield label("summary.frontier"), ", ".join(plan.frontier)


__all__: list[str] = ["write_plan_excel", "write_target_excel"]
