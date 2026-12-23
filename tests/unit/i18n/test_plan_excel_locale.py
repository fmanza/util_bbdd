"""Los Excel del plan de migración y de la vista previa del volcado en inglés no llevan texto en español (9.12.0).

El mensaje de los avisos de migración queda fuera: está en español en los dos idiomas y aquí va en inglés.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from _leftovers import spanish_hits, visible_text

from util_bbdd.dump import DumpPlan, DumpPlanTable, DumpPlanWarning, write_dump_plan_excel
from util_bbdd.migrate import MigrationPlan, MigrationWarning, write_plan_excel
from util_bbdd.migrate.emitters.mariadb import MariaDBDDLEmitter

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("empty", [True, False])
def test_migration_plan_in_english(tmp_path: Path, empty: bool) -> None:
    warnings = [] if empty else [MigrationWarning("t", None, "TYPE", "BIGINT", "check " + "x" * 40_000)]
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
