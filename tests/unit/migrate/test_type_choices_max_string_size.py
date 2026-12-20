"""9.2.0 (L2): ``type_choices(oracle_max_string_size=)`` y las ``proposals`` de ``TYPE_CHOICE_AVAILABLE``.

``VARCHAR2(32767 CHAR)`` exige ``MAX_STRING_SIZE=EXTENDED``: con ``4000`` no se ofrece. ``None`` mantiene el catálogo
completo (como hasta 9.1.x) y con un destino que no es Oracle el argumento no cambia nada.
"""

from __future__ import annotations

from typing import Any

import pytest

from util_bbdd.exceptions import InvalidArgumentError
from util_bbdd.migrate import MigrationPlanner

from ._snapshot_source import col, fake_manager, pk, table

pytestmark = pytest.mark.unit

EXTENDED = "VARCHAR2(32767 CHAR)"


def _alternatives(source: str, target: str, **kw: Any) -> dict[str, tuple[str, ...]]:
    return {c.source_type: c.alternatives for c in MigrationPlanner.type_choices(source, target, **kw)}


@pytest.mark.parametrize("source", ["mariadb", "postgresql", "sqlserver"])
def test_standard_hides_extended_alternative(source: str) -> None:
    standard = _alternatives(source, "oracle", oracle_max_string_size=4000)
    assert standard
    assert all(EXTENDED not in alternatives for alternatives in standard.values())
    assert any("VARCHAR2(4000 CHAR)" in alternatives for alternatives in standard.values())


@pytest.mark.parametrize("value", [None, 32767])
def test_extended_or_unset_keeps_full_catalog(value: int | None) -> None:
    assert _alternatives("mariadb", "oracle", oracle_max_string_size=value) == _alternatives("mariadb", "oracle")
    assert any(EXTENDED in alternatives for alternatives in _alternatives("mariadb", "oracle").values())


def test_standard_keeps_other_choices_whole() -> None:
    full = MigrationPlanner.type_choices("mariadb", "oracle")
    standard = MigrationPlanner.type_choices("mariadb", "oracle", oracle_max_string_size=4000)
    assert [c.source_type for c in standard] == [c.source_type for c in full]
    for before, after in zip(full, standard, strict=True):
        if EXTENDED not in before.alternatives:
            assert after == before
        else:
            assert len(after.min_version) == len(after.value_adapters) == len(after.alternatives)


def test_non_oracle_target_ignores_the_argument() -> None:
    assert _alternatives("oracle", "postgresql", oracle_max_string_size=4000) == _alternatives("oracle", "postgresql")


def test_invalid_value() -> None:
    with pytest.raises(InvalidArgumentError) as info:
        MigrationPlanner.type_choices("mariadb", "oracle", oracle_max_string_size=8000)  # type: ignore[arg-type]
    assert info.value.code == "MIGRATE_ORACLE_MAX_STRING_SIZE_INVALID"


def _available_proposals(**planner_kw: Any) -> tuple[str, ...]:
    objects = [
        table("T"),
        col("T", "id", 1, "int", "int", nullable=False),
        pk("T", "id"),
        col("T", "txt", 2, "text", "text"),
    ]
    planner = MigrationPlanner("mariadb", "oracle", view_strategy="passthrough", **planner_kw)
    plan = planner.plan(fake_manager("mariadb", *objects), "S")
    column = next(c for c in plan.tables[0].columns if c.original_name == "txt")
    return next(w.proposals for w in column.warnings if w.code == "TYPE_CHOICE_AVAILABLE")


def test_plan_proposals_follow_max_string_size() -> None:
    assert EXTENDED not in _available_proposals()
    assert EXTENDED in _available_proposals(oracle_max_string_size=32767)


def test_extended_override_with_standard_still_rejected() -> None:
    with pytest.raises(InvalidArgumentError) as info:
        MigrationPlanner("mariadb", "oracle", type_overrides={"TEXT": EXTENDED})
    assert info.value.code == "MIGRATE_TYPE_OVERRIDE_NEEDS_EXTENDED"
