"""Excel del plan de migración (``write_plan_excel``, 10.0.0)."""

from __future__ import annotations

from pathlib import Path

import openpyxl
import pytest

from util_bbdd import MigrationPlanner
from util_bbdd.metadata import TableFilter
from util_bbdd.migrate import MigrationPlan, write_plan_excel
from util_bbdd.migrate.emitters.mariadb import MariaDBDDLEmitter
from util_bbdd.migrate.ir.models import (
    CanonicalColumn,
    CanonicalFK,
    CanonicalRoutine,
    CanonicalTable,
    CanonicalView,
    MigrationWarning,
)

from ._snapshot_source import col, fake_manager, table

pytestmark = pytest.mark.unit

SHEETS_ES = ["Resumen", "Tablas", "Columnas", "Avisos", "Vistas", "Rutinas"]
SHEETS_EN = ["Summary", "Tables", "Columns", "Warnings", "Views", "Routines"]

Rows = dict[str, list[list[object]]]


def _column(name: str, source: str, target: str, **extra: object) -> CanonicalColumn:
    values: dict[str, object] = {"nullable": True, "default": None, "comment": "", "ordinal": 1, **extra}
    return CanonicalColumn(name=name, original_name=name.upper(), source_type=source, target_type=target, **values)  # type: ignore[arg-type]


def _plan(*, empty: bool = False, comment: str = "Clients") -> MigrationPlan:
    if empty:
        return MigrationPlan([], [], "SALES", "oracle", "mariadb", MariaDBDDLEmitter("utf8mb4", "utf8mb4_unicode_ci"))
    return MigrationPlan(
        tables=[
            CanonicalTable(
                name="clients",
                original_name="CLIENTS",
                schema="SALES",
                columns=[
                    _column("id", "NUMBER(10)", "BIGINT", nullable=False, auto_increment=True),
                    _column("rid", "ROWID", "", omit=True),
                    _column("name", "VARCHAR2(50)", "VARCHAR(50)", default="'-'", comment="=1+1"),
                ],
                primary_key=["id"],
                indexes=[],
                foreign_keys=[CanonicalFK("fk", "FK", ["id"], "people", ["id"], "", "")],
                comment=comment,
                warnings=[],
            )
        ],
        warnings=[
            MigrationWarning("CLIENTS", "RID", "TYPE", "", "no target type", "ERROR", "ROWID", code="COLUMN_OMITTED"),
            MigrationWarning("clients", "id", "TYPE", "BIGINT", "check", "WARNING", "NUMBER(10)", ("INT", "DECIMAL(10,0)")),
            MigrationWarning("V_CLIENTS", None, "VIEW", "VIEW", "rewritten", "INFO", code="VIEW_REWRITTEN"),
        ],
        source_schema="SALES",
        source_engine="oracle",
        target_engine="mariadb",
        emitter=MariaDBDDLEmitter("utf8mb4", "utf8mb4_unicode_ci"),
        views=[CanonicalView("v_clients", "V_CLIENTS", "SALES", "SELECT 1", [], "", [])],
        routines=[
            CanonicalRoutine("p_load", "P_LOAD", "SALES", "PROCEDURE", "BEGIN secret_body; END", "", "", []),
            CanonicalRoutine("p_x", "P_X", "SALES", "FUNCTION", "", "", "", [], True, "PKG"),
        ],
        table_filter=TableFilter.from_patterns(include="CLI*"),
        frontier=["PEOPLE"],
    )  # fmt: skip


def _rows(path: Path) -> Rows:
    return {ws.title: [[c.value for c in row] for row in ws.iter_rows()] for ws in openpyxl.load_workbook(path)}


