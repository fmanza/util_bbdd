"""Excel de la comprobación del destino, de la ejecución y del deshacer (``write_target_excel``, 10.0.0)."""

from __future__ import annotations

from pathlib import Path

import openpyxl
import pytest

from util_bbdd.migrate import write_target_excel
from util_bbdd.migrate.ir.results import (
    ExecutionResult,
    KeptObject,
    LongKey,
    MissingReference,
    SkippedStatement,
    StatementFailure,
    TargetCheck,
    TargetConflict,
    TextSettings,
    UndoneObject,
    UndoResult,
)
from util_bbdd.migrate.views.validation import ObjectFailure, ViewValidationResult

pytestmark = pytest.mark.unit

CHECK_SHEETS = ["Conflictos", "Objetos rechazados", "Vistas", "Claves que no encajan", "Claves largas"]
RESULT_SHEETS = ["Sentencias con error", "Claves omitidas"]
REFERENCE = MissingReference("orders", "fk_o", ("a", "b"), "HR", "people", ("x", "y"), "column",
                             "La tabla 'people' del destino no tiene la columna y")  # fmt: skip


def _check(**extra: object) -> TargetCheck:
    values: dict[str, object] = {
        "schema": "shop",
        "conflicts": (TargetConflict("Orders", "table", "orders", "view"),),
        "views": (
            ViewValidationResult("v1", True, "transaction"),
            ViewValidationResult("v2", False, "syntax", "bad\n[SQL: SELECT secret]"),
            ViewValidationResult("v3", None, "none", "mysql: el DDL no es transaccional y sqlglot no está instalado"),
        ),
        "objects": (
            ObjectFailure("t: índice ix (c LONGTEXT)", "mysql no admite ese tipo en una clave ni en un índice"),
        ),
        "objects_method": "rules",
        "objects_complete": False,
        "missing_references": (REFERENCE,),
        "database": "shop",
        "text": TextSettings("utf8mb4", "utf8mb4_bin", "plan", "plan", True, True, "utf8mb4", None),
        "long_keys": (LongKey("t", "ix", ("c",), 4000, 3072, "rejected"),),
        **extra,
    }
    return TargetCheck(**values)  # type: ignore[arg-type]


def _result() -> ExecutionResult:
    failure = StatementFailure(
        2, "-- AVISO\nINSERT INTO t VALUES (1)\nsecret_line", "IntegrityError",
        "Duplicate entry 'secret@x' for key 'PRIMARY'\n[parameters: ('secret',)]", None, caused_by=1,
    )  # fmt: skip
    return ExecutionResult(
        ("a", "b", "c"), 1, (failure,), False, (1,), (SkippedStatement(3, "ALTER TABLE x", REFERENCE),)
    )


def _undo(**extra: object) -> UndoResult:
    kept = (
        KeptObject("table", "a", "has_rows", "tiene filas. Ha perdido su clave fk (apuntaba a b, ya borrada)"),
        KeptObject("table", "c", "error", "boom DETAIL: Key (id)=(secret) is not present"),
    )
    return UndoResult("shop", (UndoneObject("view", "v", "DROP VIEW v"),), kept, **extra)  # type: ignore[arg-type]


def _rows(path: Path) -> dict[str, list[list[object]]]:
    return {ws.title: [[c.value for c in row] for row in ws.iter_rows()] for ws in openpyxl.load_workbook(path)}


def test_check_sheets(tmp_path: Path) -> None:
    rows = _rows(write_target_excel(tmp_path / "new" / "d.xlsx", check=_check()))

    assert list(rows) == ["Resumen", *CHECK_SHEETS]
    summary = dict(rows["Resumen"][1:])  # type: ignore[arg-type]
    assert summary["Base de datos de destino"] == "shop"
    assert summary["Comprobación de tablas, índices y claves"] == "Parcial: quedan objetos sin comprobar"
    views = ("Vistas comprobadas", "Vistas rechazadas", "Vistas sin comprobar")
    assert [summary[label] for label in views] == [2, 1, 1]
    assert rows["Conflictos"][1] == ["Orders", "Tabla", "orders", "Vista"]
    assert [row[1] for row in rows["Vistas"][1:]] == ["Válida", "Rechazada", "Sin comprobar"]
    assert rows["Vistas"][2][3] == "bad"
    assert rows["Claves que no encajan"][1][:7] == [
        "orders",
        "fk_o",
        "a, b",
        "HR",
        "people",
        "x, y",
        "Falta la columna",
    ]
    assert rows["Claves largas"][1] == ["t", "ix", "c", 4000, 3072, "El servidor no la crea"]


def test_result_sheets(tmp_path: Path) -> None:
    rows = _rows(write_target_excel(tmp_path / "d.xlsx", result=_result()))

    assert list(rows) == ["Resumen", *RESULT_SHEETS]
    assert rows["Sentencias con error"][1] == [
        2, "INSERT INTO t VALUES (1)", "IntegrityError", "Duplicate entry '…' for key 'PRIMARY'", None, 1,
    ]  # fmt: skip
    assert rows["Claves omitidas"][1][:3] == [3, "orders", "fk_o"]


@pytest.mark.parametrize(("dry_run", "sheet"), [(False, "Objetos borrados"), (True, "Objetos que se borrarían")])
def test_undo_sheets(tmp_path: Path, dry_run: bool, sheet: str) -> None:
    rows = _rows(write_target_excel(tmp_path / "d.xlsx", undo=_undo(dry_run=dry_run)))

    assert list(rows) == ["Resumen", sheet, "Objetos que se quedan"]
    assert rows[sheet][1] == ["Vista", "v"]
    assert rows["Objetos que se quedan"][2] == ["Tabla", "c", "Error del motor", "boom"]


def test_all_together_without_row_values_nor_full_sql(tmp_path: Path) -> None:
    path = write_target_excel(tmp_path / "d.xlsx", check=_check(), result=_result(), undo=_undo())

    rows = _rows(path)
    assert list(rows) == ["Resumen", *CHECK_SHEETS, *RESULT_SHEETS, "Objetos borrados", "Objetos que se quedan"]
    assert len({row[0] for row in rows["Resumen"]}) == len(rows["Resumen"])
    assert "secret" not in str(rows)


def test_empty_results(tmp_path: Path) -> None:
    rows = _rows(
        write_target_excel(
            tmp_path / "d.xlsx", check=TargetCheck("s"), result=ExecutionResult(()), undo=UndoResult("s")
        )
    )

    summary = dict(rows["Resumen"][1:])  # type: ignore[arg-type]
    assert summary["Comprobación de tablas, índices y claves"] == "No se pidió"
    assert all(len(sheet) == 2 for title, sheet in rows.items() if title != "Resumen")


def test_hostile_and_long_text(tmp_path: Path) -> None:
    conflict = TargetConflict("=cmd|' /C calc'!A0", "table", "x" * 40_000, "table")
    path = write_target_excel(tmp_path / "d.xlsx", check=TargetCheck("=1+1", (conflict,)))

    sheet = openpyxl.load_workbook(path)["Conflictos"]
    assert sheet["A2"].data_type != "f"
    assert len(str(sheet["C2"].value)) <= 32_767


def test_needs_something_to_write(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="necesita"):
        write_target_excel(tmp_path / "d.xlsx")
    assert not (tmp_path / "d.xlsx").exists()


def test_unsupported_locale(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="fr"):
        write_target_excel(tmp_path / "d.xlsx", check=TargetCheck("s"), locale="fr")  # type: ignore[arg-type]
