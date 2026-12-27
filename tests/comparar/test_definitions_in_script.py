"""Textos, schemas y tipos que el comparador y el script tienen que conservar (10.7.0)."""

from __future__ import annotations

import re
import time

from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import MagicMock

import pytest

from sqlalchemy import create_engine, inspect, types as sqltypes
from sqlalchemy.engine import Engine

from util_bbdd.comparar import (
    ColumnDefinition,
    ColumnDiff,
    ConstraintDiff,
    ForeignKeyDiff,
    IndexDiff,
    RoutineDiff,
    SchemaComparator,
    SchemaDiff,
    TableDiff,
    ViewDiff,
    comparator,
)
from util_bbdd.comparar._columns import default_text, unqualify
from util_bbdd.comparar._constraints import compare_checks
from util_bbdd.comparar._ddl import DdlNormalizer
from util_bbdd.comparar._sides import Side
from util_bbdd.comparar.comparator import _TableColumns
from util_bbdd.comparar.reporters import SqlDiffReporter
from util_bbdd.metadata.model import CheckMeta, ColumnMeta, ForeignKeyMeta, Kind, SchemaSnapshot

# ─── Quitar el schema sin tocar los textos ───────────────────────────────────


@pytest.mark.parametrize(
    ("engine", "definition", "expected"),
    [
        ("sqlserver", "'app.example.com'", "'app.example.com'"),
        ("sqlserver", "SELECT 1 -- app.t\nFROM app.t", "SELECT 1 -- app.t\nFROM t"),
        ("sqlserver", "SELECT /* app.t */ 'C:\\' + app.f('app.x')", "SELECT /* app.t */ 'C:\\' + f('app.x')"),
        ("sqlserver", "SELECT 1 FROM otra.app.t JOIN [otra] . [app].[t] ON 1=1", None),
        ("sqlserver", "SELECT 1 FROM [app].[t]", "SELECT 1 FROM [t]"),
        ("sqlserver", "([it's]=app.f([o'k]) OR [a]]'b]='app.x')", "([it's]=f([o'k]) OR [a]]'b]='app.x')"),
        (
            "postgresql",
            "a = ANY (ARRAY['app.x'::text, 'b']) AND app.f(a)",
            "a = ANY (ARRAY['app.x'::text, 'b']) AND f(a)",
        ),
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
        # Un rango no cuelga el nombre de otro
        ("postgresql", "FOR i IN 1..app.num() LOOP", "FOR i IN 1..num() LOOP"),
        ("oracle", "FOR i IN 1 .. APP.num() LOOP", "FOR i IN 1 .. num() LOOP"),
        (
            "oracle",
            "q'[it's app.x]' || app.f(nq'!a'b!') || app.g('app.x')",
            "q'[it's app.x]' || f(nq'!a'b!') || g('app.x')",
        ),
        ("sqlserver", "/* a /* b */ don't app.x */ app.f(1)", "/* a /* b */ don't app.x */ f(1)"),
        ("postgresql", "/* a /* b */ don't */ app.f('app.x')", "/* a /* b */ don't */ f('app.x')"),
        ("sqlite", "/* a /* b */ app.f('it''s')", "/* a /* b */ f('it''s')"),
        ("sqlserver", "SELECT 1 FROM otra..app WHERE otra..app.x > 1", None),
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
        ("CREATE VIEW v(a)AS SELECT 1 AS x", "(a)"),
        ('CREATE VIEW v ("a (eur)", [b)]]c]) AS SELECT 1 AS x', '("a (eur)", [b)]]c])'),
        ('CREATE VIEW "v""x".[a]]b]AS SELECT 1 AS x', ""),
        ("CREATE VIEW 'v' AS SELECT 1 AS x", ""),
        ("CREATE VIEW v /* a /* as */ c */ WITH SCHEMABINDING, VIEW_METADATA AS SELECT 1 AS x", ""),
    ],
)
def test_view_header_may_have_comments(ddl: str, columns: str) -> None:
    assert DdlNormalizer.split_view(ddl, "sqlserver") == (columns, "SELECT 1 AS x")