def test_every_sheet_has_the_plan_contents(tmp_path: Path) -> None:
    path = write_plan_excel(_plan(), tmp_path / "new" / "plan.xlsx")
    rows = _rows(path)

    assert path == tmp_path / "new" / "plan.xlsx"
    assert list(rows) == SHEETS_ES
    assert dict(rows["Resumen"][1:]) == {  # type: ignore[arg-type]
        "Motor de origen": "oracle",
        "Motor de destino": "mariadb",
        "Schema de origen": "SALES",
        "Tablas": 1,
        "Columnas": 3,
        "Columnas omitidas": 1,
        "Vistas": 1,
        "Rutinas": 2,
        "Avisos ERROR": 1,
        "Avisos WARNING": 1,
        "Avisos INFO": 1,
        "Filtro: incluir": "CLI*",
        "Filtro: excluir": None,
        "Tablas fuera del plan unidas por clave foránea": "PEOPLE",
    }
    # Los avisos se cuentan con el nombre del origen o el del destino.
    assert rows["Tablas"][1:] == [["clients", "CLIENTS", 3, "id", 0, 1, 2, "Clients"]]
    assert rows["Columnas"][1:] == [
        ["clients", 1, "id", "ID", "NUMBER(10)", "BIGINT", "No", None, "Sí", "Sí", "No", None],
        ["clients", 2, "rid", "RID", "ROWID", None, "Sí", None, "No", "No", "Sí", None],
        ["clients", 3, "name", "NAME", "VARCHAR2(50)", "VARCHAR(50)", "Sí", "'-'", "No", "No", "No", "=1+1"],
    ]
    assert rows["Avisos"][1:] == [
        ["ERROR", "TYPE", "COLUMN_OMITTED", "CLIENTS", "RID", "ROWID", None, "no target type", None],
        ["WARNING", "TYPE", None, "clients", "id", "NUMBER(10)", "BIGINT", "check", "INT\nDECIMAL(10,0)"],
        ["INFO", "VIEW", "VIEW_REWRITTEN", "V_CLIENTS", None, None, "VIEW", "rewritten", None],
    ]
    assert rows["Vistas"][1:] == [["v_clients", "V_CLIENTS", 1, None]]
    assert rows["Rutinas"][1:] == [
        ["p_load", "P_LOAD", "PROCEDURE", None, "Sí", 0, None],
        ["p_x", "P_X", "FUNCTION", "PKG", "No", 0, None],
    ]


def test_tables_are_filtered_and_the_summary_is_not(tmp_path: Path) -> None:
    workbook = openpyxl.load_workbook(write_plan_excel(_plan(), tmp_path / "p.xlsx"))
    refs = [ws.auto_filter.ref for ws in workbook]
    assert refs == [None, "A1:H2", "A1:L4", "A1:I4", "A1:D2", "A1:G3"]
    assert workbook["Avisos"]["A2"].fill.fgColor.rgb == "FFFEE2E2"


def test_formulas_are_text_and_no_sql_is_included(tmp_path: Path) -> None:
    path = write_plan_excel(_plan(), tmp_path / "p.xlsx")
    cells = [c for ws in openpyxl.load_workbook(path) for row in ws.iter_rows() for c in row]
    assert not [c for c in cells if c.data_type == "f"]
    text = "\n".join(str(c.value) for c in cells)
    assert "secret_body" not in text and "SELECT 1" not in text


def test_long_comment_is_cut_with_a_notice(tmp_path: Path) -> None:
    rows = _rows(write_plan_excel(_plan(comment="x" * 40_000), tmp_path / "p.xlsx"))
    value = str(rows["Tablas"][1][7])
    assert len(value) == 32_767 and value.endswith("(texto cortado: no cabe en una celda de Excel)")


@pytest.mark.parametrize(("locale", "sheets", "empty"), [("es", SHEETS_ES, "Sin datos"), ("en", SHEETS_EN, "No data")])
def test_empty_plan_keeps_every_sheet(tmp_path: Path, locale: str, sheets: list[str], empty: str) -> None:
    rows = _rows(write_plan_excel(_plan(empty=True), tmp_path / "p.xlsx", locale=locale))  # type: ignore[arg-type]
    assert list(rows) == sheets
    assert [rows[name][1][0] for name in sheets[1:]] == [empty] * 5


def test_unsupported_locale_is_rejected_before_writing(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Idioma no soportado"):
        write_plan_excel(_plan(), tmp_path / "p.xlsx", locale="fr")  # type: ignore[arg-type]
    assert list(tmp_path.iterdir()) == []


def test_real_plan_matches_its_counters_and_is_not_modified(tmp_path: Path) -> None:
    source = fake_manager(
        "oracle", table("T1"), col("T1", "ID", 1, "NUMBER"), col("T1", "RID", 2, "ROWID"), col("T1", "DOC", 3, "CLOB")
    )
    plan = MigrationPlanner(source_engine="oracle", target_engine="postgresql").plan(source, "S")
    plan.emit_ddl()
    before = plan.to_dict()

    rows = _rows(write_plan_excel(plan, str(tmp_path / "p.xlsx")))

    assert plan.to_dict() == before
    summary = dict(rows["Resumen"][1:])  # type: ignore[arg-type]
    assert plan.warnings
    assert len(rows["Avisos"]) - 1 == len(plan.warnings)
    severities = [summary[f"Avisos {level}"] for level in ("ERROR", "WARNING", "INFO")]
    assert severities == [plan.error_count, plan.warning_count, plan.info_count]
    assert [row[2] for row in rows["Columnas"][1:]] == [c.name for c in plan.tables[0].columns]
