"""``fingerprint()`` de ``DumpPlan`` y ``MigrationPlan`` (7.1.0, util_bbdd_web G66)."""

from __future__ import annotations

import dataclasses

from util_bbdd.dump import DumpPlan, DumpPlanTable
from util_bbdd.dump._models import DumpPlanWarning


def _plan(**changes: object) -> DumpPlan:
    base = DumpPlan(
        load_order=["a", "b"],
        cycles=[["c", "b"]],
        missing_target=["z"],
        tables=(
            DumpPlanTable("a", "A", 0),
            DumpPlanTable("b", "B", 1, in_cycle=True, skipped_columns=("x",)),
        ),
        warnings=(DumpPlanWarning("MISSING_TARGET", "texto", "z"),),
        constraints_managed=True,
    )
    return dataclasses.replace(base, **changes)  # type: ignore[arg-type]


def test_same_plan_same_fingerprint_and_hex_sha256() -> None:
    fingerprint = _plan().fingerprint()

    assert fingerprint == _plan().fingerprint()
    assert len(fingerprint) == 64 and int(fingerprint, 16) >= 0


def test_warnings_and_cycle_order_do_not_change_it() -> None:
    assert _plan(warnings=()).fingerprint() == _plan().fingerprint()
    assert _plan(cycles=[["b", "c"]]).fingerprint() == _plan().fingerprint()


def test_structure_changes_change_it() -> None:
    reference = _plan().fingerprint()
    changed_column = (DumpPlanTable("a", "A", 0), DumpPlanTable("b", "B", 1, in_cycle=True, skipped_columns=("y",)))
    swapped = (DumpPlanTable("a", "A", 1), DumpPlanTable("b", "B", 0, in_cycle=True, skipped_columns=("x",)))

    assert _plan(tables=changed_column).fingerprint() != reference
    assert _plan(tables=swapped).fingerprint() != reference
    assert _plan(constraints_managed=False).fingerprint() != reference
    assert _plan(missing_target=[]).fingerprint() != reference


def test_copied_columns_change_it_but_not_their_order() -> None:
    def tables(*columns: tuple[str, str]) -> tuple[DumpPlanTable, ...]:
        return (DumpPlanTable("a", "A", 0, columns=columns),)

    reference = _plan(tables=tables(("id", "id"), ("x", "x"))).fingerprint()

    assert _plan(tables=tables(("x", "x"), ("id", "id"))).fingerprint() == reference
    assert _plan(tables=tables(("id", "id"))).fingerprint() != reference
    assert _plan(tables=tables(("id", "id"), ("x", "X"))).fingerprint() != reference
    assert _plan(tables=tables(("id", "id"), ("x", "x"), ("y", "y"))).fingerprint() != reference


def test_migration_plan_fingerprint_is_statements_sha256() -> None:
    from util_bbdd.migrate.ir.models import MigrationPlan

    class _Plan:
        def statements_sha256(self) -> str:
            return "abc"

    assert MigrationPlan.fingerprint(_Plan()) == "abc"  # type: ignore[arg-type]
