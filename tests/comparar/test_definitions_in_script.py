"""Textos, schemas y tipos que el comparador y el script tienen que conservar (10.7.0)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import Engine

from util_bbdd.comparar import SchemaComparator, SchemaDiff
from util_bbdd.comparar._columns import default_text, unqualify
from util_bbdd.comparar._ddl import DdlNormalizer
from util_bbdd.comparar.reporters import SqlDiffReporter

# ─── Quitar el schema sin tocar los textos ───────────────────────────────────


@pytest.mark.parametrize(
    ("engine", "definition", "expected"),
    [
        ("sqlserver", "'app.example.com'", "'app.example.com'"),
        ("sqlserver", "SELECT 1 -- app.t\nFROM app.t", "SELECT 1 -- app.t\nFROM t"),
        ("sqlserver", "SELECT /* app.t */ 'C:\\' + app.f('app.x')", "SELECT /* app.t */ 'C:\\' + f('app.x')"),
        ("sqlserver", "SELECT 1 FROM otra.app.t JOIN [otra] . [app].[t] ON 1=1", None),
        ("sqlserver", "SELECT 1 FROM [app].[t]", "SELECT 1 FROM [t]"),
        ("oracle", '"APP"."SEQ".nextval || \'app.x\'', "\"SEQ\".nextval || 'app.x'"),
        ("mysql", "concat(\"app.x\", 'it\\'s app.y', `app`.`f`())", "concat(\"app.x\", 'it\\'s app.y', `f`())"),
        ("mysql", "SELECT 1 # it's app.t\nFROM app.t", "SELECT 1 # it's app.t\nFROM t"),
        ("mysql", "SELECT `app`.`app`.`id` FROM `app`.`app`", "SELECT `app`.`id` FROM `app`"),
        ("postgresql", "nextval('app.seq'::regclass)", "nextval('seq'::regclass)"),
        ("postgresql", 'nextval(\'"app"."Seq"\'::regclass)', "nextval('\"Seq\"'::regclass)"),
        ("postgresql", "nextval(('app.seq'::text)::regclass)", "nextval(('seq'::text)::regclass)"),
        ("postgresql", "'app.x'::text || 'a' || 'app.t'::regclass", "'app.x'::text || 'a' || 't'::regclass"),
        ("postgresql", "E'it\\'s app.x' || app.f()", "E'it\\'s app.x' || f()"),
        ("postgresql", "'C:\\' || app.f('app.x')", "'C:\\' || f('app.x')"),
    ],
)
def test_unqualify_only_touches_the_code(engine: str, definition: str, expected: str | None) -> None:
    assert unqualify(definition, "app", engine) == (definition if expected is None else expected)


@pytest.mark.parametrize(
    ("engine", "raw", "expected"),
    [
        ("mysql", "CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP", "CURRENT_TIMESTAMP"),
        ("mariadb", "'aviso on update A'", "'aviso on update A'"),
        ("mysql", "'aviso on update A' ON UPDATE CURRENT_TIMESTAMP", "'aviso on update A'"),
        ("postgresql", "'aviso on update A'::text", "'aviso on update A'::text"),
    ],
)
def test_on_update_is_only_separated_outside_the_literals(engine: str, raw: str, expected: str) -> None:
    assert default_text({"default": raw}, engine, split_on_update=True) == expected


@pytest.mark.parametrize("engine", ["sqlserver", "oracle", "postgresql", "sqlite"])
def test_a_final_backslash_does_not_open_the_next_literal(engine: str) -> None:
    left, right = (
        DdlNormalizer.normalize_for_comparison(f"SELECT 'C:\\' AS r, '{text}' AS h", same_engine=True, engine=engine)
        for text in ("Activo", "ACTIVO")
    )
    assert left != right


def test_mysql_double_quoted_literals_keep_their_case() -> None:
    assert DdlNormalizer.map_code('SELECT "A\\"B", C', str.lower, "mysql") == 'select "A\\"B", c'
    assert DdlNormalizer.map_code('SELECT "A", C', str.lower, "postgresql") == 'select "a", c'


def _db(path: Path, ddl: list[str]) -> Engine:
    engine = create_engine(f"sqlite:///{path}")
    with engine.begin() as conn:
        for sql in ddl:
            conn.exec_driver_sql(sql)
    return engine


def _round_trip(tmp_path: Path, source: list[str], target: list[str]) -> tuple[SchemaDiff, SchemaDiff]:
    """Compara, aplica el script al destino y vuelve a comparar."""
    a, b = _db(tmp_path / "a.db", source), _db(tmp_path / "b.db", target)
    schemas: Any = {"source_schema": "main", "target_schema": "main"}
    try:
        before = SchemaComparator().compare(inspect(a), inspect(b), **schemas)
        path = SqlDiffReporter("sqlite", inspect(a), "main").render(before, tmp_path / "diff.sql")
        with b.begin() as conn:
            conn.connection.driver_connection.executescript(path.read_text(encoding="utf-8"))  # type: ignore[union-attr]
        return before, SchemaComparator().compare(inspect(a), inspect(b), **schemas)
    finally:
        a.dispose()
        b.dispose()


def test_new_table_keeps_the_texts_of_its_defaults_and_checks(tmp_path: Path) -> None:
    ddl = (
        "CREATE TABLE t (h TEXT DEFAULT 'main.example.com', o TEXT DEFAULT 'aviso on update A', CHECK (h <> 'main.x'))"
    )
    before, after = _round_trip(tmp_path, [ddl], [])
    assert before.has_differences
    assert not after.has_differences
    script = (tmp_path / "diff.sql").read_text(encoding="utf-8")
    assert "'main.example.com'" in script
    assert "'aviso on update A'" in script
    assert "'main.x'" in script


def test_a_default_that_only_differs_in_the_schema_of_its_text_is_a_difference(tmp_path: Path) -> None:
    table = "CREATE TABLE t (h TEXT DEFAULT '{}')"
    before, _ = _round_trip(tmp_path, [table.format("main.example.com")], [table.format("example.com")])
    assert [(c.attribute, c.source_value) for c in before.table_diffs[0].column_diffs] == [
        ("default", "'main.example.com'")
    ]


# ─── Vistas con comentarios ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("ddl", "columns"),
    [
        ("-- creada as total\nCREATE VIEW v AS SELECT 1 AS x", ""),
        ("/* it's */ CREATE VIEW [dbo].[v] (x) /* as SELECT */ WITH SCHEMABINDING -- nota as\nAS SELECT 1 AS x", "(x)"),
        ("CREATE VIEW v /* total as calculado */ AS SELECT 1 AS x", ""),
        ("CREATE VIEW v (x, -- (a)\n y) AS SELECT 1 AS x", "(x, -- (a)\n y)"),
        ('CREATE VIEW "a as b" AS SELECT 1 AS x', ""),
    ],
)
def test_view_header_may_have_comments(ddl: str, columns: str) -> None:
    assert DdlNormalizer.split_view(ddl, "sqlserver") == (columns, "SELECT 1 AS x")


def test_blank_keeps_every_position() -> None:
    sql = "a 'x''y' /* b\nc */ \"d\" -- e"
    blank = DdlNormalizer.blank(sql, "oracle")
    assert len(blank) == len(sql)
    assert blank.index("\n") == sql.index("\n")
    assert blank.index('"d"') == sql.index('"d"')
    assert blank.split() == ["a", '"d"']


def test_view_with_comments_is_replaced_and_ends_its_statement(tmp_path: Path) -> None:
    table = "CREATE TABLE t (id INT)"
    source = [
        table,
        "CREATE VIEW v /* total as calculado */ AS SELECT id FROM t -- fin",
        "CREATE VIEW w -- total as calculado\nAS SELECT id FROM t",
    ]
    before, after = _round_trip(tmp_path, source, [table, "CREATE VIEW w AS SELECT 1 AS id"])
    assert [v.view_name for v in before.view_diffs] == ["v", "w"]
    assert not after.has_differences
