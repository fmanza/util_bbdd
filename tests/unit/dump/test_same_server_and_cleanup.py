"""Volcado 9.6.0 con SQLite: misma tabla en los dos lados, nombres, vaciado, hijas de fuera y recuento.

La marca de «mismo servidor» de cada motor la cubre ``tests/integration/test_dump_same_server.py``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import OperationalError

from util_bbdd.dump import DumpConfig, DumpOrchestrator, TableDumpResult
from util_bbdd.dump._same_server import Location, same_server
from util_bbdd.exceptions import DumpError

pytestmark = pytest.mark.unit


def _db(path: Path, *statements: str) -> Engine:
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    with engine.begin() as conn:
        for statement in statements:
            conn.execute(text(statement))
    return engine


def _config(tmp_path: Path, source: Engine, target: Engine, **kw: Any) -> DumpConfig:
    return DumpConfig(source_engine=source, target_engine=target, output_dir=tmp_path / "out", **kw)


PADRE = "CREATE TABLE padre (id INTEGER PRIMARY KEY)"
HIJA = "CREATE TABLE hija (id INTEGER PRIMARY KEY, padre_id INTEGER REFERENCES padre(id))"


# ── D-1: mismo servidor y misma tabla ───────────────────────────────────────────────────────────────────────────


def test_same_server_with_sqlite_is_the_same_file(tmp_path: Path) -> None:
    one, again, other = _db(tmp_path / "a.db"), _db(tmp_path / "a.db"), _db(tmp_path / "b.db")
    assert same_server(one, one) and same_server(one, again)
    assert not same_server(one, other)
    assert not same_server(create_engine("sqlite://"), create_engine("sqlite://"))


def test_a_failing_probe_means_another_server() -> None:
    source, target = MagicMock(), MagicMock()
    source.dialect.name = target.dialect.name = "postgresql"
    source.begin.side_effect = OperationalError("x", {}, Exception("caído"))
    assert same_server(source, target) is False


@pytest.mark.parametrize("truncate", [True, False])
@pytest.mark.parametrize("step", ["plan", "run"])
def test_a_table_is_never_dumped_onto_itself(tmp_path: Path, truncate: bool, step: str) -> None:
    source = _db(tmp_path / "a.db", PADRE, "INSERT INTO padre VALUES (1), (2)")
    orchestrator = DumpOrchestrator(_config(tmp_path, source, _db(tmp_path / "a.db"), truncate_target=truncate))
    with pytest.raises(DumpError, match="misma tabla") as info:
        getattr(orchestrator, step)()
    assert info.value.code == "DUMP_SAME_SOURCE_AND_TARGET"
    with source.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM padre")).scalar() == 2


def test_location_names_and_compares_tables() -> None:
    engine = create_engine("sqlite://")
    assert Location("b", "s").qualified("t", engine) == "b.s.t"
    assert Location("b", None).qualified("t", engine) == "b.t"
    assert Location("B", "S", False).table_key("T") == Location("b", "s", False).table_key("t")
    assert Location(None, "s").table_key("T") != Location(None, "s").table_key("t")


# ── D-7: nombres ────────────────────────────────────────────────────────────────────────────────────────────────


def test_two_sources_for_one_target_are_rejected() -> None:
    with pytest.raises(DumpError) as info:
        DumpOrchestrator._check_target_collisions({"Foo": "foo", "foo": "foo", "bar": "bar"})
    assert info.value.code == "DUMP_TARGET_COLLISION"
    assert info.value.params == {"target": "foo", "tables": ["Foo", "foo"]}
    DumpOrchestrator._check_target_collisions({"Foo": "Foo", "foo": "foo"})


# ── D-3 y D-4: vaciado e hijas de fuera ─────────────────────────────────────────────────────────────────────────


def test_a_table_that_cannot_be_emptied_is_not_loaded(tmp_path: Path) -> None:
    source = _db(tmp_path / "a.db", PADRE, "CREATE TABLE otra (id INTEGER)", "INSERT INTO padre VALUES (1), (2)",
                 "INSERT INTO otra VALUES (5)")  # fmt: skip
    target = _db(tmp_path / "b.db", PADRE, "CREATE TABLE otra (id INTEGER)", "INSERT INTO padre VALUES (9)",
                 "CREATE TRIGGER no_borrar BEFORE DELETE ON padre BEGIN SELECT RAISE(ABORT, 'prohibido'); END")  # fmt: skip
    result = DumpOrchestrator(_config(tmp_path, source, target, truncate_target=True)).run()

    status = {r.table_name: (r.status, r.target_rows_after) for r in result.table_results}
    assert status == {"padre": ("error", 1), "otra": ("success", 1)}
    assert "No se pudo vaciar" in next(r.error_msg for r in result.table_results if r.table_name == "padre")
    with target.connect() as conn:
        assert conn.execute(text("SELECT id FROM padre")).scalars().all() == [9]


def test_the_plan_names_the_children_left_out(tmp_path: Path) -> None:
    source, target = _db(tmp_path / "a.db", PADRE, HIJA), _db(tmp_path / "b.db", PADRE, HIJA)

    def codes(**kw: Any) -> list[tuple[str, str | None]]:
        plan = DumpOrchestrator(_config(tmp_path, source, target, **kw)).plan()
        return [(w.code, w.table) for w in plan.warnings if w.code == "TRUNCATE_OUTSIDE_CHILDREN"]

    assert codes(tables=["padre"], truncate_target=True) == [("TRUNCATE_OUTSIDE_CHILDREN", "padre")]
    assert codes(tables=["padre"]) == []
    assert codes(tables=["padre", "hija"], truncate_target=True) == []


def test_postgresql_leaves_out_of_the_joint_truncate_only_the_blocked_chain() -> None:
    """Hija de fuera → b; b → a. ``a`` y ``b`` no pueden ir en el TRUNCATE conjunto, ``c`` y ``d`` sí."""
    orchestrator = DumpOrchestrator.__new__(DumpOrchestrator)
    edges = [("fuera", "b", True), ("b", "a", True), ("d", "c", True)]
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(DumpOrchestrator, "_target_fk_edges", lambda _self: edges)
        assert orchestrator._not_truncatable_together(["a", "b", "c", "d"]) == {"a", "b"}


# ── D-2: diferencia de filas ────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({}, 0),
        ({"target_rows_after": 11}, -1),
        ({"target_rows_after": 11, "rows_rejected": 1}, 0),
        ({"target_rows_after": 14}, 2),
        ({"status": "error"}, None),
        ({"source_rows": -1}, None),
        ({"source_rows_estimated": True}, None),
    ],
)
def test_row_difference(values: dict[str, Any], expected: int | None) -> None:
    base = {"table_name": "t", "source_rows": 10, "target_rows_before": 2, "target_rows_after": 12, "status": "success",
            "skipped_columns": [], "load_order_position": 1}  # fmt: skip
    assert TableDumpResult(**{**base, **values}).row_difference == expected
