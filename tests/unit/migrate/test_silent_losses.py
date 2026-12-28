"""Pérdidas que el plan no avisaba o que el DDL introducía (11.1.0): FK, hora actual, precisión escrita y cifras."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from util_bbdd.migrate import MigrationPlan, MigrationPlanner
from util_bbdd.migrate._warning_texts import translate

from ._snapshot_source import col, fake_manager, fk, pk, table

pytestmark = pytest.mark.unit


def _plan(source: str, target: str, *objects: Any, **options: Any) -> MigrationPlan:
    return MigrationPlanner(source_engine=source, target_engine=target, **options).plan(
        fake_manager(source, *objects), "s"
    )


def _column(plan: MigrationPlan, name: str = "c") -> Any:
    return next(c for t in plan.tables for c in t.columns if c.original_name.lower() == name)


def _codes(plan: MigrationPlan, code: str) -> list[Any]:
    return [w for w in plan.warnings if w.code == code]


# ── MA-9: ON DELETE sin equivalente en Oracle ───────────────────────────────────


@pytest.mark.parametrize("source", ["postgresql", "sqlserver", "mariadb"])
@pytest.mark.parametrize(
    ("action", "warned"),
    [("SET DEFAULT", True), ("CASCADE", False), ("SET NULL", False), ("NO ACTION", False), ("RESTRICT", False)],
)
def test_on_delete_that_oracle_does_not_have(source: str, action: str, warned: bool) -> None:
    objects = [
        *(table("p"), col("p", "id", 1, "int", nullable=False), pk("p", "id")),
        *(table("h"), col("h", "p_id", 1, "int")),
        replace(fk("h", "fk_h", ("p_id",), "p", ("id",)), on_delete=action),
    ]
    plan = _plan(source, "oracle", *objects)

    warnings = _codes(plan, "FK_ON_DELETE_IGNORED")
    assert [w.severity for w in warnings] == (["WARNING"] if warned else [])
    assert "SET DEFAULT" not in plan.emit_ddl()
    if warned:
        assert translate(warnings[0].message, "en").startswith(
            f"FK '{warnings[0].message.split(chr(39))[1]}': ON DELETE"
        )
    assert not _codes(
        _plan(source, "sqlserver" if source != "sqlserver" else "postgresql", *objects), "FK_ON_DELETE_IGNORED"
    )


# ── MA-8: hora actual en una columna TIME hacia Oracle ─────────────────────────────


@pytest.mark.parametrize(
    ("source", "data_type", "default", "expected"),
    [
        ("postgresql", "time without time zone", "now()", "TO_CHAR(SYSTIMESTAMP, 'HH24:MI:SS.FF6')"),
        ("postgresql", "time with time zone", "now()", "TO_CHAR(SYSTIMESTAMP, 'HH24:MI:SS.FF6TZH:TZM')"),
        ("sqlserver", "time", "(getdate())", "TO_CHAR(SYSTIMESTAMP, 'HH24:MI:SS.FF6')"),
        ("sqlserver", "time", "(sysutcdatetime())", "TO_CHAR(SYS_EXTRACT_UTC(SYSTIMESTAMP), 'HH24:MI:SS.FF6')"),
        ("mysql", "time", "CURRENT_TIMESTAMP", "TO_CHAR(SYSTIMESTAMP, 'HH24:MI:SS')"),
        ("mariadb", "time", "curtime()", "TO_CHAR(SYSTIMESTAMP, 'HH24:MI:SS')"),
        ("mariadb", "time(3)", "curtime(3)", "TO_CHAR(SYSTIMESTAMP, 'HH24:MI:SS.FF3')"),
        ("mariadb", "time", "'10:00:00'", "'10:00:00'"),
        ("postgresql", "timestamp without time zone", "now()", "SYSDATE"),
    ],
)
def test_current_time_default_of_a_time_column(source: str, data_type: str, default: str, expected: str) -> None:
    plan = _plan(source, "oracle", table("t"), col("t", "c", 1, data_type, default=default))

    assert f"DEFAULT {expected}" in plan.emit_ddl()


def test_current_time_default_of_an_interval() -> None:
    """``DEFAULT SYSDATE`` en un ``INTERVAL`` no dejaba crear la tabla."""
    options = {"type_overrides": {"TIME": "INTERVAL DAY TO SECOND"}}
    plan = _plan("sqlserver", "oracle", table("t"), col("t", "c", 1, "time", default="(getdate())"), **options)

    assert "DEFAULT CAST(SYSTIMESTAMP AS TIMESTAMP) - TRUNC(SYSTIMESTAMP)" in plan.emit_ddl()


# ── MB-15: precisión escrita en el tipo elegido ─────────────────────────────────


@pytest.mark.parametrize("target", ["mysql", "mariadb"])
@pytest.mark.parametrize(
    ("chosen", "expected"),
    [
        ("DATETIME(6)", "DATETIME(6)"),
        ("DATETIME(3)", "DATETIME(3)"),
        ("DATETIME(0)", "DATETIME"),
        ("datetime", "DATETIME(4)"),  # la de la columna, como sin elegir
        ("TIMESTAMP(2)", "TIMESTAMP(2)"),
        ("TIMESTAMP", "TIMESTAMP(4)"),
        ("DATETIME(9)", "DATETIME(6)"),
    ],
)
def test_written_precision_is_kept(target: str, chosen: str, expected: str) -> None:
    source_type = "TIMESTAMP(4) WITH LOCAL TIME ZONE"
    objects = (table("T"), col("T", "C", 1, source_type, "TIMESTAMP(4) WITH LOCAL TIME ZONE"))

    assert _column(_plan("oracle", target, *objects)).target_type == "DATETIME(4)"
    for options in (
        {"type_overrides": {"TIMESTAMP WITH LOCAL TIME ZONE": chosen}},
        {"column_overrides": {"T.C": chosen}},
    ):
        assert _column(_plan("oracle", target, *objects, **options)).target_type == expected


# ── MB-17: menos cifras en el destino ────────────────────────────────────────────


@pytest.mark.parametrize(
    ("source", "target", "data_type", "expected"),
    [
        ("oracle", "mysql", "TIMESTAMP(9)", "TIMESTAMP(9) → DATETIME(6)"),
        ("oracle", "postgresql", "TIMESTAMP(9)", "TIMESTAMP(9) → TIMESTAMP(6)"),
        ("oracle", "sqlserver", "TIMESTAMP(9)", "TIMESTAMP(9) → DATETIME2(7)"),
        ("oracle", "postgresql", "TIMESTAMP(6)", None),
        ("sqlserver", "mariadb", "time(7)", "TIME(7) → TIME(6)"),
        ("sqlserver", "postgresql", "time(3)", None),
        ("sqlserver", "postgresql", "datetime2(7)", None),  # ya lo dice su aviso de tipo
        ("sqlserver", "oracle", "datetime2(7)", None),
        ("mariadb", "postgresql", "datetime(6)", None),
    ],
)
def test_fewer_fractions_are_reported(source: str, target: str, data_type: str, expected: str | None) -> None:
    plan = _plan(source, target, table("t"), col("t", "c", 1, data_type))

    assert _reduced(plan) == ([] if expected is None else [f"c ({expected})"])


@pytest.mark.parametrize(
    ("target", "expected"), [("mysql", "DOUBLE"), ("postgresql", "DOUBLE PRECISION"), ("sqlserver", "FLOAT")]
)
@pytest.mark.parametrize(("bits", "warned"), [(126, True), (54, True), (53, False), (24, False)])
def test_oracle_float_wider_than_a_double_is_reported(target: str, expected: str, bits: int, warned: bool) -> None:
    plan = _plan("oracle", target, table("T"), col("T", "C", 1, "FLOAT", precision=bits))

    assert _reduced(plan) == ([f"c (FLOAT({bits}) → {expected})"] if warned else [])
    for warning in _codes(plan, "PRECISION_REDUCED"):
        assert translate(warning.message, "en").startswith("Columns that keep fewer digits")


def _reduced(plan: MigrationPlan) -> list[str]:
    return [item.replace("C (", "c (") for w in _codes(plan, "PRECISION_REDUCED") for item in w.proposals]
