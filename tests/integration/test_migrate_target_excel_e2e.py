"""``write_target_excel`` con lo que devuelven los cinco motores reales (10.0.0).

Mismo plan y mismas bases ``zz_util_bbdd_migd*`` que ``test_migrate_target_failures_e2e.py``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import openpyxl
import pytest

from util_bbdd import SyncDatabaseManager
from util_bbdd.migrate import MigrationPlan, write_target_excel

from .test_migrate_target_failures_e2e import (
    base_url,
    manager,  # noqa: F401 - fixture
    plan,  # noqa: F401 - fixture
    target,  # noqa: F401 - fixture
)
from .test_migrate_undo_e2e import insert

pytestmark = pytest.mark.integration


def _rows(path: Path) -> dict[str, list[list[Any]]]:
    return {ws.title: [[c.value for c in row] for row in ws.iter_rows()] for ws in openpyxl.load_workbook(path)}


def test_check_execute_and_undo_of_a_real_server(
    target: str,  # noqa: F811
    plan: MigrationPlan,  # noqa: F811
    manager: SyncDatabaseManager,  # noqa: F811
    tmp_path: Path,
) -> None:
    check = plan.check_target(manager, validate_objects=True)
    result = plan.execute(manager, stop_on_error=False)
    undo = plan.undo(manager, result.applied_positions)

    rows = _rows(write_target_excel(tmp_path / "en.xlsx", check=check, result=result, undo=undo, locale="en"))

    summary = dict(rows["Summary"][1:])  # type: ignore[arg-type]
    assert summary["The target accepts the plan"] == "No"
    assert summary["Applied statements"] == result.applied
    assert [row[0] for row in rows["Unmatched foreign keys"][1:]] == ["ZZMIGD_SURVEY", "ZZMIGD_PUBLI"]
    assert all("does not exist in the target" in row[7] for row in rows["Unmatched foreign keys"][1:])
    failures = rows["Failed statements"][1:]
    assert [row[0] for row in failures] == [failure.position for failure in result.failures]
    assert all(row[1] and row[2] and row[3] for row in failures)
    assert len(rows["Dropped objects"]) - 1 == len(undo.undone) > 0
    assert str(base_url(target).password) not in str(rows)


def test_objects_that_stay_are_explained(
    target: str,  # noqa: F811
    plan: MigrationPlan,  # noqa: F811
    manager: SyncDatabaseManager,  # noqa: F811
    tmp_path: Path,
) -> None:
    result = plan.execute(manager, skip_missing_references=True)
    insert(target, "ZZMIGD_OTHER")
    undo = plan.undo(manager, result.applied_positions)

    rows = _rows(write_target_excel(tmp_path / "es.xlsx", result=result, undo=undo))

    assert len(rows["Claves omitidas"]) == 3
    assert ["Tabla", "ZZMIGD_OTHER", "Tiene filas", "tiene filas"] in rows["Objetos que se quedan"]