def test_a_header_without_as_is_rejected_at_once() -> None:
    gap = " " * 5000
    assert DdlNormalizer.split_view(f"CREATE VIEW v{gap}WITH{gap}(x{gap}", "sqlserver")[0] == ""


@pytest.mark.parametrize("header", ["v(a)AS", 'v("a (eur)") AS', "'v' AS", '"v""x" AS', "v /* a /* b */ AS"])
def test_a_view_is_never_dropped_and_left_uncreated(tmp_path: Path, header: str) -> None:
    source, target = (f"CREATE VIEW {header} SELECT {n}" for n in (1, 2))
    before, after = _round_trip(tmp_path, [source], [target])
    assert [v.status for v in before.view_diffs] == ["modified"]
    assert not after.has_differences


def test_an_index_that_ends_in_a_comment_ends_its_statement(tmp_path: Path) -> None:
    table = "CREATE TABLE t (a INT, b INT)"
    indexes = [f"CREATE INDEX ix_{c} ON t ({c}) WHERE {c} > 1 -- nota" for c in "ab"]
    for name, target in (("modificada", [table]), ("nueva", [])):
        (tmp_path / name).mkdir()
        before, after = _round_trip(tmp_path / name, [table, *indexes], target)
        assert before.has_differences
        assert not after.has_differences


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


# ─── Schema destino en SQL Server ────────────────────────────────────────────


@pytest.mark.parametrize(
    ("definition", "to", "expected"),
    [
        ("([dbo].[f]([a]))", "ventas", "([ventas].[f]([a]))"),
        ("SELECT dbo.f(a) FROM otra.dbo.t -- dbo.t", "ventas", "SELECT [ventas].f(a) FROM otra.dbo.t -- dbo.t"),
        ("(dbo.f('dbo.x'))", "a]b", "([a]]b].f('dbo.x'))"),
        ("SELECT @dbo.value('.', 'int')", "ventas", "SELECT @dbo.value('.', 'int')"),
    ],
)
def test_the_own_schema_is_replaced_by_the_target_one(definition: str, to: str, expected: str) -> None:
    assert unqualify(definition, "dbo", "sqlserver", to) == expected


def test_own_schema_with_a_bracket_in_its_name() -> None:
    assert unqualify("[a]]b].[t]", "a]b", "sqlserver") == "[t]"


def _sqlserver_script(tmp_path: Path, target_schema: str = "ventas", **parts: Any) -> str:
    diff = SchemaDiff(
        "a", "b", source_engine="sqlserver", target_engine="sqlserver", target_schema=target_schema, **parts
    )
    path = SqlDiffReporter("sqlserver", source_schema="dbo").render(diff, tmp_path / "diff.sql")
    return path.read_text(encoding="utf-8")


def test_sqlserver_view_keeps_two_part_names_and_is_altered(tmp_path: Path) -> None:
    ddl = "-- CREATE de prueba\nCREATE VIEW dbo.v WITH SCHEMABINDING AS SELECT dbo.f(a) AS x FROM dbo.t"
    script = _sqlserver_script(
        tmp_path, view_diffs=(ViewDiff("v", "modified", ddl, "CREATE VIEW ventas.v AS SELECT 1"),)
    )
    assert "DROP VIEW" not in script
    assert (
        "GO\n-- CREATE de prueba\nCREATE OR ALTER VIEW [ventas].v WITH SCHEMABINDING AS "
        "SELECT [ventas].f(a) AS x FROM [ventas].t\nGO"
    ) in script


