"""El volcado no cambia tablas ajenas ni vacía el origen (DP-1, DP-2, DP-3 y DP-5, 10.1.0)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.exc import DatabaseError

from util_bbdd.dump import DumpConfig, DumpOrchestrator, _same_server as same_server_module
from util_bbdd.dump._cleanup import TargetCleaner
from util_bbdd.dump._same_server import same_family, same_server
from util_bbdd.exceptions import DumpError
from util_bbdd.metadata.facts import ForeignKeyDeleteRule

pytestmark = pytest.mark.unit

PADRE = "CREATE TABLE padre (id INTEGER PRIMARY KEY)"


def _db(path: Path, *statements: str, foreign_keys: bool = False) -> Engine:
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    if foreign_keys:
        event.listen(engine, "connect", lambda raw, _record: raw.execute("PRAGMA foreign_keys = ON"))
    with engine.begin() as conn:
        for statement in statements:
            conn.execute(text(statement))
    return engine


def _dump(tmp_path: Path, source: Engine, target: Engine, **kw: Any) -> DumpOrchestrator:
    options: dict[str, Any] = {"truncate_target": True, **kw}
    return DumpOrchestrator(
        DumpConfig(source_engine=source, target_engine=target, output_dir=tmp_path / "out", **options)
    )


def _rows(engine: Engine, table: str) -> list[Any]:
    with engine.connect() as conn:
        return [tuple(row) for row in conn.execute(text(f"SELECT * FROM {table} ORDER BY 1"))]


def _child(rule: str) -> str:
    return f"CREATE TABLE hija (id INTEGER PRIMARY KEY, p INTEGER DEFAULT 9 REFERENCES padre(id) ON DELETE {rule})"


# ── DP-1: hijas que no se vuelcan ───────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("rule", ["CASCADE", "SET NULL", "SET DEFAULT"])
def test_a_child_left_out_is_not_changed(tmp_path: Path, rule: str) -> None:
    source = _db(tmp_path / "a.db", PADRE, "INSERT INTO padre VALUES (1)")
    target = _db(tmp_path / "b.db", PADRE, _child(rule), "INSERT INTO padre VALUES (8), (9)",
                 "INSERT INTO hija VALUES (1, 8)", foreign_keys=True)  # fmt: skip
    orchestrator = _dump(tmp_path, source, target, tables=["padre"])
    (warning,) = [w for w in orchestrator.plan().warnings if w.code == "TRUNCATE_OUTSIDE_CHILDREN"]
    assert "ni se carga" in warning.message
    (table,) = orchestrator.run().table_results
    assert table.status == "error" and f"hija (ON DELETE {rule})" in table.error_msg
    assert (_rows(target, "padre"), _rows(target, "hija")) == ([(8,), (9,)], [(1, 8)])


@pytest.mark.parametrize(
    ("child", "foreign_keys"),
    [
        ([_child("CASCADE")], True),  # sin filas que perder
        ([_child("CASCADE"), "INSERT INTO hija VALUES (1, 8)"], False),  # SQLite no hace cumplir las FK
        (["CREATE TABLE otra (id INTEGER PRIMARY KEY, p INTEGER REFERENCES otra(id) ON DELETE CASCADE)"], True),
    ],
)
def test_the_table_is_still_loaded_when_nothing_else_changes(
    tmp_path: Path, child: list[str], foreign_keys: bool
) -> None:
    source = _db(tmp_path / "a.db", PADRE, "INSERT INTO padre VALUES (1)")
    target = _db(tmp_path / "b.db", PADRE, *child, "INSERT INTO padre VALUES (8)", foreign_keys=foreign_keys)
    (table,) = _dump(tmp_path, source, target, tables=["padre"]).run().table_results
    assert table.status == "success" and _rows(target, "padre") == [(1,)]


def test_a_child_in_the_dump_does_not_block(tmp_path: Path) -> None:
    source = _db(tmp_path / "a.db", PADRE, _child("CASCADE"), "INSERT INTO padre VALUES (1)",
                 "INSERT INTO hija VALUES (5, 1)")  # fmt: skip
    target = _db(tmp_path / "b.db", PADRE, _child("CASCADE"), "INSERT INTO padre VALUES (8)",
                 "INSERT INTO hija VALUES (1, 8)", foreign_keys=True)  # fmt: skip
    result = _dump(tmp_path, source, target).run()
    assert {t.status for t in result.table_results} == {"success"}
    assert (_rows(target, "padre"), _rows(target, "hija")) == ([(1,)], [(5, 1)])


def test_a_child_that_could_not_be_emptied_protects_its_parent(tmp_path: Path) -> None:
    """La hija va en el volcado, pero no se pudo vaciar: el CASCADE del padre la habría borrado."""
    source = _db(tmp_path / "a.db", PADRE, _child("SET NULL"), "INSERT INTO padre VALUES (1)")
    target = _db(tmp_path / "b.db", PADRE, _child("SET NULL"), "INSERT INTO padre VALUES (8)",
                 "INSERT INTO hija VALUES (1, 8)",
                 "CREATE TRIGGER no BEFORE DELETE ON hija BEGIN SELECT RAISE(ABORT, 'prohibido'); END",
                 foreign_keys=True)  # fmt: skip
    result = _dump(tmp_path, source, target).run()
    assert {t.table_name: t.status for t in result.table_results} == {"padre": "error", "hija": "error"}
    assert (_rows(target, "padre"), _rows(target, "hija")) == ([(8,)], [(1, 8)])


CHAIN = (
    "CREATE TABLE hija (id INTEGER PRIMARY KEY, p INTEGER REFERENCES padre(id) ON DELETE CASCADE)",
    "CREATE TABLE zz_ajena (id INTEGER PRIMARY KEY, h INTEGER REFERENCES hija(id) ON DELETE CASCADE)",
    "INSERT INTO padre VALUES (8)",
    "INSERT INTO hija VALUES (5, 8)",
    "INSERT INTO zz_ajena VALUES (1, 5)",
)


def test_the_order_comes_from_the_target_keys(tmp_path: Path) -> None:
    """El origen no tiene las FK: el padre se vaciaba antes y arrastraba a la hija y a la ajena."""
    source = _db(tmp_path / "a.db", PADRE, "CREATE TABLE hija (id INTEGER PRIMARY KEY, p INTEGER)",
                 "INSERT INTO padre VALUES (1)")  # fmt: skip
    target = _db(tmp_path / "b.db", PADRE, *CHAIN, foreign_keys=True)
    result = _dump(tmp_path, source, target, tables=["padre", "hija"]).run()
    assert {t.table_name: t.status for t in result.table_results} == {"padre": "error", "hija": "error"}
    assert (_rows(target, "padre"), _rows(target, "hija"), _rows(target, "zz_ajena")) == ([(8,)], [(5, 8)], [(1, 5)])


def test_a_cycle_does_not_reach_a_table_left_out(tmp_path: Path) -> None:
    """``a`` ↔ ``b`` y una ajena que cuelga de ``b``: ninguna de las dos se puede vaciar."""
    cycle = (
        "CREATE TABLE a (id INTEGER PRIMARY KEY, x INTEGER REFERENCES b(id) ON DELETE CASCADE)",
        "CREATE TABLE b (id INTEGER PRIMARY KEY, x INTEGER REFERENCES a(id) ON DELETE SET NULL)",
    )
    source = _db(tmp_path / "a.db", *cycle)
    target = _db(tmp_path / "b.db", *cycle,
                 "CREATE TABLE ajena (id INTEGER PRIMARY KEY, x INTEGER REFERENCES b(id) ON DELETE CASCADE)",
                 "INSERT INTO a VALUES (1, NULL)", "INSERT INTO b VALUES (1, 1)", "UPDATE a SET x = 1",
                 "INSERT INTO ajena VALUES (1, 1)", foreign_keys=True)  # fmt: skip
    result = _dump(tmp_path, source, target, tables=["a", "b"]).run()
    assert {t.status for t in result.table_results} == {"error"}
    assert (_rows(target, "a"), _rows(target, "b"), _rows(target, "ajena")) == ([(1, 1)], [(1, 1)], [(1, 1)])


def _cleaner(
    monkeypatch: pytest.MonkeyPatch, rules: Callable[..., Any], message: str
) -> tuple[TargetCleaner, list[str]]:
    """``TargetCleaner`` sobre un Oracle simulado cuyo ``TRUNCATE`` falla con ``message``; y lo que ejecuta."""
    executed: list[str] = []

    def execute(statement: Any, *_args: Any) -> MagicMock:
        sql = str(statement)
        executed.append(sql)
        if sql.startswith("TRUNCATE"):
            raise DatabaseError(sql, {}, Exception(message))
        return MagicMock()

    engine = create_engine("sqlite://")
    config = MagicMock(target_schema=None)
    config.target_engine.dialect = MagicMock(identifier_preparer=engine.dialect.identifier_preparer)
    config.target_engine.dialect.name = "oracle"
    config.target_engine.connect.return_value.__enter__.return_value.execute.side_effect = execute
    monkeypatch.setattr("util_bbdd.dump._cleanup.facts.fk_delete_rules", rules)
    return TargetCleaner(config, MagicMock(), lambda: []), executed


def _unreadable(*_args: Any) -> Any:
    raise DatabaseError("SELECT", {}, Exception("ORA-00942"))


@pytest.mark.parametrize(
    ("rules", "message", "deleted"),
    [
        (lambda *_: [], "ORA-02266: unique/primary keys referenced", False),  # una hija que el usuario no ve
        (lambda *_: [], "ORA-01031: insufficient privileges", True),  # otro motivo: DELETE, como antes
        (_unreadable, "ORA-02266", False),
        (lambda *_: [ForeignKeyDeleteRule("X", "H", "T", "NO ACTION", True, False)], "ORA-02266", True),
        (
            lambda *_: [ForeignKeyDeleteRule("X", "H", "T", "CASCADE", False, False)],
            "ORA-02266",
            False,
        ),  # la rechaza otra, que no se ve
        (lambda *_: [ForeignKeyDeleteRule("X", "H", "T", "CASCADE", True, False)], "ORA-02266", False),
        (lambda *_: [ForeignKeyDeleteRule("X", "T", "T", "CASCADE", True, True)], "ORA-02266", False),
        (lambda *_: [ForeignKeyDeleteRule("X", "T", "T", "CASCADE", True, False)], "ORA-02266", False),
    ],
)
def test_delete_after_a_rejected_truncate(
    monkeypatch: pytest.MonkeyPatch, rules: Callable[..., Any], message: str, deleted: bool
) -> None:
    cleaner, executed = _cleaner(monkeypatch, rules, message)
    cleaner.clean(["t"], set())
    assert any(sql.startswith("DELETE") for sql in executed) is deleted
    assert ("t" in cleaner.errors) is not deleted


# ── DP-2 y DP-5: tablas pedidas ─────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("step", ["plan", "run"])
def test_a_table_missing_in_the_source_stops_the_dump(tmp_path: Path, step: str) -> None:
    source = _db(tmp_path / "a.db", PADRE)
    target = _db(tmp_path / "b.db", PADRE, "CREATE TABLE otra (id INTEGER)", "INSERT INTO otra VALUES (5)")
    with pytest.raises(DumpError) as info:
        getattr(_dump(tmp_path, source, target, tables=["padre", "otra", "nada"]), step)()
    assert info.value.code == "DUMP_SOURCE_TABLES_NOT_FOUND"
    assert info.value.params == {"tables": ["nada", "otra"]}
    assert _rows(target, "otra") == [(5,)]


def test_views_and_another_case_are_still_accepted(tmp_path: Path) -> None:
    source = _db(tmp_path / "a.db", PADRE, "CREATE VIEW vista AS SELECT id FROM padre", "INSERT INTO padre VALUES (1)")
    target = _db(tmp_path / "b.db", PADRE, "CREATE TABLE vista (id INTEGER)")
    result = _dump(tmp_path, source, target, tables=["PADRE", "vista"]).run()
    assert {t.status for t in result.table_results} == {"success"}
    assert (_rows(target, "padre"), _rows(target, "vista")) == ([(1,)], [(1,)])


def test_a_repeated_table_is_loaded_once(tmp_path: Path) -> None:
    source = _db(tmp_path / "a.db", "CREATE TABLE s (id INTEGER)", "INSERT INTO s VALUES (1), (2)")
    target = _db(tmp_path / "b.db", "CREATE TABLE s (id INTEGER)")
    result = _dump(tmp_path, source, target, tables=["s", "s"]).run()
    assert len(result.table_results) == 1 and _rows(target, "s") == [(1,), (2,)]


# ── DP-3: mysql y mariadb ───────────────────────────────────────────────────────────────────────────────────────


def test_mysql_and_mariadb_may_be_the_same_server(monkeypatch: pytest.MonkeyPatch) -> None:
    assert same_family("mysql", "mariadb") and same_family("mssql", "mssql")
    assert not same_family("mysql", "postgresql")
    source, target = MagicMock(), MagicMock()
    source.dialect.name, target.dialect.name = "mysql", "mariadb"
    monkeypatch.setitem(same_server_module._PROBES, "mysql", lambda *_: True)
    assert same_server(source, target) is True
