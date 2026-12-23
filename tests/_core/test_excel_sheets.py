"""Escritor común de hojas de Excel (``_core/excel_sheets.py``, 10.0.0)."""

from __future__ import annotations

from pathlib import Path

import openpyxl
import pytest

from openpyxl.worksheet.worksheet import Worksheet

from util_bbdd._core.excel_sheets import EXCEL_CELL_LIMIT, CellValue, SheetWriter, fit_cell, new_workbook
from util_bbdd._core.i18n import Translator

pytestmark = pytest.mark.unit


def _table(tmp_path: Path, rows: list[list[CellValue]], *, locale: str = "es", autofilter: bool = True) -> Worksheet:
    workbook = new_workbook()
    SheetWriter(workbook, Translator(locale)).add_table(  # type: ignore[arg-type]
        "Datos", ["A", "B"], rows, fills={0: {"ERROR": "FFFEE2E2"}}, wrap={1}, autofilter=autofilter
    )
    path = tmp_path / "t.xlsx"
    workbook.save(path)
    return openpyxl.load_workbook(path)["Datos"]


def _values(ws: Worksheet) -> list[list[object]]:
    return [[cell.value for cell in row] for row in ws.iter_rows()]


def test_header_is_frozen_and_filtered(tmp_path: Path) -> None:
    ws = _table(tmp_path, [["ERROR", 3], ["x", None]])

    assert _values(ws) == [["A", "B"], ["ERROR", 3], ["x", None]]
    assert (ws.freeze_panes, ws.auto_filter.ref) == ("A2", "A1:B3")
    assert ws["A2"].fill.fgColor.rgb == "FFFEE2E2"
    assert ws["A3"].fill.fill_type is None
    assert ws["B2"].alignment.wrap_text and not ws["A2"].alignment.wrap_text


def test_filter_can_be_left_out(tmp_path: Path) -> None:
    assert _table(tmp_path, [["x", 1]], autofilter=False).auto_filter.ref is None


@pytest.mark.parametrize(("locale", "texts"), [("es", ["Sin datos", "Sí", "No"]), ("en", ["No data", "Yes", "No"])])
def test_own_texts_follow_the_locale(tmp_path: Path, locale: str, texts: list[str]) -> None:
    empty = _table(tmp_path, [], locale=locale)
    assert empty["A2"].value == texts[0]
    assert empty.auto_filter.ref is None
    assert _values(_table(tmp_path, [[True, False]], locale=locale))[1] == texts[1:]


@pytest.mark.parametrize("prefix", ["=", "+", "-", "@"])
def test_formula_prefixes_are_stored_as_text(tmp_path: Path, prefix: str) -> None:
    cell = _table(tmp_path, [[f"{prefix}1+1", None]])["A2"]
    assert (cell.data_type, cell.value) == ("s", f"{prefix}1+1")


def test_control_characters_are_removed(tmp_path: Path) -> None:
    assert _table(tmp_path, [["a\x00b", None]])["A2"].value == "ab"


def test_widths_have_a_minimum_and_a_maximum(tmp_path: Path) -> None:
    ws = _table(tmp_path, [["x", "y" * 500]])
    assert (ws.column_dimensions["A"].width, ws.column_dimensions["B"].width) == (10, 60)


@pytest.mark.parametrize("char", ["a", "ñ", "😀"])
def test_long_text_is_cut_with_a_notice(tmp_path: Path, char: str) -> None:
    value = str(_table(tmp_path, [[char * 40_000, None]])["A2"].value)
    assert value.endswith("(texto cortado: no cabe en una celda de Excel)")
    assert value.startswith(char * 10)
    # Unidades UTF-16, la medida más estricta: un emoji ocupa dos.
    assert EXCEL_CELL_LIMIT - 1 <= len(value.encode("utf-16-le")) // 2 <= EXCEL_CELL_LIMIT


def test_text_at_the_limit_is_not_cut() -> None:
    assert fit_cell("a" * EXCEL_CELL_LIMIT, "!") == "a" * EXCEL_CELL_LIMIT
    assert fit_cell("a" * (EXCEL_CELL_LIMIT + 1), "!") == "a" * (EXCEL_CELL_LIMIT - 1) + "!"