def test_a_diff_without_target_schema_removes_the_own_one(tmp_path: Path) -> None:
    """Un ``SchemaDiff`` guardado antes de la 10.7.0 no lo lleva."""
    view = ViewDiff("v", "added", "CREATE VIEW dbo.v AS SELECT a FROM dbo.t")
    data = SchemaDiff("a", "b", view_diffs=(view,), source_engine="sqlserver", target_engine="sqlserver").to_dict()
    del data["target_schema"]
    diff = SchemaDiff.from_dict(data)
    assert diff.target_schema == ""
    path = SqlDiffReporter("sqlserver", source_schema="dbo").render(diff, tmp_path / "diff.sql")
    assert "GO\nCREATE VIEW v AS SELECT a FROM t\nGO" in path.read_text(encoding="utf-8")


_SCALAR = "CREATE FUNCTION dbo.f(@a int) RETURNS int AS BEGIN RETURN @a END"
_INLINE = "CREATE FUNCTION dbo.f(@a int) RETURNS TABLE AS RETURN SELECT 1 AS x"
_TABLE = "CREATE FUNCTION dbo.f(@a int) RETURNS @t TABLE (x int) AS BEGIN RETURN END"


@pytest.mark.parametrize(
    ("source", "target", "dropped"),
    [
        (_SCALAR, _SCALAR.replace("@a END", "@a + 1 END"), False),
        (_INLINE, _INLINE.replace("1", "2"), False),
        (_TABLE, _TABLE.replace("x int", "x bigint"), False),
        (_SCALAR, _INLINE, True),
        (_INLINE, _TABLE, True),
        # En un comentario, RETURNS TABLE no dice nada
        (_SCALAR, "/* RETURNS TABLE */ " + _SCALAR, False),
        ("CREATE PROCEDURE dbo.f AS SELECT 1", "CREATE PROCEDURE dbo.f AS SELECT 2", False),
        ("CREATE OR ALTER PROCEDURE dbo.f AS CREATE TABLE #t (a int)", "CREATE PROCEDURE dbo.f AS SELECT 2", False),
    ],
)
def test_sqlserver_routine_is_only_dropped_if_its_kind_changes(
    tmp_path: Path, source: str, target: str, dropped: bool
) -> None:
    kind: Any = "PROCEDURE" if "PROCEDURE" in source else "FUNCTION"
    script = _sqlserver_script(tmp_path, routine_diffs=(RoutineDiff("f", kind, "modified", source, target),))
    assert ("DROP " in script) is dropped
    assert script.count("CREATE OR ALTER") == (0 if dropped else 1)
    assert "[ventas].f" in script


def test_a_new_function_goes_before_what_uses_it(tmp_path: Path) -> None:
    check = ConstraintDiff("ck", "t", "CHECK", "added", source_definition="([ventas].[En_Check]([a])=(1))")
    names = ("suelta", "en_vista", "en_check", "check")
    script = _sqlserver_script(
        tmp_path,
        table_diffs=(TableDiff("t", "modified", constraint_diffs=(check,)),),
        view_diffs=(ViewDiff("v", "added", "CREATE VIEW dbo.v AS SELECT dbo.en_vista(1) AS x"),),
        routine_diffs=tuple(RoutineDiff(n, "FUNCTION", "added", _SCALAR.replace("dbo.f", f"dbo.{n}")) for n in names),
    )
    order = [
        "FUNCTION [ventas].en_check",
        "ADD CONSTRAINT",
        "FUNCTION [ventas].en_vista",
        "CREATE VIEW",
        "FUNCTION [ventas].suelta",
    ]
    positions = [script.index(text) for text in order]
    assert positions == sorted(positions)
    assert all(script.count(f"FUNCTION [ventas].{n}(") == 1 for n in names)


def _pg_routines(tmp_path: Path, bodies: dict[str, str], **parts: Any) -> list[str]:
    """Nombres de lo que crea el script de PostgreSQL, en orden."""
    routines = tuple(
        RoutineDiff(n, "FUNCTION", "added", f"CREATE FUNCTION {n}() RETURNS int LANGUAGE sql AS $$ {body} $$")
        for n, body in bodies.items()
    )
    diff = SchemaDiff("a", "b", source_engine="postgresql", target_engine="postgresql", routine_diffs=routines, **parts)
    script = SqlDiffReporter("postgresql").render(diff, tmp_path / "diff.sql").read_text(encoding="utf-8")
    created = re.findall(
        r"^CREATE (?:OR REPLACE )?(?:FUNCTION|VIEW|INDEX) (\w+)|ADD CONSTRAINT (\w+)", script, re.MULTILINE
    )
    return [a or b for a, b in created]


