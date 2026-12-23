"""Dorados de los Excel de comparación y de volcado, tomados con la 9.10.0 antes de añadirles nada.

Contenido, estilo, anchos y orden de cada hoja: lo que se añada a estos libros va detrás y no cambia lo que ya había. Los
filtros se comprueban aparte (no están en el dorado). Para regenerarlos a propósito, ``UPDATE_EXCEL_GOLDEN=1``.
"""

from __future__ import annotations

import json
import os

from pathlib import Path
from typing import Any

import openpyxl
import pytest

from openpyxl.worksheet.worksheet import Worksheet

from util_bbdd._core.i18n import Translator
from util_bbdd.comparar.models import (
    ColumnDiff,
    CommentDiff,
    ConstraintDiff,
    ForeignKeyDiff,
    IndexDiff,
    NotCompared,
    RoutineDiff,
    SchemaDiff,
    TableDiff,
    ViewDiff,
)
from util_bbdd.comparar.reporters import ExcelDiffReporter
from util_bbdd.dump._constraints import ConstraintResult
from util_bbdd.dump._models import DumpAuditSummary, IndexActionResult, PKSyncResult, TableDumpResult
from util_bbdd.dump.reporters import DumpReporter

pytestmark = pytest.mark.unit

GOLDEN = Path(__file__).parents[1] / "fixtures" / "excel_golden"


def full_diff() -> SchemaDiff:
    """Una diferencia de cada clase: salen todas las hojas."""
    return SchemaDiff(
        source_label="prod",
        target_label="staging",
        summary="=1+1",
        table_diffs=(
            TableDiff(
                table_name="users",
                status="modified",
                column_diffs=(
                    ColumnDiff("email", "type", "VARCHAR(100)", "VARCHAR(255)"),
                    ColumnDiff("name", "nullable", "NO", "YES"),
                ),
                index_diffs=(IndexDiff("idx_email", "users", "modified", "email", "email,name", True, False),),
                fk_diffs=(ForeignKeyDiff("fk_company", "users", "added", target_columns="company_id"),),
                comment_diffs=(
                    CommentDiff("users", "email", "=HYPERLINK(1)", "Mail"),
                    CommentDiff("users", None, "Users", ""),
                ),
                constraint_diffs=(ConstraintDiff("ck_age", "users", "CHECK", "modified", "age > 0", "age > 1"),),
            ),
            TableDiff(table_name="orders", status="added"),
            TableDiff(table_name="legacy", status="removed"),
        ),
        view_diffs=(ViewDiff("v_users", "modified", "SELECT 1", "SELECT 2"),),
        routine_diffs=(RoutineDiff("sp_clean", "PROCEDURE", "modified", "BEGIN SELECT 1; END", "BEGIN SELECT 2; END"),),
        not_compared=(NotCompared("ROUTINES_UNAVAILABLE"),),
    )


def comparison_workbook(output_dir: Path, locale: str) -> Path:
    return ExcelDiffReporter(translator=Translator(locale)).render(full_diff(), output_dir / "diff.xlsx")  # type: ignore[arg-type]


def dump_workbook(output_dir: Path, locale: str) -> Path:
    def result(name: str, status: str, position: int, skipped: list[str], error: str = "") -> TableDumpResult:
        return TableDumpResult(
            table_name=name,
            source_rows=100,
            target_rows_before=0,
            target_rows_after=90,
            status=status,  # type: ignore[arg-type]
            skipped_columns=skipped,
            load_order_position=position,
            error_msg=error,
        )

    return DumpReporter(output_dir, Translator(locale)).generate(  # type: ignore[arg-type]
        table_results=[
            result("users", "success", 0, ["legacy_code"]),
            result("orders", "error", 1, [], "=boom"),
            result("ghost", "missing_target", -1, []),
        ],
        missing_tables=["ghost"],
        constraint_results=[ConstraintResult("orders", "fk_users", "mssql", "failed", "bad row")],
        cycles=[["users", "orders"]],
        index_results=[IndexActionResult("users", "idx_email", "mssql", "rebuilt")],
        audit_summary=DumpAuditSummary(
            total_operaciones=2,
            total_filas=180,
            tiempo_total_seg=1.5,
            tiempo_promedio_seg=0.75,
            tablas_auditadas=2,
            tabla_mas_activa="users",
            audit_path=Path("audit.csv"),
            audited_rows=180,
        ),
        pk_sync_results=[PKSyncResult("users", "id", "mssql", 100, "synced")],
        constraint_reactivation_error="no permission",
        engine_readiness=[("Engine", None)],
        consistent_read="single",
    )


