"""Vista previa del volcado (``DumpPlan``) en Excel, para aprobarla antes de escribir en el destino (9.12.0)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator, Mapping
from pathlib import Path

from .._core.excel_sheets import CellValue, SheetWriter, new_workbook
from .._core.exceptions import DumpReportError
from .._core.i18n import Locale, Translator
from ._models import DumpPlan

RowCounts = Mapping[str, int | None]
"""Filas por tabla; ``None`` o sin entrada: no se saben y la celda queda vacía."""


def write_dump_plan_excel(
    plan: DumpPlan,
    output: str | Path,
    *,
    locale: Locale = "es",
    source_rows: RowCounts | None = None,
    target_rows: RowCounts | None = None,
) -> Path:
    """Escribe la vista previa de un volcado en un libro de Excel.

    Hojas, siempre las cuatro y en este orden: Resumen, Orden de carga, Avisos (todos los de ``plan.warnings``, también
    los ``CONSISTENT_READ_*``) y Columnas sin correspondencia (las que no se copian y las obligatorias del destino que el
    origen no tiene).

    ``locale`` traduce hojas, cabeceras, textos fijos y el mensaje de cada aviso (``DumpPlanWarning.localized``). Un aviso
    construido solo con ``message`` sale tal cual.

    Args:
        plan: Resultado de ``DumpOrchestrator.plan()``.
        output: Ruta del ``.xlsx``. Se crea su carpeta si no existe y se sobrescribe el fichero.
        locale: Idioma del libro, ``"es"`` o ``"en"``.
        source_rows: Filas por tabla del origen (``DumpPlanTable.table_name``). El plan no las cuenta: con ``None`` la
            columna no aparece.
        target_rows: Filas por tabla del destino (``DumpPlanTable.target_table``). Con ``None`` la columna no aparece.

    Returns:
        La ruta del fichero escrito.

    Raises:
        ValueError: ``locale`` no soportado.
        DumpReportError: No se puede escribir el libro (permisos, disco lleno o abierto en Excel); ``output_path`` lleva
            la ruta.

    Example:
        >>> plan = DumpOrchestrator(config).plan()  # doctest: +SKIP
        >>> write_dump_plan_excel(plan, "informes/vista_previa.xlsx", source_rows={"clientes": 1200})  # doctest: +SKIP
    """
    tr = Translator(locale)
    path = Path(output)
    try:
        workbook = new_workbook()
        writer = SheetWriter(workbook, tr, header_fill="FF4472C4")
        writer.add_table(
            tr.t("dump.plan.sheet.summary"),
            [tr.t("dump.plan.col.concept"), tr.t("dump.col.value")],
            _summary(plan, tr),
            autofilter=False,
        )
        _add_load_order(writer, plan, tr, source_rows, target_rows)
        writer.add_table(
            tr.t("dump.plan.sheet.warnings"),
            [tr.t("dump.plan.col.code"), tr.t("dump.col.table"), tr.t("dump.col.message")],
            ((warning.code, warning.table, warning.localized(locale)) for warning in plan.warnings),
            wrap={2},
        )
        skipped, required = tr.t("dump.plan.columns.skipped"), tr.t("dump.plan.columns.required")
        writer.add_table(
            tr.t("dump.plan.sheet.columns"),
            [tr.t("dump.col.table"), tr.t("dump.plan.col.column"), tr.t("dump.plan.col.effect")],
            (
                (table.table_name, column, effect)
                for table in plan.tables
                for columns, effect in ((table.skipped_columns, skipped), (table.required_target_columns, required))
                for column in columns
            ),
            fills={2: {required: "FFFCE4D6"}},
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        workbook.save(path)
    except Exception as exc:
        # Como DumpReporter: cualquier fallo del informe llega con el mismo tipo, no solo OSError.
        raise DumpReportError(
            f"Error generando el Excel de la vista previa del volcado '{path}': {exc}", output_path=path
        ) from exc
    return path


def _summary(plan: DumpPlan, tr: Translator) -> Iterator[tuple[str, CellValue]]:
    """Filas de la hoja Resumen."""

    def label(key: str) -> str:
        return tr.t(f"dump.plan.summary.{key}")

    yield label("tables"), len(plan.tables)
    yield label("missing_target"), len(plan.missing_target)
    yield label("cycles"), len(plan.cycles)
    yield label("warnings"), len(plan.warnings)
    yield label("skipped_columns"), sum(len(table.skipped_columns) for table in plan.tables)
    yield label("required_columns"), sum(len(table.required_target_columns) for table in plan.tables)
    yield label("constraints_managed"), plan.constraints_managed


def _add_load_order(
    writer: SheetWriter, plan: DumpPlan, tr: Translator, source_rows: RowCounts | None, target_rows: RowCounts | None
) -> None:
    """Hoja «Orden de carga»: una fila por tabla, numerada desde 1 en el orden de ``plan.tables``."""
    warnings = Counter(warning.table for warning in plan.warnings)
    headers = [
        tr.t(f"dump.{key}")
        for key in ("plan.col.order", "col.source_table", "plan.col.target_table", "col.circular_fk")
    ]
    if source_rows is not None:
        headers.append(tr.t("dump.col.source_rows"))
    if target_rows is not None:
        headers.append(tr.t("dump.plan.col.target_rows"))
    headers += [
        tr.t(f"dump.plan.col.{key}")
        for key in ("skipped_columns", "required_columns", "outside_references", "warnings")
    ]
    no_target = tr.t("dump.plan.no_target")

    def rows() -> Iterator[list[CellValue]]:
        for order, table in enumerate(plan.tables, 1):
            row: list[CellValue] = [order, table.table_name, table.target_table or no_target, table.in_cycle]
            if source_rows is not None:
                row.append(source_rows.get(table.table_name))
            if target_rows is not None:
                row.append(target_rows.get(table.target_table) if table.target_table is not None else None)
            row += [
                len(table.skipped_columns),
                len(table.required_target_columns),
                ", ".join(table.outside_references),
                warnings[table.table_name],
            ]
            yield row

    writer.add_table(tr.t("dump.plan.sheet.load_order"), headers, rows(), fills={2: {no_target: "FFFCE4D6"}})


__all__: list[str] = ["RowCounts", "write_dump_plan_excel"]