def test_a_new_function_goes_after_the_new_ones_it_calls(tmp_path: Path) -> None:
    check = ConstraintDiff("ck", "t", "CHECK", "added", source_definition="(valida(id) > 0)")
    bodies = {
        "valida": "SELECT base() + otra()",
        "otra": "SELECT base()",
        "base": "SELECT valida()",
        "suelta": "SELECT 1",
    }
    table = TableDiff("t", "modified", constraint_diffs=(check,))
    assert _pg_routines(tmp_path, bodies, table_diffs=(table,)) == ["base", "otra", "valida", "ck", "suelta"]


@pytest.mark.parametrize("names", [("f(integer)", "f(text)"), ("f(text)", "f(integer)")])
def test_an_overload_goes_after_the_one_it_calls(tmp_path: Path, names: tuple[str, str]) -> None:
    bodies = {"f(integer)": "SELECT g()", "f(text)": "SELECT 1", "g": "SELECT f('a')"}
    routines = tuple(
        RoutineDiff(n, "FUNCTION", "added", f"CREATE FUNCTION {n} RETURNS int LANGUAGE sql AS $$ {bodies[n]} $$")
        for n in (*names, "g")
    )
    diff = SchemaDiff("a", "b", source_engine="postgresql", target_engine="postgresql", routine_diffs=routines,
                      view_diffs=(ViewDiff("v", "added", 'SELECT "a", f(1) AS "(total)" FROM t'),))  # fmt: skip
    script = SqlDiffReporter("postgresql").render(diff, tmp_path / "diff.sql").read_text(encoding="utf-8")
    assert re.findall(r"^CREATE (?:FUNCTION|VIEW) (\S+)", script, re.MULTILINE) == ["f(text)", "g", "f(integer)", "v"]


def test_a_call_inside_an_array_counts(tmp_path: Path) -> None:
    check = ConstraintDiff("ck", "t", "CHECK", "added", source_definition="a = ANY (ARRAY[f(b), g(c)])")
    bodies = {"f": "SELECT (ARRAY[h(1)])[1]", "g": "SELECT 1", "h": "SELECT 1"}
    order = _pg_routines(tmp_path, bodies, table_diffs=(TableDiff("t", "modified", constraint_diffs=(check,)),))
    assert order == ["h", "f", "g", "ck"]


@pytest.mark.parametrize(
    ("dialect", "engine"), [("generic", "sqlserver"), ("sqlserver", ""), ("sqlserver", "sqlserver")]
)
def test_bracketed_calls_count_without_knowing_the_engine(tmp_path: Path, dialect: str, engine: str) -> None:
    bodies = {"f": "RETURN [dbo].[g]()", "g": "RETURN 1"}
    routines = tuple(
        RoutineDiff(n, "FUNCTION", "added", f"CREATE FUNCTION [dbo].[{n}]() RETURNS int AS BEGIN {q} END")
        for n, q in bodies.items()
    )
    view = ViewDiff("v", "added", "CREATE VIEW [dbo].[v] AS SELECT [dbo].[f]([x]) AS y FROM [t]")
    diff = SchemaDiff("a", "b", source_engine=engine, target_engine=engine, routine_diffs=routines, view_diffs=(view,))
    script = SqlDiffReporter(dialect).render(diff, tmp_path / "diff.sql").read_text(encoding="utf-8")
    assert re.findall(r"^CREATE (?:FUNCTION|VIEW) (?:\[dbo\]\.\[)?(\w)\b", script, re.MULTILINE) == ["g", "f", "v"]