WORKBOOKS = {"comparar": comparison_workbook, "dump": dump_workbook}


def _sheet(ws: Worksheet) -> dict[str, Any]:
    cells = {}
    for row in ws.iter_rows():
        for cell in row:
            if cell.value is None and not cell.has_style:
                continue
            fill = cell.fill.fgColor.rgb if cell.fill.fill_type else None
            style = [
                cell.data_type,
                fill,
                cell.font.b,
                cell.font.i,
                cell.font.sz,
                cell.font.color and cell.font.color.rgb,
            ]
            align = [cell.alignment.horizontal, cell.alignment.vertical, cell.alignment.wrap_text]
            cells[cell.coordinate] = [cell.value, *map(_plain, style), *align]
    return {
        "title": ws.title,
        "freeze": ws.freeze_panes,
        "widths": {key: dim.width for key, dim in sorted(ws.column_dimensions.items())},
        "heights": {str(key): dim.height for key, dim in sorted(ws.row_dimensions.items()) if dim.height},
        "cells": cells,
    }


def _plain(value: object) -> object:
    """Los colores por tema de openpyxl no son texto: basta con que no cambien de clase."""
    return value if value is None or isinstance(value, (str, int, float, bool)) else type(value).__name__


def snapshot(path: Path) -> list[dict[str, Any]]:
    return json.loads(json.dumps([_sheet(ws) for ws in openpyxl.load_workbook(path).worksheets]))  # type: ignore[no-any-return]


#: Hojas añadidas después de tomar los dorados: siempre detrás de las que había.
ADDED = {"comparar": {"es": ["Comentarios"], "en": ["Comments"]}, "dump": {"es": [], "en": []}}

#: Rango del autofiltro por hoja, en el orden del libro; ``None`` en las de concepto y valor, notas o varios bloques.
FILTERS = {
    "comparar": [None, "A1:G4", "A1:F3", "A1:G2", "A1:G2", "A1:F2", "A1:D2", "A1:E2", None, "A1:D3"],
    # La primera: solo las tres tablas, no la línea de lectura consistente ni las constraints que van debajo.
    "dump": ["A1:L4", "A1:C2", "A1:E2", "A1:E2", None, "A1:F2", None, None],
}


@pytest.mark.parametrize("locale", ["es", "en"])
@pytest.mark.parametrize("kind", sorted(WORKBOOKS))
def test_existing_sheets_do_not_change(tmp_path: Path, kind: str, locale: str) -> None:
    golden = GOLDEN / f"{kind}_{locale}.json"
    current = snapshot(WORKBOOKS[kind](tmp_path, locale))
    if os.environ.get("UPDATE_EXCEL_GOLDEN"):
        golden.write_bytes((json.dumps(current, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    expected = json.loads(golden.read_text(encoding="utf-8"))
    assert current[: len(expected)] == expected
    assert [sheet["title"] for sheet in current[len(expected) :]] == ADDED[kind][locale]


@pytest.mark.parametrize("kind", sorted(WORKBOOKS))
def test_autofilter_covers_only_the_rows_of_the_table(tmp_path: Path, kind: str) -> None:
    sheets = openpyxl.load_workbook(WORKBOOKS[kind](tmp_path, "es")).worksheets
    assert [ws.auto_filter.ref for ws in sheets] == FILTERS[kind]


def test_sheets_without_rows_have_no_autofilter(tmp_path: Path) -> None:
    path = DumpReporter(tmp_path).generate(
        table_results=[], missing_tables=[], constraint_results=[], cycles=[], index_results=[], pk_sync_results=[]
    )
    assert {ws.auto_filter.ref for ws in openpyxl.load_workbook(path).worksheets} == {None}


def test_comments_sheet_shows_both_comments_as_text(tmp_path: Path) -> None:
    ws = openpyxl.load_workbook(comparison_workbook(tmp_path, "es"))["Comentarios"]
    assert [[cell.value for cell in row] for row in ws.iter_rows()] == [
        ["Objeto", "Columna", "Comentario origen", "Comentario destino"],
        ["users", "email", "=HYPERLINK(1)", "Mail"],
        ["users", "(tabla)", "Users", None],
    ]
    assert ws["C2"].data_type == "s"


def test_without_comment_differences_there_is_no_comments_sheet(tmp_path: Path) -> None:
    diff = SchemaDiff("a", "b", table_diffs=(TableDiff(table_name="t", status="added"),))
    path = ExcelDiffReporter().render(diff, tmp_path / "d.xlsx")
    assert "Comentarios" not in openpyxl.load_workbook(path).sheetnames
