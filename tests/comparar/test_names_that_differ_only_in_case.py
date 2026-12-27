"""Nombres que solo difieren en mayúsculas y orden de las vistas en el script (10.8.0)."""

from __future__ import annotations

import json

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from sqlalchemy import Engine, Integer, Text, create_engine, inspect

from util_bbdd.comparar import SchemaComparator, SchemaDiff, TargetName, ViewDiff
from util_bbdd.comparar.reporters._sql_names import TargetNames
from util_bbdd.comparar.reporters.sql_reporter import SqlDiffReporter


def _inspector(
    columns: list[tuple[str, Any]],
    *,
    indexes: tuple[str, ...] = (),
    fks: tuple[str, ...] = (),
    views: tuple[str, ...] = (),
) -> MagicMock:
    """Lado simulado con una tabla ``t``: SQLite no admite dos columnas que solo difieran en mayúsculas."""
    side = MagicMock()
    side.dialect.name, side.default_schema_name = "otro", "PUBLIC"
    side.get_table_names.return_value, side.get_view_names.return_value = ["t"], list(views)
    side.get_view_definition.side_effect = lambda name, **_: f"SELECT '{name}' AS x"
    side.get_columns.return_value = [{"name": n, "type": t, "nullable": True, "default": None} for n, t in columns]
    side.get_pk_constraint.return_value = {"constrained_columns": []}
    side.get_indexes.return_value = [{"name": n, "column_names": [columns[0][0]], "unique": False} for n in indexes]
    side.get_foreign_keys.return_value = [
        {"name": n, "constrained_columns": [columns[0][0]], "referred_table": "p", "referred_columns": ["id"]}
        for n in fks
    ]
    side.get_table_comment.return_value = {"text": None}
    return side


def _compare(source: MagicMock, target: MagicMock) -> SchemaDiff:
    return SchemaComparator().compare(source, target, include_routines=False)


def _collisions(diff: SchemaDiff) -> list[str]:
    return [n.object_name for n in diff.not_compared if n.code == "NAME_CASE_COLLISION"]


def test_a_column_that_only_differs_in_case_from_another_is_not_lost() -> None:
    diff = _compare(_inspector([("a", Integer()), ("A", Text())]), _inspector([("a", Integer())]))
    assert [(c.column_name, c.attribute, c.target_value) for c in diff.table_diffs[0].column_diffs] == [
        ("A", "existence", "missing")
    ]
    same = [("a", Integer()), ("A", Text())]
    assert not _compare(_inspector(same), _inspector(same[::-1])).has_differences


def test_unmatched_columns_indexes_and_foreign_keys_are_noted() -> None:
    a = [("x", Integer())]
    source = _inspector([*a, ("Ab", Text()), ("aB", Text())], indexes=("Ix", "iX"), fks=("Fk", "fK"))
    diff = _compare(source, _inspector([*a, ("ab", Integer())], indexes=("ix",), fks=("fk",)))
    assert _collisions(diff) == ["t (Ab, aB, ab)", "t (Ix, iX, ix)", "t (Fk, fK, fk)"]
    assert not diff.has_differences


def test_views_that_differ_only_in_case() -> None:
    a = [("x", Integer())]
    diff = _compare(_inspector(a, views=("Ventas", "ventas")), _inspector(a, views=("ventas",)))
    assert [(v.view_name, v.status) for v in diff.view_diffs] == [("Ventas", "added")]


def test_target_names_are_not_a_difference_and_survive_serialization() -> None:
    diff = _compare(_inspector([("Id", Integer())], views=()), _inspector([("id", Integer())]))
    assert not diff.has_differences
    assert diff.target_names == (TargetName("COLUMN", "Id", "id", "t"),)
    assert SchemaDiff.from_dict(json.loads(json.dumps(diff.to_dict()))) == diff
    old = {k: v for k, v in diff.to_dict().items() if k != "target_names"}
    assert SchemaDiff.from_dict(old).target_names == ()


# ─── Script ──────────────────────────────────────────────────────────────────


def _database(path: Path, *ddl: str) -> Engine:
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    with engine.begin() as conn:
        for statement in ddl:
            conn.exec_driver_sql(statement)
    return engine


def _script(diff: SchemaDiff, source: Engine, output: Path, dialect: str = "postgresql") -> list[str]:
    SqlDiffReporter(dialect, source_inspector=inspect(source)).render(diff, output)
    return [line for line in output.read_text("utf-8").splitlines() if line and not line.startswith("--")]