def test_many_new_functions_are_ordered_at_once(tmp_path: Path) -> None:
    """Como al comparar con un destino vacío; en cadena, además, no se agota la recursión."""
    count = 1500
    filler = "SELECT 1 + " * 150
    bodies = {f"f{i}": f"{filler} f{i + 1}()" for i in range(count)}
    check = ConstraintDiff("ck", "t", "CHECK", "added", source_definition='("f0"() > 0)')
    start = time.perf_counter()
    order = _pg_routines(tmp_path, bodies, table_diffs=(TableDiff("t", "modified", constraint_diffs=(check,)),))
    assert order == [*(f"f{i}" for i in reversed(range(count))), "ck"]
    assert time.perf_counter() - start < 20  # comparando cada una con todas serían minutos


def test_a_name_that_is_not_a_call_does_not_move_a_function(tmp_path: Path) -> None:
    """Moverla la pondría delante de la tabla o la vista que ella lee."""
    index = IndexDiff("ix", "pedidos", "added", source_columns="id", source_definition="")
    fk = ForeignKeyDiff("fk", "pedidos", "added", "id", source_referred_table="clientes", source_referred_columns="id")
    text = ConstraintDiff("ck", "pedidos", "CHECK", "added", source_definition="(a <> 'total(id)' /* resumen(a) */)")
    table = TableDiff("pedidos", "modified", index_diffs=(index,), fk_diffs=(fk,), constraint_diffs=(text,))
    view = ViewDiff("resumen", "added", "CREATE VIEW resumen (id) AS SELECT id FROM pedidos JOIN c ON en_vista(id) = 1")
    names = ("pedidos", "clientes", "total", "resumen", "en_vista")
    order = _pg_routines(tmp_path, dict.fromkeys(names, "SELECT 1"), table_diffs=(table,), view_diffs=(view,))
    assert order == ["ck", "ix", "fk", "en_vista", "resumen", "pedidos", "clientes", "total", "resumen"]


@pytest.mark.parametrize(
    ("columns", "new_type", "expected"),
    [
        (
            (ColumnDefinition("G", "VARCHAR2(200 CHAR)", generated="(a || 'y') VIRTUAL"),),
            "",
            "MODIFY (g VARCHAR2(200 CHAR) GENERATED ALWAYS AS (a || 'x') VIRTUAL);",
        ),
        (
            (ColumnDefinition("G", "VARCHAR2(200 CHAR)", generated="(a || 'y') VIRTUAL"),),
            "VARCHAR2(300 CHAR)",
            "MODIFY (g VARCHAR2(300 CHAR) GENERATED ALWAYS AS (a || 'x') VIRTUAL);",
        ),
        ((), "", "MODIFY (g GENERATED ALWAYS AS (a || 'x') VIRTUAL);"),  # diff de una versión anterior a la 9.8.0
        ((), "VARCHAR2(300)", "MODIFY (g VARCHAR2(300) GENERATED ALWAYS AS (a || 'x') VIRTUAL);"),
    ],
)
def test_oracle_generated_column_keeps_its_type(
    tmp_path: Path, columns: tuple[ColumnDefinition, ...], new_type: str, expected: str
) -> None:
    diffs = [ColumnDiff("g", "generated", "(a || 'x') VIRTUAL", "(a || 'y') VIRTUAL")]
    if new_type:
        diffs.insert(0, ColumnDiff("g", "type", new_type, "VARCHAR2(200 CHAR)"))
    table = TableDiff("t", "modified", tuple(diffs), target_columns=columns)
    diff = SchemaDiff("a", "b", (table,), source_engine="oracle", target_engine="oracle")
    script = SqlDiffReporter("oracle").render(diff, tmp_path / "diff.sql").read_text(encoding="utf-8")
    assert expected in script
    assert script.count("MODIFY") == 1


