"""Reporter de plan de migración en Excel, para repartirlo y revisarlo entre varias personas (9.12.0)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Final

from ..._core.i18n import Locale, Translator

if TYPE_CHECKING:
    from ..._core.excel_sheets import CellValue
    from ..ir.models import MigrationPlan

_SEVERITY_FILL: Final[dict[str, str]] = {"ERROR": "FFFEE2E2", "WARNING": "FFFEF3C7", "INFO": "FFDDEBF7"}


def write_plan_excel(plan: MigrationPlan, output: str | Path, *, locale: Locale = "es") -> Path:
    """Escribe el plan de migración en un libro de Excel.

    Hojas, siempre las seis y en este orden: Resumen, Tablas, Columnas (con el tipo en el origen y en el destino), Avisos
    (con código y propuestas), Vistas y Rutinas. No lleva SQL: el script está en :meth:`MigrationPlan.emit_ddl`.

    Los avisos son los de ``plan.warnings`` en ese momento. Algunos solo se descubren al emitir el DDL: llama antes a
    ``emit_ddl()`` o ``emit_statements()`` para que salgan también. ``locale`` traduce hojas, cabeceras y textos fijos; el
    mensaje de cada aviso está en español en los dos idiomas (para identificarlo, usa el código).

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
            for warning in plan.warnings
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


__all__: list[str] = ["write_plan_excel"]