def test_script_names_what_exists_as_the_target_does(tmp_path: Path) -> None:
    source = _database(
        tmp_path / "a.db",
        "CREATE TABLE Clientes (Id INTEGER PRIMARY KEY)",
        "CREATE TABLE Pedidos (Id INTEGER PRIMARY KEY, Total INT NOT NULL, Cli INT, Nueva INT,"
        " CONSTRAINT fk_cli FOREIGN KEY (Cli) REFERENCES Clientes (Id))",
        "CREATE UNIQUE INDEX IX_Total ON Pedidos (Total)",
        "CREATE TABLE Lineas (Ped INT REFERENCES Pedidos (Id))",
    )
    target = _database(
        tmp_path / "b.db",
        "CREATE TABLE clientes (id INTEGER PRIMARY KEY)",
        "CREATE TABLE pedidos (id INTEGER PRIMARY KEY, total INT, cli INT)",
        "CREATE INDEX ix_total ON pedidos (total)",
    )
    diff = SchemaComparator().compare(inspect(source), inspect(target))
    lines = _script(diff, source, tmp_path / "g.sql")
    script = "\n".join(lines)
    assert not any(name in script for name in ("Pedidos", "Clientes", "Total", '"Cli"', '"Id"'))
    assert "DROP INDEX IF EXISTS ix_total;" in lines
    assert "CREATE UNIQUE INDEX ix_total ON pedidos (total);" in lines
    assert "ALTER TABLE pedidos ALTER COLUMN total SET NOT NULL;" in lines
    assert "ALTER TABLE pedidos ADD CONSTRAINT fk_cli FOREIGN KEY (cli) REFERENCES clientes (id);" in lines
    assert any(line.startswith('ALTER TABLE pedidos ADD COLUMN "Nueva" ') for line in lines)  # lo nuevo, como el origen
    assert 'CREATE TABLE IF NOT EXISTS "Lineas" (' in lines
    assert any("REFERENCES pedidos (id)" in line for line in lines)


@pytest.mark.parametrize(
    ("engine", "text", "expected"),
    [
        (
            "postgresql",
            """(("Total" > 0) AND (nota <> 'Total "Total"'))""",
            """((total > 0) AND ("Nota" <> 'Total "Total"'))""",
        ),
        ("postgresql", "(Total > 0)", "(Total > 0)"),  # sin comillas es ``total``: otra columna
        ("oracle", """"Total" > TOTAL AND NOTA = 1""", """total > TOTAL AND "Nota" = 1"""),
        ("sqlserver", "[TOTAL]>(0)", "total>(0)"),
    ],
)
def test_expressions_use_the_target_column_names(engine: str, text: str, expected: str) -> None:
    names = (TargetName("COLUMN", "Total", "total", "t"), TargetName("COLUMN", "nota", "Nota", "t"))

    def quote(name: str) -> str:
        return name if name.islower() else f'"{name}"'

    assert TargetNames(names, engine, quote).expression("t", text) == expected


def _views(*views: ViewDiff) -> list[str]:
    reporter = SqlDiffReporter("postgresql")
    diff = SchemaDiff("a", "b", view_diffs=views, source_engine="postgresql", target_engine="postgresql")
    lines = reporter._build_script(diff).splitlines()
    return [line.rstrip(" AS;") for line in lines if line.startswith(("DROP", "CREATE"))]


def test_dropped_views_go_before_the_ones_they_use_and_new_views_after() -> None:
    script = _views(
        ViewDiff("a_base", "removed", target_definition="SELECT 1 AS x"),
        ViewDiff("b_usa", "removed", target_definition="SELECT x FROM a_base"),
        ViewDiff("c_resumen", "added", source_definition="SELECT x FROM z_base"),
        ViewDiff("d_suelta", "added", source_definition="SELECT 'c_resumen' AS x"),
        ViewDiff("z_base", "added", source_definition="SELECT 1 AS x"),
    )
    assert script == [
        "DROP VIEW IF EXISTS b_usa",
        "DROP VIEW IF EXISTS a_base",
        "CREATE VIEW z_base",
        "CREATE VIEW c_resumen",
        "CREATE VIEW d_suelta",
    ]


def test_dropped_view_waits_for_the_modified_view_that_uses_it() -> None:
    script = _views(
        ViewDiff("base", "removed", target_definition="SELECT 1 AS x"),
        ViewDiff("media", "removed", target_definition="SELECT x FROM base"),
        ViewDiff("v", "modified", source_definition="SELECT 2 AS x", target_definition="SELECT x FROM media"),
    )
    assert script == ["CREATE OR REPLACE VIEW v", "DROP VIEW IF EXISTS media", "DROP VIEW IF EXISTS base"]


def test_views_are_dropped_before_the_tables(tmp_path: Path) -> None:
    source = _database(tmp_path / "a.db", "CREATE TABLE t (id INT)")
    target = _database(
        tmp_path / "b.db",
        "CREATE TABLE t (id INT)",
        "CREATE TABLE vieja (id INT)",
        "CREATE VIEW v_vieja AS SELECT id FROM vieja",
    )
    lines = _script(SchemaComparator().compare(inspect(source), inspect(target)), source, tmp_path / "g.sql")
    assert lines == ["DROP VIEW IF EXISTS v_vieja;", "DROP TABLE IF EXISTS vieja;"]
