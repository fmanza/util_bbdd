"""Interpretación de las sentencias del plan: tipo, objeto y tabla, en los cinco destinos (10.0.0)."""

from __future__ import annotations

import pytest

from util_bbdd.migrate import (
    CanonicalColumn,
    CanonicalFK,
    CanonicalIndex,
    CanonicalTable,
    CanonicalView,
    MariaDBDDLEmitter,
    MigrationPlan,
    MySQLDDLEmitter,
    OracleDDLEmitter,
    PostgreSQLDDLEmitter,
    SQLServerDDLEmitter,
)
from util_bbdd.migrate._statements import FailureTracker, ParsedStatement, has_sql, parse_statement

EMITTERS = {
    "mariadb": MariaDBDDLEmitter("utf8mb4", "utf8mb4_bin"),
    "mysql": MySQLDDLEmitter("utf8mb4", "utf8mb4_bin"),
    "postgresql": PostgreSQLDDLEmitter("s"),
    "sqlserver": SQLServerDDLEmitter(),
    "oracle": OracleDDLEmitter(),
}
#: Nombres con las comillas de los tres dialectos, un punto y coma y una instrucción dentro.
ODD = 'T"A`B]C; DROP TABLE X'


def _column(name: str, *, auto_increment: bool = False, comment: str = "") -> CanonicalColumn:
    return CanonicalColumn(name, name, "INT", "INT", False, None, comment, 1, auto_increment=auto_increment)


def _table(name: str, *foreign_keys: CanonicalFK, **options: object) -> CanonicalTable:
    columns = [_column("ID", auto_increment=bool(options.get("auto"))), _column("REF", comment="nota")]
    index = CanonicalIndex(f"IX_{name}", f"IX_{name}", ["REF"], False)
    return CanonicalTable(name, name, "S", columns, ["ID"], [index], list(foreign_keys), "tabla", [])


def _fk(name: str, ref: str, *, external: bool = False) -> CanonicalFK:
    return CanonicalFK(name, name, ["REF"], ref, ["ID"], "", "", is_external=external)


def _plan(engine: str, tables: list[CanonicalTable], views: list[CanonicalView] | None = None) -> MigrationPlan:
    return MigrationPlan(tables, [], "S", "x", engine, EMITTERS[engine], views=views or [])


def _view(name: str, query: str) -> CanonicalView:
    return CanonicalView(name, name, "S", query, [], "", [])


@pytest.mark.parametrize("engine", EMITTERS)
def test_every_statement_goes_back_to_its_object(engine: str) -> None:
    plan = _plan(engine, [_table(ODD, _fk("FK;1", "FUERA", external=True), auto=True)], [_view("V'1", "SELECT 1 AS x")])
    name = ODD.upper() if engine == "oracle" else ODD

    parsed = [parse_statement(s) for s in plan.emit_statements() if has_sql(s)]

    assert ParsedStatement("table", name) in parsed
    assert ParsedStatement("view", "V'1") in parsed
    assert ParsedStatement("foreign_key", "FK;1", name) in parsed
    assert [p.table for p in parsed if p.kind == "index"] == [name]
    if engine == "oracle":
        assert [p.table for p in parsed if p.kind == "trigger"] == [name]
        assert len([p for p in parsed if p.kind == "sequence"]) == 1


def test_only_the_beginning_counts() -> None:
    view = "-- NOTE: CREATE TABLE `x` (\n\nCREATE OR REPLACE VIEW `v` AS\nSELECT 'CREATE TABLE `t` (' AS a"
    assert parse_statement(view) == ParsedStatement("view", "v")
    assert parse_statement('SET search_path = "s"').kind == "other"
    assert parse_statement("-- solo comentario").kind == "other"


def _positions(plan: MigrationPlan) -> tuple[FailureTracker, dict[ParsedStatement, int]]:
    statements = [s for s in plan.emit_statements() if has_sql(s)]
    return FailureTracker(plan, statements), {parse_statement(s): i for i, s in enumerate(statements, start=1)}


@pytest.mark.parametrize("engine", EMITTERS)
def test_failures_point_to_the_one_they_come_from(engine: str) -> None:
    plan = _plan(
        engine,
        [_table("A"), _table("B", _fk("FK_B", "A")), _table("C", _fk("FK_C", "FUERA", external=True)), _table("D")],
        [_view("V", "SELECT * FROM B"), _view("W", "SELECT * FROM D")],
    )
    tracker, at = _positions(plan)
    root = at[ParsedStatement("table", "A")]

    assert tracker.failed(root) is None
    assert tracker.failed(at[ParsedStatement("table", "B")]) == root  # B no se crea porque falta A
    assert tracker.failed(next(i for p, i in at.items() if p.kind == "index" and p.table == "A")) == root
    assert tracker.failed(at[ParsedStatement("foreign_key", "FK_C", "C")]) is None  # la tabla de fuera no es del plan
    assert tracker.failed(at[ParsedStatement("view", "V")]) == root  # por B, que venía de A
    assert tracker.failed(at[ParsedStatement("view", "W")]) is None


def test_a_table_does_not_blame_the_failure_of_an_unrelated_one() -> None:
    tracker, at = _positions(_plan("mariadb", [_table("A"), _table("B")]))
    assert tracker.failed(at[ParsedStatement("table", "A")]) is None
    assert tracker.failed(at[ParsedStatement("table", "B")]) is None