@pytest.mark.parametrize("columns", [(), (ColumnDefinition("G", "VARCHAR2(200)", generated="(a || 'y') VIRTUAL"),)])
def test_oracle_does_not_hide_a_type_it_cannot_change(tmp_path: Path, columns: tuple[ColumnDefinition, ...]) -> None:
    """Calculada en el destino y normal en el origen: los dos cambios quedan en comentarios."""
    diffs = (
        ColumnDiff("g", "type", "VARCHAR2(300)", "VARCHAR2(200)"),
        ColumnDiff("g", "generated", "", "(a || 'y') VIRTUAL"),
    )
    table = TableDiff("t", "modified", diffs, target_columns=columns)
    diff = SchemaDiff("a", "b", (table,), source_engine="oracle", target_engine="oracle")
    script = SqlDiffReporter("oracle").render(diff, tmp_path / "diff.sql").read_text(encoding="utf-8")
    assert "MODIFY" not in script
    assert "VARCHAR2(300)" in script


def test_oracle_changes_the_type_of_a_generated_column_with_its_expression(tmp_path: Path) -> None:
    """Sola da ORA-54027. Una columna normal cambia como siempre."""
    diffs = tuple(ColumnDiff(c, "type", "VARCHAR2(300)", "VARCHAR2(200)") for c in "gn")
    current = (
        ColumnDefinition("G", "VARCHAR2(200)", generated="(a || 'x') VIRTUAL"),
        ColumnDefinition("N", "VARCHAR2(200)"),
    )
    table = TableDiff("t", "modified", diffs, target_columns=current)
    diff = SchemaDiff("a", "b", (table,), source_engine="oracle", target_engine="oracle")
    script = SqlDiffReporter("oracle").render(diff, tmp_path / "diff.sql").read_text(encoding="utf-8")
    assert "MODIFY (g VARCHAR2(300) GENERATED ALWAYS AS (a || 'x') VIRTUAL);" in script
    assert "MODIFY (n VARCHAR2(300));" in script
    assert script.count("MODIFY") == 2


def test_unqualify_is_linear() -> None:
    text = "SELECT a FROM app.t WHERE a = 1 AND b = 'x' -- nota\n" * 8000
    start = time.perf_counter()
    assert unqualify(text, "app", "postgresql").count(" t ") == 8000
    assert time.perf_counter() - start < 5  # 27 s con la mitad de nombres si se recorre el texto en cada uno


def test_compare_gives_both_sides_the_target_schema(monkeypatch: pytest.MonkeyPatch) -> None:
    sides: list[Side] = []

    class Spy(Side):
        def __post_init__(self) -> None:
            super().__post_init__()
            self.engine = "sqlserver"
            sides.append(self)

    monkeypatch.setattr(comparator, "Side", Spy)
    inspector = inspect(create_engine("sqlite://"))
    diff = SchemaComparator().compare(
        inspector, inspector, source_schema="dbo", target_schema="ventas",
        include_tables=False, include_views=False, include_routines=False,
    )  # fmt: skip
    assert [(s.schema, s.write_as, s.also_own) for s in sides] == [
        ("dbo", "ventas", "ventas"),
        ("ventas", "ventas", ""),
    ]
    assert diff.target_schema == "ventas"


def _side(engine: str, schema: str, data: dict[Kind, tuple[Any, ...]], write_as: str = "") -> Side:
    dialect = SimpleNamespace(name={"sqlserver": "mssql"}.get(engine, engine))
    side = Side(cast(Any, SimpleNamespace(dialect=dialect, default_schema_name=schema)), None, write_as=write_as)
    side.details = SchemaSnapshot(engine, schema, data)
    return side


