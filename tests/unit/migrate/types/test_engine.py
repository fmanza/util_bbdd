"""Motor de tipos (v2 de TY-11, el único desde R-5): ``type_writer``, ``V2_TARGETS`` y el escritor de cada plan.

``UTIL_BBDD_TYPE_ENGINE`` se retiró en R-5 (9.4.0): si sigue definida, el planificador la ignora con un aviso (D-1).
"""

from __future__ import annotations

import logging

import pytest

from util_bbdd.migrate._types import engine
from util_bbdd.migrate._types.engine import ENV_VAR, V2_TARGETS, TypeWriter, type_writer
from util_bbdd.migrate._types.writers import WRITERS, ColumnType, WriterOptions
from util_bbdd.migrate.ir.models import CanonicalColumn, CanonicalTable
from util_bbdd.migrate.planner import MigrationPlanner

from .. import _gate

pytestmark = pytest.mark.unit

OPTIONS = WriterOptions(number_fallback="DOUBLE PRECISION", numeric_fallback="DECIMAL(38,10)")


def _planner_warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    with caplog.at_level(logging.WARNING, logger="util_bbdd.migrate.planner"):
        MigrationPlanner(source_engine="oracle", target_engine="postgresql")
    return [r.getMessage() for r in caplog.records if r.name == "util_bbdd.migrate.planner"]


@pytest.mark.parametrize("value", ["v1", "v2", " V1 ", "v3", "cualquiera"])
def test_old_variable_is_ignored_with_a_warning(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, value: str
) -> None:
    """D-1 de R-5: con cualquier valor, el planificador se crea, usa v2 y avisa una vez de que la ignora."""
    monkeypatch.setenv(ENV_VAR, value)
    messages = _planner_warnings(caplog)
    assert sum(f"{ENV_VAR} se ignora" in m for m in messages) == 1
    assert _plan_target_type("oracle", "postgresql") == "INTEGER"


@pytest.mark.parametrize("value", [None, "", "  "])
def test_no_warning_without_the_variable(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, value: str | None
) -> None:
    if value is None:
        monkeypatch.delenv(ENV_VAR, raising=False)
    else:
        monkeypatch.setenv(ENV_VAR, value)
    assert not [m for m in _planner_warnings(caplog) if ENV_VAR in m]


def test_every_v2_target_has_a_writer() -> None:
    assert {engine._FAMILY.get(t, t) for t in V2_TARGETS} <= set(WRITERS)


def test_type_writer_only_for_v2_targets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(engine, "V2_TARGETS", frozenset({"postgresql"}))
    writer = type_writer("oracle", "postgresql", OPTIONS)
    assert isinstance(writer, TypeWriter)
    assert writer.caps.engine == "postgresql"
    assert writer.source_engine == "oracle"
    for target in ("oracle", "mariadb", "mysql", "sqlserver"):
        assert type_writer("postgresql", target, OPTIONS) is None


@pytest.mark.parametrize(("source", "target"), [("mariadb", "mysql"), ("mysql", "mariadb")])
def test_mariadb_and_mysql_copy_the_type(monkeypatch: pytest.MonkeyPatch, source: str, target: str) -> None:
    """Los transformers de paso entre MariaDB y MySQL copian el tipo completo: quedan fuera de TY-11."""
    monkeypatch.setattr(engine, "V2_TARGETS", frozenset({"mariadb", "mysql"}))
    assert type_writer(source, target, OPTIONS) is None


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


def test_planner_uses_the_writer(monkeypatch: pytest.MonkeyPatch) -> None:
    """El planificador pasa al transformer el escritor de su destino, también con la variable antigua definida."""
    monkeypatch.setitem(WRITERS, "postgresql", lambda *a, **k: ColumnType("ESCRITOR_V2"))
    monkeypatch.setenv(ENV_VAR, "v1")
    for source in ("oracle", "mariadb", "mysql", "sqlserver"):
        assert _plan_target_type(source, "postgresql") == "ESCRITOR_V2"
    assert _plan_target_type("postgresql", "sqlserver") == "INT"


@pytest.mark.parametrize(("source", "target"), [("mariadb", "mysql"), ("mysql", "mariadb")])
def test_mariadb_and_mysql_plans_copy_the_type(source: str, target: str) -> None:
    """Sin escritor (MariaDB ↔ MySQL) el transformer copia el tipo con su ``_transform_column``."""
    assert _plan_target_type(source, target) == "INT"
