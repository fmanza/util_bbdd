"""Interruptor del motor de tipos (R-3 de TY-11, D-1): ``UTIL_BBDD_TYPE_ENGINE`` y ``V2_TARGETS``."""

from __future__ import annotations

import pytest

from util_bbdd.migrate._types import engine
from util_bbdd.migrate._types.engine import ENV_VAR, V2_TARGETS, TypeWriter, type_engine, type_writer
from util_bbdd.migrate._types.writers import WRITERS, ColumnType, WriterOptions
from util_bbdd.migrate.ir.models import CanonicalColumn, CanonicalTable
from util_bbdd.migrate.planner import MigrationPlanner

from .. import _gate

pytestmark = pytest.mark.unit

OPTIONS = WriterOptions(number_fallback="DOUBLE PRECISION", numeric_fallback="DECIMAL(38,10)")


@pytest.mark.parametrize(("value", "expected"), [(None, "v1"), ("", "v1"), ("v1", "v1"), (" V2 ", "v2"), ("v2", "v2")])
def test_type_engine(monkeypatch: pytest.MonkeyPatch, value: str | None, expected: str) -> None:
    if value is None:
        monkeypatch.delenv(ENV_VAR, raising=False)
    else:
        monkeypatch.setenv(ENV_VAR, value)
    assert type_engine() == expected


def test_invalid_value_fails_when_creating_the_planner(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_VAR, "v3")
    with pytest.raises(ValueError, match="UTIL_BBDD_TYPE_ENGINE='v3' no es válido"):
        MigrationPlanner(source_engine="oracle", target_engine="postgresql")


def test_every_v2_target_has_a_writer() -> None:
    assert {engine._FAMILY.get(t, t) for t in V2_TARGETS} <= set(WRITERS)


def test_type_writer_only_for_v2_targets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(engine, "V2_TARGETS", frozenset({"postgresql"}))
    assert type_writer("v1", "oracle", "postgresql", OPTIONS) is None
    writer = type_writer("v2", "oracle", "postgresql", OPTIONS)
    assert isinstance(writer, TypeWriter)
    assert writer.caps.engine == "postgresql"
    assert writer.source_engine == "oracle"
    for target in ("oracle", "mariadb", "mysql", "sqlserver"):
        assert type_writer("v2", "postgresql", target, OPTIONS) is None


@pytest.mark.parametrize(("source", "target"), [("mariadb", "mysql"), ("mysql", "mariadb")])
def test_mariadb_and_mysql_stay_in_v1(monkeypatch: pytest.MonkeyPatch, source: str, target: str) -> None:
    """Los transformers de paso entre MariaDB y MySQL copian el tipo completo: quedan fuera de TY-11."""
    monkeypatch.setattr(engine, "V2_TARGETS", frozenset({"mariadb", "mysql"}))
    assert type_writer("v2", source, target, OPTIONS) is None


def _plan_target_type(source: str, target: str) -> str:
    column = CanonicalColumn(
        "C", "C", {"oracle": "NUMBER", "postgresql": "INTEGER"}.get(source, "INT"), "", True, None, "", 1, precision=9
    )
    table = CanonicalTable(
        name="T",
        original_name="T",
        schema="S",
        columns=[column],
        primary_key=[],
        indexes=[],
        foreign_keys=[],
        comment="",
        warnings=[],
    )
    planner = MigrationPlanner(source_engine=source, target_engine=target)
    plan = _gate.plan_without_db(planner, "S", lambda: [table])
    return plan.tables[0].columns[0].target_type


def test_planner_uses_the_writer_only_with_v2(monkeypatch: pytest.MonkeyPatch) -> None:
    """El planificador pasa el escritor al transformer solo con v2 y un destino de ``V2_TARGETS``."""
    monkeypatch.setattr(engine, "V2_TARGETS", frozenset({"postgresql"}))
    monkeypatch.setitem(WRITERS, "postgresql", lambda *a, **k: ColumnType("ESCRITOR_V2"))
    monkeypatch.delenv(ENV_VAR, raising=False)
    assert _plan_target_type("sqlserver", "postgresql") == "INTEGER"
    monkeypatch.setenv(ENV_VAR, "v2")
    for source in ("oracle", "mariadb", "mysql", "sqlserver"):
        assert _plan_target_type(source, "postgresql") == "ESCRITOR_V2"
    assert _plan_target_type("postgresql", "sqlserver") == "INT"