def _function_columns(schema: str, function: str) -> tuple[Side, list[Any]]:
    """Tabla de SQL Server con un DEFAULT, una columna calculada y un CHECK que usan ``schema.function``."""
    text = f"([{schema}].[{function}]((1)))"
    metas = tuple(ColumnMeta("t", name, i, "int", "int", True) for i, name in enumerate("ab", 1))
    check = CheckMeta("t", "ck", f"([{schema}].[{function}]([a])=(1))")
    integer = {"type": sqltypes.INTEGER(), "nullable": True}
    columns = [{"name": "a", "default": text, **integer}, {"name": "b", "computed": {"sqltext": text}, **integer}]
    return _side("sqlserver", schema, {Kind.COLUMNS: metas, Kind.CHECKS: (check,)}, "ventas"), columns


@pytest.mark.parametrize("function", ["f", "g"])
def test_functions_of_a_table_are_compared_by_name_and_written_with_the_target_schema(function: str) -> None:
    (source, s_cols), (target, t_cols) = _function_columns("dbo", "f"), _function_columns("ventas", function)
    columns = _TableColumns(source, target, "t", source.columns("t"), target.columns("t"))
    diffs = SchemaComparator()._compare_columns(columns, s_cols, t_cols, [], [], [])
    checks, _, _ = compare_checks(source, target, "t", "t", (["a", "b"], ["a", "b"]))
    if function == "f":
        assert (list(diffs), checks) == ([], [])
        return
    assert [(d.attribute, d.source_value) for d in diffs] == [
        ("default", "([ventas].[f]((1)))"),
        ("generated", "(([ventas].[f]((1)))) VIRTUAL"),
    ]
    assert [c.source_definition for c in checks] == ["(([ventas].[f]([a])=(1)))"]


# ─── Schema de la tabla referenciada ─────────────────────────────────────────


def _fk(schema: str | None, name: str = "fk") -> Any:
    return {
        "name": name,
        "constrained_columns": ["c"],
        "referred_schema": schema,
        "referred_table": "clientes",
        "referred_columns": ["id"],
        "options": {},
    }


def _compare_fks(source: str | None, target: str | None, *, name: str = "fk") -> tuple[ForeignKeyDiff, ...]:
    a, b = _side("oracle", "app", {}), _side("oracle", "ventas", {})
    a.also_own = "VENTAS"  # como lo deja ``compare``
    return SchemaComparator()._compare_foreign_keys(
        a.with_schema("t", [_fk(source, name)]),
        b.with_schema("t", [_fk(target, name)]),
        "t",
        "t",
        engines=("oracle", "oracle"),
        notes=[],
        renamed=[],
    )


@pytest.mark.parametrize(
    ("source", "target", "references"),
    [
        (None, None, None),
        ("APP", "ventas", None),  # cada una, a su propio schema
        ("archivo", "ARCHIVO", None),
        ("ventas", None, None),  # la misma tabla: la del destino
        (None, "app", ("clientes", "app.clientes")),  # el destino apunta al origen
        ("archivo", None, ("archivo.clientes", "clientes")),
        (None, "archivo", ("clientes", "archivo.clientes")),
        ("archivo", "historico", ("archivo.clientes", "historico.clientes")),
    ],
)
def test_foreign_key_to_another_schema(
    source: str | None, target: str | None, references: tuple[str, str] | None
) -> None:
    diffs = _compare_fks(source, target)
    assert [(d.source_reference, d.target_reference) for d in diffs] == ([references] if references else [])


def test_generated_names_are_not_paired_if_the_schema_differs() -> None:
    assert [d.status for d in _compare_fks("archivo", None, name="SYS_C001")] == ["modified"]
    a = _side("oracle", "app", {}).with_schema("t", [_fk("archivo", "SYS_C001")])
    b = _side("oracle", "app", {}).with_schema("t", [_fk(None, "SYS_C002")])
    diffs = SchemaComparator()._compare_foreign_keys(a, b, "t", "t", engines=("oracle", "oracle"), notes=[], renamed=[])
    assert [(d.status, d.source_reference, d.target_reference) for d in diffs] == [
        ("added", "archivo.clientes", ""),
        ("removed", "", "clientes"),
    ]


