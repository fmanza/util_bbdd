"""Los Excel de migración y de la vista previa del volcado en inglés no llevan texto en español (9.12.0)."""

from __future__ import annotations

from pathlib import Path

import pytest

from _leftovers import spanish_hits, visible_text

from util_bbdd.dump import DumpPlan, DumpPlanTable, DumpPlanWarning, write_dump_plan_excel
from util_bbdd.migrate import MigrationPlan, MigrationWarning, write_plan_excel, write_target_excel
from util_bbdd.migrate.emitters.mariadb import MariaDBDDLEmitter
from util_bbdd.migrate.ir.results import (
    ExecutionResult,
    KeptObject,
    LongKey,
    MissingReference,
    SkippedStatement,
    TargetCheck,
    TargetConflict,
    TextSettings,
    UndoneObject,
    UndoResult,
)
from util_bbdd.migrate.views.validation import ObjectFailure, ViewValidationResult

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("empty", [True, False])
def test_migration_plan_in_english(tmp_path: Path, empty: bool) -> None:
    warnings = (
        []
        if empty
        else [
            MigrationWarning("t", None, "TYPE", "BIGINT", "check " + "x" * 40_000),
            MigrationWarning("t", "c", "INDEX", "(índice normal)", "Índices que pierden sus columnas INCLUDE: ix (a)"),
            MigrationWarning("t", "c", "TYPE", "RAW(16)", "BIT mapeado a RAW(16)", proposals=("RAW(n) si n<=2000",)),
        ]
    )
    plan = MigrationPlan(
        [],
        warnings,
        "SALES",
        "oracle",
        "mariadb",
        MariaDBDDLEmitter("utf8mb4", "utf8mb4_unicode_ci"),
        frontier=["PEOPLE"],
    )

    assert spanish_hits(visible_text(write_plan_excel(plan, tmp_path / "p.xlsx", locale="en"))) == []


@pytest.mark.parametrize("empty", [True, False])
def test_dump_plan_in_english(tmp_path: Path, empty: bool) -> None:
    tables = () if empty else (DumpPlanTable("a", "A", 0, True, ("x",), ("y",)), DumpPlanTable("b", None, -1))
    warnings = (
        ()
        if empty
        else (
            DumpPlanWarning.from_catalog("CONSISTENT_READ_SERIALIZED", "consistent_read_serialized", engine="mysql"),
            DumpPlanWarning.from_catalog("MISSING_TARGET", "missing_target", "b"),
        )
    )
    plan = DumpPlan([t.table_name for t in tables], [], [], tables, warnings, True)

    path = write_dump_plan_excel(plan, tmp_path / "p.xlsx", locale="en", source_rows={"a": 1}, target_rows={"A": 1})

    text = visible_text(path)
    assert spanish_hits(text) == []
    assert empty or "tables are copied one at a time" in str(text)


@pytest.mark.parametrize("empty", [True, False])
def test_target_results_in_english(tmp_path: Path, empty: bool) -> None:
    check, result, undo = TargetCheck("s"), ExecutionResult(()), UndoResult("s", dry_run=True)
    if not empty:
        references = tuple(
            MissingReference("t", "fk", ("a",), "HR", "p", ("b",), reason, detail)
            for reason, detail in (
                (
                    "table",
                    "La tabla 'p' (en el origen, del schema 'HR') no existe en el destino o la conexión no la ve",
                ),
                ("column", "La tabla 'p' del destino no tiene la columna b"),
                ("type", "La columna a es INT y b es BIGINT"),
                ("collation", "La columna a tendrá la intercalación x y b tiene z"),
            )
        )
        too_many = "sin comprobar: el destino ha rechazado demasiados objetos anteriores"
        check = TargetCheck(
            "s",
            (TargetConflict("a", "table", "A", "view"),),
            (ViewValidationResult("v", None, "none", too_many), ViewValidationResult("w", True, "transaction")),
            (ObjectFailure("t: clave primaria (c TEXT)", "mysql no admite ese tipo en una clave ni en un índice"),),
            "rules",
            False,
            references,
            "db",
            TextSettings("utf8mb4", "utf8mb4_bin", "plan", "plan", True, True, "utf8mb4", None),
            tuple(LongKey("t", "ix", ("c",), 9, 8, effect) for effect in ("rejected", "truncated", "hash")),
        )
        result = ExecutionResult((), skipped=tuple(SkippedStatement(1, "ALTER", item) for item in references))
        kept = (
            KeptObject("table", "a", "changed", "ya no es la tabla que creó el plan: tiene de más x y le falta z"),
            KeptObject("table", "b", "has_rows", "tiene filas. Ha perdido su clave fk (apuntaba a c, ya borrada)"),
            KeptObject("table", "c", "referenced", "la referencia b, que no se borra"),
            KeptObject("view", "v", "missing", "ya no existe"),
            KeptObject("index", "ix", "table_not_created", "está en la tabla t, que no creó esta ejecución"),
            KeptObject("sequence", "s", "in_use", "la usa la tabla b, que no se borra"),
            KeptObject("routine", "CREATE PROCEDURE p", "unsupported", "las rutinas no se borran"),
            KeptObject("trigger", "tr", "error", "engine message"),
            KeptObject("foreign_key", "fk", "error", "engine message"),
        )
        undo = UndoResult("s", (UndoneObject("table", "x", "DROP TABLE x"),), kept)

    path = write_target_excel(tmp_path / "d.xlsx", check=check, result=result, undo=undo, locale="en")

    text = visible_text(path)
    assert spanish_hits(text) == []
    assert not any(word in str(text) for word in (" que ", " no se ", " del ", "tiene", "clave"))
