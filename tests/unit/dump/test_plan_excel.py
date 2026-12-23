"""Excel de la vista previa del volcado (``write_dump_plan_excel``, 10.0.0)."""

from __future__ import annotations

from pathlib import Path

import openpyxl
import pytest
import sqlalchemy as sa

from util_bbdd.dump import (
    DumpConfig,
    DumpOrchestrator,
    DumpPlan,
    DumpPlanTable,
    DumpPlanWarning,
    DumpReportError,
    write_dump_plan_excel,
)

pytestmark = pytest.mark.unit

SHEETS_ES = ["Resumen", "Orden de carga", "Avisos", "Columnas sin correspondencia"]
SHEETS_EN = ["Summary", "Load order", "Warnings", "Unmatched columns"]


def _plan(message: str = "one table at a time") -> DumpPlan:
    return DumpPlan(
        load_order=["users", "orders", "ghost"],
        cycles=[["users", "orders"]],
        missing_target=["ghost"],
        tables=(
            DumpPlanTable("users", "USERS", 0, True, ("legacy", "=cmd"), ("email",), ("countries", "cities")),
            DumpPlanTable("orders", "ORDERS", 1, True),
            DumpPlanTable("ghost", None, -1),
        ),
        warnings=(
            DumpPlanWarning("SKIPPED_COLUMNS", "legacy", "users"),
            DumpPlanWarning("MISSING_TARGET", "no table", "ghost"),
            DumpPlanWarning("CONSISTENT_READ_SERIALIZED", message),
            DumpPlanWarning("CONSISTENT_READ_NON_TRANSACTIONAL", "MyISAM", "orders"),
        ),
        constraints_managed=True,
    )


def _rows(path: Path) -> dict[str, list[list[object]]]:
    return {ws.title: [[c.value for c in row] for row in ws.iter_rows()] for ws in openpyxl.load_workbook(path)}


def test_every_sheet_has_the_plan_contents(tmp_path: Path) -> None:
    rows = _rows(write_dump_plan_excel(_plan(), tmp_path / "new" / "preview.xlsx"))

    assert list(rows) == SHEETS_ES
    assert rows["Resumen"][1:] == [
        ["Tablas", 3],
        ["Tablas que no existen en el destino", 1],
        ["Grupos de tablas con FK circular", 1],
        ["Avisos", 4],
        ["Columnas que no se copian", 2],
        ["Columnas obligatorias sin origen", 1],
        ["Se desactivan las constraints durante la carga", "Sí"],
    ]
    assert rows["Orden de carga"][1:] == [
        [1, "users", "USERS", "Sí", 2, 1, "countries, cities", 1],
        [2, "orders", "ORDERS", "Sí", 0, 0, None, 1],
        [3, "ghost", "No existe: no se carga", "No", 0, 0, None, 1],
    ]
    assert [row[:2] for row in rows["Avisos"][1:]] == [
        ["SKIPPED_COLUMNS", "users"],
        ["MISSING_TARGET", "ghost"],
        ["CONSISTENT_READ_SERIALIZED", None],
        ["CONSISTENT_READ_NON_TRANSACTIONAL", "orders"],
    ]
    skipped = "No se copia: el destino no la tiene"
    required = "Obligatoria en el destino y el origen no la tiene: la carga fallará"
    assert rows["Columnas sin correspondencia"][1:] == [
        ["users", "legacy", skipped],
        ["users", "=cmd", skipped],
        ["users", "email", required],
    ]


def test_row_counts_are_optional(tmp_path: Path) -> None:
    path = write_dump_plan_excel(
        _plan(), tmp_path / "p.xlsx", source_rows={"users": 10, "orders": 0, "ghost": 5}, target_rows={"USERS": 7}
    )
    rows = _rows(path)["Orden de carga"]
    assert rows[0][4:6] == ["Filas Origen", "Filas Destino"]
    assert [row[4:6] for row in rows[1:]] == [[10, 7], [0, None], [5, None]]
    only_source = _rows(write_dump_plan_excel(_plan(), tmp_path / "s.xlsx", source_rows={}))["Orden de carga"]
    assert "Filas Origen" in only_source[0] and "Filas Destino" not in only_source[0]


def test_filters_and_formulas(tmp_path: Path) -> None:
    workbook = openpyxl.load_workbook(write_dump_plan_excel(_plan("=1+1"), tmp_path / "p.xlsx"))
    assert [ws.auto_filter.ref for ws in workbook] == [None, "A1:H4", "A1:C5", "A1:C4"]
    assert not [c for ws in workbook for row in ws.iter_rows() for c in row if c.data_type == "f"]


def test_long_message_is_cut_with_a_notice(tmp_path: Path) -> None:
    value = str(_rows(write_dump_plan_excel(_plan("x" * 40_000), tmp_path / "p.xlsx"))["Avisos"][3][2])
    assert len(value) == 32_767 and value.endswith("(texto cortado: no cabe en una celda de Excel)")


@pytest.mark.parametrize(("locale", "sheets", "empty"), [("es", SHEETS_ES, "Sin datos"), ("en", SHEETS_EN, "No data")])
def test_empty_plan_keeps_every_sheet(tmp_path: Path, locale: str, sheets: list[str], empty: str) -> None:
    rows = _rows(write_dump_plan_excel(DumpPlan([], [], [], (), (), False), tmp_path / "p.xlsx", locale=locale))  # type: ignore[arg-type]
    assert list(rows) == sheets
    assert [rows[name][1][0] for name in sheets[1:]] == [empty] * 3


def test_unsupported_locale_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Idioma no soportado"):
        write_dump_plan_excel(_plan(), tmp_path / "p.xlsx", locale="fr")  # type: ignore[arg-type]


def test_write_failure_is_a_dump_report_error_with_the_path(tmp_path: Path) -> None:
    folder = tmp_path / "taken.xlsx"
    folder.mkdir()
    with pytest.raises(DumpReportError) as caught:
        write_dump_plan_excel(_plan(), folder)
    assert caught.value.output_path == folder


def test_real_sqlite_plan(tmp_path: Path) -> None:
    engines = []
    for name, ddl in (
        ("src", "CREATE TABLE a (id INTEGER PRIMARY KEY, old TEXT); CREATE TABLE b (id INTEGER PRIMARY KEY);"),
        ("dst", "CREATE TABLE a (id INTEGER PRIMARY KEY, must TEXT NOT NULL);"),
    ):
        engine = sa.create_engine(f"sqlite:///{tmp_path / name}.db")
        raw = engine.raw_connection()
        raw.executescript(ddl)  # type: ignore[attr-defined]
        raw.close()
        engines.append(engine)
    config = DumpConfig(
        source_engine=engines[0], target_engine=engines[1], read_consistency="snapshot", max_parallel_tables=2
    )
    plan = DumpOrchestrator(config).plan()

    rows = _rows(write_dump_plan_excel(plan, str(tmp_path / "p.xlsx")))

    codes = [row[0] for row in rows["Avisos"][1:]]
    assert codes == [w.code for w in plan.warnings]
    assert "CONSISTENT_READ_SERIALIZED" in codes
    assert [row[1] for row in rows["Orden de carga"][1:]] == [t.table_name for t in plan.tables]
    assert {row[1] for row in rows["Columnas sin correspondencia"][1:]} == {"old", "must"}