def test_postgresql_takes_the_schema_from_the_catalog() -> None:
    """Su ``Inspector`` da ``None`` si la tabla referenciada está en el ``search_path``."""
    keys = tuple(ForeignKeyMeta("t", n, ("c",), s, "clientes", ("id",)) for n, s in (("a", "archivo"), ("b", "app")))
    side = _side("postgresql", "app", {Kind.FOREIGN_KEYS: keys})
    fks = side.with_schema("t", [_fk(None, "a"), _fk(None, "b")])
    assert [fk["referred_schema"] for fk in fks] == ["archivo", None]
    assert Kind.FOREIGN_KEYS in side.detail_kinds([], foreign_keys=True)
    assert Kind.FOREIGN_KEYS not in side.detail_kinds([], foreign_keys=False)
    assert Kind.FOREIGN_KEYS not in _side("oracle", "app", {}).detail_kinds([], foreign_keys=True)


def test_script_writes_the_schema_of_the_referenced_table(tmp_path: Path) -> None:
    fk = ForeignKeyDiff("fk", "t", "added", "c", source_referred_table="clientes", source_referred_columns="id",
                        source_referred_schema="archivo")  # fmt: skip
    diff = SchemaDiff("a", "b", (TableDiff("t", "modified", fk_diffs=(fk,)),))
    assert SchemaDiff.from_dict(diff.to_dict()) == diff
    path = SqlDiffReporter("postgresql").render(diff, tmp_path / "diff.sql")
    assert "FOREIGN KEY (c) REFERENCES archivo.clientes (id);" in path.read_text(encoding="utf-8")


def test_a_reference_to_another_schema_does_not_order_the_dropped_tables(tmp_path: Path) -> None:
    """``z`` apunta a ``archivo.a``, no a la ``a`` que se elimina: su clave no hay que quitarla antes."""

    def removed(table: str, schema: str) -> ForeignKeyDiff:
        return ForeignKeyDiff(f"fk_{table}", table, "removed", target_columns="c", target_referred_table="a",
                              target_referred_columns="id", target_referred_schema=schema)  # fmt: skip

    def script(schema: str) -> list[str]:
        tables = (
            TableDiff("a", "removed"),
            TableDiff("b", "removed", fk_diffs=(removed("b", schema),)),
            TableDiff("z", "modified", fk_diffs=(removed("z", schema),)),
        )
        path = SqlDiffReporter("postgresql").render(SchemaDiff("a", "b", tables), tmp_path / "diff.sql")
        lines = path.read_text(encoding="utf-8").splitlines()
        return [line.split()[-1].rstrip(";") for line in lines if "DROP" in line and not line.startswith("--")]

    assert script("") == ["fk_b", "fk_z", "b", "a"]
    assert script("archivo") == ["fk_b", "a", "b", "fk_z"]


def test_a_reference_to_another_schema_does_not_order_the_new_tables(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("util_bbdd.comparar.reporters._sql_source.schema_details", lambda *_a, **_k: None)

    def script(schema: str | None) -> str:
        inspector = MagicMock()
        inspector.dialect.name = "postgresql"
        inspector.default_schema_name = "app"
        inspector.get_columns.return_value = [{"name": "c", "type": sqltypes.INTEGER(), "nullable": True}]
        inspector.get_pk_constraint.return_value = {}
        inspector.get_indexes.return_value = []
        inspector.get_foreign_keys.side_effect = lambda table, **_: [_fk(schema)] if table == "a" else []
        diff = SchemaDiff("a", "b", (TableDiff("a", "added"), TableDiff("clientes", "added")))
        path = SqlDiffReporter("postgresql", source_inspector=inspector).render(diff, tmp_path / "diff.sql")
        return path.read_text(encoding="utf-8")

    own, other = script("app"), script("archivo")
    assert own.index("EXISTS clientes") < own.index("EXISTS a ")
    assert "REFERENCES clientes (id)" in own
    assert other.index("EXISTS a ") < other.index("EXISTS clientes")
    assert "REFERENCES archivo.clientes (id)" in other
