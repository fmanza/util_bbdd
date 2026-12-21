"""TY-13 B1 (9.1.0, L3.3b): elecciones de tipo con parámetros (``TINYINT(1)``, ``NVARCHAR(MAX)``).

La clave con parámetros de una columna gana a la de su tipo base: un ``tinyint(1)`` toma las alternativas de
``TINYINT(1)`` y un ``tinyint(4)``, las de ``TINYINT``.
"""

from __future__ import annotations

from typing import Any

import pytest

from util_bbdd.migrate import MigrationPlan, MigrationPlanner
from util_bbdd.migrate._compat.type_choices import choice_for, column_key

from ._snapshot_source import col, fake_manager, pk, table

pytestmark = pytest.mark.unit


def _flag(source: str, target: str, data_type: str, overrides: dict[str, str] | None = None, **kw: Any) -> str:
    """Tipo destino de la columna ``flag`` (``data_type`` del origen) con ``type_overrides``."""
    objects = [
        table("T"),
        col("T", "id", 1, "int", "int", nullable=False),
        pk("T", "id"),
        col("T", "flag", 2, data_type, data_type.split("(")[0], **kw),
    ]
    planner = MigrationPlanner(source, target, view_strategy="passthrough", type_overrides=overrides)
    plan: MigrationPlan = planner.plan(fake_manager(source, *objects), "S")
    return next(c.target_type for c in plan.tables[0].columns if c.original_name == "flag")


def test_column_key() -> None:
    assert column_key("TINYINT", display_width=1) == "TINYINT(1)"
    assert column_key("NVARCHAR", char_length=-1) == "NVARCHAR(MAX)"
    assert column_key("VARCHAR", char_length=20) is None


def test_specific_key_wins_over_the_base_type() -> None:
    specific = choice_for("mariadb", "sqlserver", "TINYINT", specific="TINYINT(1)")
    base = choice_for("mariadb", "sqlserver", "TINYINT", specific="TINYINT(4)")
    assert specific is not None and specific.source_type == "TINYINT(1)"
    assert base is not None and base.source_type == "TINYINT"


@pytest.mark.parametrize(
    ("target", "chosen", "expected"),
    [("postgresql", "BOOLEAN", "BOOLEAN"), ("sqlserver", "BIT", "BIT"), ("oracle", "NUMBER(1,0)", "NUMBER(1,0)")],
)
def test_tinyint1_override_only_changes_tinyint1_columns(target: str, chosen: str, expected: str) -> None:
    overrides = {"tinyint(1)": chosen}
    assert _flag("mariadb", target, "tinyint(1)", overrides) == expected
    assert _flag("mariadb", target, "tinyint(4)", overrides) != expected


def test_tinyint_override_does_not_reach_tinyint1() -> None:
    assert _flag("mariadb", "sqlserver", "tinyint(4)", {"TINYINT": "TINYINT"}) == "TINYINT"
    assert _flag("mariadb", "sqlserver", "tinyint(1)", {"TINYINT": "TINYINT"}) == "SMALLINT"


def test_oracle_boolean_needs_23() -> None:
    with pytest.raises(ValueError, match="23"):
        MigrationPlanner("mariadb", "oracle", type_overrides={"TINYINT(1)": "BOOLEAN"}, target_version="19")


def test_nvarchar_max_to_oracle_inline() -> None:
    overrides = {"NVARCHAR(MAX)": "VARCHAR2(4000 CHAR)"}
    assert _flag("sqlserver", "oracle", "nvarchar(max)", overrides, length=-1) == "VARCHAR2(4000 CHAR)"
    assert _flag("sqlserver", "oracle", "nvarchar(max)", length=-1) == "NCLOB"
