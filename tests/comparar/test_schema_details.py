"""Diferencias, script e informes de la 9.8.0: PK, CHECK, FKs, índices propios del motor y «No comparado»."""

from __future__ import annotations

import threading

from pathlib import Path
from typing import Any

import pytest

from sqlalchemy import create_engine, inspect, types as sqltypes
from sqlalchemy.dialects import mysql, oracle, postgresql
from sqlalchemy.engine import Engine
from sqlalchemy.pool import NullPool, StaticPool

from util_bbdd._core.exceptions import MetadataIntrospectionError
from util_bbdd._core.i18n import Translator
from util_bbdd.comparar import (
    ColumnDefinition,
    ColumnDiff,
    CommentDiff,
    ConstraintDiff,
    ForeignKeyDiff,
    IndexDiff,
    NotCompared,
    RoutineDiff,
    SchemaComparator,
    SchemaDiff,
    TableDiff,
    ViewDiff,
)
from util_bbdd.comparar._columns import render_definition, same_type
from util_bbdd.comparar._ddl import DdlNormalizer
from util_bbdd.comparar._indexes import IndexInfo
from util_bbdd.comparar._sides import SideReader, can_read_together
from util_bbdd.comparar.reporters import SqlDiffReporter
from util_bbdd.comparar.reporters.excel_reporter import ExcelDiffReporter
from util_bbdd.comparar.reporters.html_reporter import HtmlDiffReporter
from util_bbdd.comparar.reporters.markdown_reporter import MarkdownDiffReporter
from util_bbdd.comparar.reporters.word_reporter import WordDiffReporter


def _db(path: Path, *ddl: str) -> Engine:
    engine = create_engine(f"sqlite:///{path}")
    with engine.begin() as conn:
        for sql in ddl:
            conn.exec_driver_sql(sql)
    return engine


def _compare(tmp_path: Path, source: list[str], target: list[str], **options: Any) -> SchemaDiff:
    a, b = _db(tmp_path / "a.db", *source), _db(tmp_path / "b.db", *target)
    try:
        return SchemaComparator().compare(inspect(a), inspect(b), **options)
    finally:
        a.dispose()
        b.dispose()


def _sql(diff: SchemaDiff, tmp_path: Path, dialect: Any) -> str:
    output = tmp_path / "diff.sql"
    SqlDiffReporter(dialect=dialect).render(diff, output)
    return output.read_text(encoding="utf-8")


def _statements(script: str) -> list[str]:
    return [line for line in script.splitlines() if line and not line.startswith("--")]


def _diff(engine: str = "postgresql", source_engine: str | None = None, **parts: Any) -> SchemaDiff:
    return SchemaDiff("a", "b", source_engine=source_engine or engine, target_engine=engine, **parts)


# ─── Comparador ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("source", "target"),
    [
        ("CREATE TABLE t (a INT, b INT, PRIMARY KEY (a, b))", "CREATE TABLE t (a INT, b INT, PRIMARY KEY (b, a))"),
        ("CREATE TABLE t (a INT, CONSTRAINT c CHECK (a > 1))", "CREATE TABLE t (a INT, CONSTRAINT c CHECK (a > 2))"),
        (
            "CREATE TABLE t (a INT, g INT GENERATED ALWAYS AS (a + 1))",
            "CREATE TABLE t (a INT, g INT GENERATED ALWAYS AS (a + 2))",
        ),
        ("CREATE VIEW t AS SELECT 'A' AS k", "CREATE VIEW t AS SELECT 'a' AS k"),
    ],
    ids=["orden_pk", "check", "generada", "literal_vista"],
)
def test_detects_what_970_did_not(tmp_path: Path, source: str, target: str) -> None:
    assert _compare(tmp_path, [source], [target]).total_leaf_differences == 1


def test_unreadable_generated_expression_is_reported(tmp_path: Path) -> None:
    ddl = ["CREATE TABLE t (a INT, g INT AS (a + 1))"]  # SQLAlchemy no da la expresión sin GENERATED ALWAYS
    diff = _compare(tmp_path, ddl, ddl)
    assert [(n.code, n.object_name) for n in diff.not_compared] == [("DEFINITION_UNAVAILABLE", "t.g")]


@pytest.mark.parametrize(("source", "target"), [("lower(b)", "upper(b)"), ("b) WHERE (a > 1", "b) WHERE (a > 2")])
def test_detects_index_expressions_and_predicates(tmp_path: Path, source: str, target: str) -> None:
    table = "CREATE TABLE t (a INT, b TEXT)"
    diff = _compare(tmp_path, [table, f"CREATE INDEX i ON t ({source})"], [table, f"CREATE INDEX i ON t ({target})"])
    (index,) = diff.table_diffs[0].index_diffs
    assert index.status == "modified"
    assert source in index.source_text
    assert f"CREATE INDEX i ON t ({source});" in _sql(diff, tmp_path, "sqlite")


def test_fk_actions_are_compared(tmp_path: Path) -> None:
    parent = "CREATE TABLE p (id INT PRIMARY KEY)"
    child = "CREATE TABLE t (a INT, CONSTRAINT f FOREIGN KEY (a) REFERENCES p (id){})"
    diff = _compare(tmp_path, [parent, child.format(" ON DELETE CASCADE")], [parent, child.format("")])
    (fk,) = diff.table_diffs[0].fk_diffs
    assert (fk.source_on_delete, fk.target_on_delete) == ("CASCADE", "")
    assert fk.source_reference == "p ON DELETE CASCADE"


def test_dropped_table_carries_its_fks_without_counting_them(tmp_path: Path) -> None:
    parent = "CREATE TABLE p (id INT PRIMARY KEY)"
    diff = _compare(tmp_path, [parent], [parent, "CREATE TABLE t (a INT REFERENCES p (id))"])
    (table,) = diff.table_diffs
    assert table.status == "removed"
    assert [fk.target_referred_table for fk in table.fk_diffs] == ["p"]
    assert diff.total_leaf_differences == 0


def test_same_ddl_leaves_nothing_uncompared(tmp_path: Path) -> None:
    ddl = ["CREATE TABLE t (a INT DEFAULT 1, CHECK (a > 1))", "CREATE INDEX i ON t (a DESC)"]
    diff = _compare(tmp_path, ddl, ddl, include_routines=False)
    assert not diff.has_differences
    assert diff.not_compared == ()


@pytest.mark.parametrize(
    ("source", "target", "pairs", "noted"),
    [
        (["T"], ["t"], [("T", "t")], False),
        (["T", "t"], ["t", "T"], [("T", "T"), ("t", "t")], False),
        (["T", "t"], ["t"], [("t", "t")], False),
        (["Ab", "aB"], ["ab"], [], True),
    ],
)
def test_tables_that_differ_only_in_case(
    source: list[str], target: list[str], pairs: list[tuple[str, str]], noted: bool
) -> None:
    notes: list[NotCompared] = []
    _, _, result = SchemaComparator._pair_tables(source, target, notes)
    assert result == pairs
    assert [n.code for n in notes] == (["NAME_CASE_COLLISION"] if noted else [])


@pytest.mark.parametrize(
    ("name", "columns", "generated"),
    [
        ("t_a_idx", "a", True),
        ("t_a_b_key1", "a,b", True),
        ("clientes_idx", "a", False),
        ("t_b_idx", "a", False),
        ("SYS_C00123", "a", True),
    ],
)
def test_generated_index_name_needs_table_and_columns(name: str, columns: str, generated: bool) -> None:
    assert SchemaComparator._is_generated_index_name(IndexInfo(name, False, columns), "t") is generated


def test_unreadable_routines_are_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: object) -> None:
        raise MetadataIntrospectionError("sin permiso")

    monkeypatch.setattr("util_bbdd.comparar.comparator.schema_routines", fail)
    diff = _compare(tmp_path, [], [], include_routines=True)
    assert [n.code for n in diff.not_compared] == ["ROUTINES_UNAVAILABLE"]


@pytest.mark.parametrize(
    ("source", "target", "engines", "expected"),
    [
        (oracle.VARCHAR2(50), sqltypes.VARCHAR(50), ("oracle", "postgresql"), True),
        (sqltypes.VARCHAR(50), sqltypes.VARCHAR(40), ("postgresql", "mysql"), False),
        (sqltypes.INTEGER(), mysql.INTEGER(), ("postgresql", "mysql"), True),
        (sqltypes.BIGINT(), mysql.INTEGER(), ("postgresql", "mysql"), False),
        (oracle.NUMBER(10, 0), sqltypes.INTEGER(), ("oracle", "postgresql"), True),
        (oracle.NUMBER(10, 0), sqltypes.BIGINT(), ("oracle", "postgresql"), True),
        (oracle.NUMBER(10, 0), sqltypes.NUMERIC(10, 0), ("oracle", "postgresql"), True),
        (oracle.NUMBER(10, 0), sqltypes.NUMERIC(12, 0), ("oracle", "postgresql"), False),
        (oracle.NUMBER(10, 0), sqltypes.NUMERIC(10, 2), ("oracle", "postgresql"), False),
        (oracle.NUMBER(10, 0), sqltypes.BOOLEAN(), ("oracle", "postgresql"), False),
        (oracle.NUMBER(1, 0), sqltypes.BOOLEAN(), ("oracle", "postgresql"), True),
        (mysql.TINYINT(display_width=1), oracle.NUMBER(1, 0), ("mysql", "oracle"), True),
        (oracle.NUMBER(1, 0), sqltypes.SMALLINT(), ("oracle", "postgresql"), True),
        (oracle.NUMBER(10, 2), sqltypes.NUMERIC(10, 2), ("oracle", "postgresql"), True),
        (mysql.DECIMAL(10, 2), oracle.NUMBER(10, 2), ("mysql", "oracle"), True),
        (oracle.NUMBER(10, 2), sqltypes.NUMERIC(10, 4), ("oracle", "postgresql"), False),
        (oracle.NUMBER(10, 2), sqltypes.INTEGER(), ("oracle", "postgresql"), False),
        (oracle.NUMBER(10, -2), sqltypes.INTEGER(), ("oracle", "postgresql"), False),
        (oracle.NUMBER(), sqltypes.INTEGER(), ("oracle", "postgresql"), False),
        (oracle.NUMBER(), sqltypes.NUMERIC(10, 2), ("oracle", "postgresql"), True),
        (sqltypes.INTEGER(), sqltypes.INTEGER(), ("oracle", "postgresql"), True),  # NUMBER(*,0)
        (sqltypes.INTEGER(), sqltypes.NUMERIC(38, 0), ("oracle", "postgresql"), True),
        (oracle.FLOAT(), sqltypes.INTEGER(), ("oracle", "postgresql"), False),
        (oracle.FLOAT(), postgresql.DOUBLE_PRECISION(), ("oracle", "postgresql"), True),
        (sqltypes.NUMERIC(10, 2), mysql.DECIMAL(12, 2), ("postgresql", "mysql"), False),
        (oracle.DATE(), sqltypes.DATETIME(), ("oracle", "sqlserver"), True),
        (sqltypes.BOOLEAN(), mysql.TINYINT(display_width=1), ("postgresql", "mysql"), True),
        (postgresql.INET(), sqltypes.VARCHAR(20), ("postgresql", "mysql"), None),
    ],
)
def test_types_of_different_engines(source: Any, target: Any, engines: tuple[str, str], expected: bool | None) -> None:
    assert same_type(source, target, *engines) is expected


def test_quoted_name_with_a_comment_mark_is_not_a_comment() -> None:
    assert DdlNormalizer.map_code("SELECT `a -- b` FROM `S`.t -- S", str.lower) == "select `a -- b` from `s`.t -- S"


# ─── Lectura a la vez (C-15) ─────────────────────────────────────────────────


def test_reads_together_only_with_a_connection_per_side() -> None:
    def inspector(engine: Any) -> Any:
        return type("I", (), {"bind": engine})()

    pg = "postgresql+psycopg://u@localhost/x"
    a, b = create_engine(pg), create_engine(pg)
    one = create_engine(pg, poolclass=StaticPool)
    assert can_read_together(inspector(a), inspector(b))
    assert can_read_together(inspector(a), inspector(a))
    assert not can_read_together(inspector(one), inspector(one))
    assert not can_read_together(inspector(object()), inspector(b))  # una Connection abierta
    assert not can_read_together(inspector(create_engine("sqlite://", poolclass=NullPool)), inspector(b))
    same = inspector(a)
    assert not can_read_together(same, same)


def test_side_reader_runs_both_sides_at_once_and_in_order_when_serial() -> None:
    barrier = threading.Barrier(2, timeout=5)  # solo se pasa si los dos lados corren a la vez
    calls: list[str] = []
    with SideReader(together=True) as reader:
        assert len(reader.both(barrier.wait, barrier.wait, between=lambda: calls.append("medio"))) == 2
    with SideReader(together=False) as reader:
        reader.both(lambda: calls.append("a"), lambda: calls.append("b"), between=lambda: calls.append("medio"))
    assert calls == ["medio", "a", "medio", "b"]


def test_side_reader_raises_the_error_of_a_side() -> None:
    def fail() -> None:
        raise ValueError("destino")

    with SideReader(together=True) as reader, pytest.raises(ValueError, match="destino"):
        reader.both(lambda: 1, fail)


# ─── Script SQL ──────────────────────────────────────────────────────────────


def test_mysql_modifies_a_column_once_with_its_whole_definition(tmp_path: Path) -> None:
    table = TableDiff(
        "t",
        "modified",
        column_diffs=(
            ColumnDiff("c", "type", "varchar(80)", "varchar(40)"),
            ColumnDiff("c", "nullable", "False", "True"),
        ),
        comment_diffs=(CommentDiff("t", "c", "nue'vo", "viejo"),),
        target_columns=(ColumnDefinition("c", "varchar(40)", default="'x'", comment="viejo", extra="INVISIBLE"),),
    )
    assert _statements(_sql(_diff("mariadb", table_diffs=(table,)), tmp_path, "mariadb")) == [
        "ALTER TABLE t MODIFY COLUMN c varchar(80) NOT NULL DEFAULT 'x' INVISIBLE COMMENT 'nue''vo';"
    ]


def test_mysql_without_the_target_definition_is_commented(tmp_path: Path) -> None:
    table = TableDiff("t", "modified", column_diffs=(ColumnDiff("c", "type", "INT", "TEXT"),))
    script = _sql(_diff("mysql", table_diffs=(table,)), tmp_path, "mysql")
    assert _statements(script) == []
    assert "-- ALTER TABLE t MODIFY COLUMN c INT;" in script


def test_sqlserver_alter_column_keeps_nullability_and_default(tmp_path: Path) -> None:
    table = TableDiff(
        "t",
        "modified",
        column_diffs=(ColumnDiff("c", "type", "varchar(80)", "varchar(40)"),),
        target_columns=(ColumnDefinition("c", "varchar(40)", nullable=False, default="('x')"),),
    )
    statements = _statements(_sql(_diff("sqlserver", table_diffs=(table,)), tmp_path, "sqlserver"))
    assert any(s.startswith("ALTER TABLE t ALTER COLUMN c varchar(80) NOT NULL;") for s in statements)
    assert statements[-1] == "ALTER TABLE t ADD CONSTRAINT [DF_t_c] DEFAULT ('x') FOR c;"


def _removed_fk(name: str, table: str, referred: str) -> ForeignKeyDiff:
    return ForeignKeyDiff(name, table, "removed", target_columns="x", target_referred_table=referred)


def test_drops_foreign_keys_first_and_tables_by_dependency(tmp_path: Path) -> None:
    diff = _diff(
        table_diffs=(
            TableDiff("a", "removed"),
            TableDiff("b", "removed", fk_diffs=(_removed_fk("fk_b", "b", "a"),)),
            TableDiff("c", "modified", fk_diffs=(_removed_fk("fk_c", "c", "a"),)),
        )
    )
    assert _statements(_sql(diff, tmp_path, "postgresql")) == [
        "ALTER TABLE b DROP CONSTRAINT IF EXISTS fk_b;",
        "ALTER TABLE c DROP CONSTRAINT IF EXISTS fk_c;",
        "DROP TABLE IF EXISTS b;",
        "DROP TABLE IF EXISTS a;",
    ]


def test_mariadb_generated_check_name_is_not_reused(tmp_path: Path) -> None:
    check = ConstraintDiff("CONSTRAINT_1", "t", "CHECK", "added", "(a > 1)")
    diff = _diff("mariadb", table_diffs=(TableDiff("t", "modified", constraint_diffs=(check,)),))
    assert _statements(_sql(diff, tmp_path, "mariadb")) == ["ALTER TABLE t ADD CHECK (a > 1);"]


def test_engine_specific_index_is_written_whole_or_commented(tmp_path: Path) -> None:
    index = IndexDiff(
        "i",
        "t",
        "modified",
        source_definition="CREATE INDEX i ON t USING btree (lower(a))",
        source_engine_specific=True,
        target_definition="CREATE INDEX i ON t USING btree (upper(a))",
        target_engine_specific=True,
    )
    table = TableDiff("t", "modified", index_diffs=(index,))
    assert _statements(_sql(_diff(table_diffs=(table,)), tmp_path, "postgresql")) == [
        "DROP INDEX IF EXISTS i;",
        "CREATE INDEX i ON t USING btree (lower(a));",
    ]
    other = _sql(_diff("mysql", "postgresql", table_diffs=(table,)), tmp_path, "mysql")
    assert _statements(other) == []  # tampoco se borra el del destino
    assert "-- CREATE INDEX i ON t USING btree (lower(a));" in other


def test_expressions_of_another_server_version_are_not_applied(tmp_path: Path) -> None:
    check = ConstraintDiff("ck", "t", "CHECK", "modified", "(a > 1)", "((a > 1))")
    diff = _diff(
        table_diffs=(TableDiff("t", "modified", constraint_diffs=(check,)),),
        not_compared=(NotCompared("EXPRESSIONS_OTHER_VERSION", "t", "16 / 17"),),
    )
    script = _sql(diff, tmp_path, "postgresql")
    assert _statements(script) == []
    assert "CHECK ck" in script


@pytest.mark.parametrize(
    ("dialect", "expected"),
    [
        (
            "postgresql",
            ["ALTER TABLE t DROP CONSTRAINT IF EXISTS ck;", "ALTER TABLE t ADD CONSTRAINT ck CHECK (a > 1);"],
        ),
        ("mysql", ["ALTER TABLE t DROP CHECK ck;", "ALTER TABLE t ADD CONSTRAINT ck CHECK (a > 1);"]),
    ],
)
def test_check_is_replaced(tmp_path: Path, dialect: str, expected: list[str]) -> None:
    check = ConstraintDiff("ck", "t", "CHECK", "modified", "(a > 1)", "(a > 2)")
    diff = _diff(dialect, table_diffs=(TableDiff("t", "modified", constraint_diffs=(check,)),))
    lines = _statements(_sql(diff, tmp_path, dialect))
    assert [line.replace(" IF EXISTS", "") for line in lines] == [e.replace(" IF EXISTS", "") for e in expected]


@pytest.mark.parametrize(
    ("dialect", "action", "expected"),
    [("oracle", "SET DEFAULT", ""), ("sqlserver", "RESTRICT", ""), ("postgresql", "RESTRICT", " ON DELETE RESTRICT")],
)
def test_fk_actions_the_engine_supports(tmp_path: Path, dialect: str, action: str, expected: str) -> None:
    fk = ForeignKeyDiff("f", "t", "added", "a", "", "p", "", "id", source_on_delete=action)
    diff = _diff(dialect, table_diffs=(TableDiff("t", "modified", fk_diffs=(fk,)),))
    script = _sql(diff, tmp_path, dialect)
    assert _statements(script) == [f"ALTER TABLE t ADD CONSTRAINT f FOREIGN KEY (a) REFERENCES p (id){expected};"]
    assert ("no admite ON DELETE SET DEFAULT" in script) is (action == "SET DEFAULT")


@pytest.mark.parametrize(
    ("dialect", "expected"),
    [
        ("mysql", ["DELIMITER $$", "CREATE FUNCTION f() BEGIN X; END$$", "DELIMITER ;"]),
        ("oracle", ["CREATE FUNCTION f() BEGIN X; END;", "/"]),
        ("sqlserver", ["GO", "CREATE FUNCTION f() BEGIN X; END", "GO"]),
    ],
)
def test_routine_uses_the_client_separator(tmp_path: Path, dialect: str, expected: list[str]) -> None:
    routine = RoutineDiff("f", "FUNCTION", "added", "CREATE FUNCTION f() BEGIN X; END")
    assert _statements(_sql(_diff(dialect, routine_diffs=(routine,)), tmp_path, dialect)) == expected


def test_sqlserver_views_go_in_their_own_batch_with_the_original_text(tmp_path: Path) -> None:
    ddl = "CREATE VIEW v (Uno) AS\nSELECT 'A  b' AS x"
    script = _sql(_diff("sqlserver", view_diffs=(ViewDiff("v", "added", ddl),)), tmp_path, "sqlserver")
    assert _statements(script) == ["GO", *ddl.splitlines(), "GO"]


def test_new_column_of_another_engine_with_identity_and_generated() -> None:
    column = ColumnDefinition("id", "INT", nullable=False, identity="always", identity_start=5, identity_increment=2)
    assert render_definition(column, "sqlserver") == "INT IDENTITY(5,2) NOT NULL"
    assert render_definition(column, "mysql") == "INT NOT NULL AUTO_INCREMENT"
    assert (
        render_definition(column, "oracle") == "INT GENERATED ALWAYS AS IDENTITY (START WITH 5 INCREMENT BY 2) NOT NULL"
    )
    generated = ColumnDefinition("g", "INT", generated="(a + 1) STORED")
    assert render_definition(generated, "sqlserver") == "AS (a + 1) PERSISTED"


# ─── Informes ────────────────────────────────────────────────────────────────

REPORT = _diff(
    table_diffs=(
        TableDiff("t", "modified", constraint_diffs=(ConstraintDiff("ck_x", "t", "CHECK", "added", "(a > 1)"),)),
    ),
    view_diffs=(
        ViewDiff(
            "v",
            "modified",
            "CREATE SQL SECURITY DEFINER VIEW v AS SELECT 1",
            "CREATE SQL SECURITY INVOKER VIEW v AS SELECT 1",
        ),
    ),
    not_compared=(NotCompared("NAME_CASE_COLLISION", "T1, <t1>\nDROP TABLE x;"),),
)


def _text_of(path: Path) -> str:
    if path.suffix == ".docx":
        from docx import Document

        doc = Document(str(path))
        cells = [c.text for t in doc.tables for row in t.rows for c in row.cells]
        return "\n".join([*(p.text for p in doc.paragraphs), *cells])
    if path.suffix == ".xlsx":
        from openpyxl import load_workbook

        return "\n".join(str(c) for ws in load_workbook(path) for row in ws.iter_rows(values_only=True) for c in row)
    return path.read_text(encoding="utf-8")


@pytest.mark.parametrize("locale", ["es", "en"])
@pytest.mark.parametrize(
    ("reporter", "suffix"),
    [(MarkdownDiffReporter, "md"), (HtmlDiffReporter, "html"), (ExcelDiffReporter, "xlsx"), (WordDiffReporter, "docx")],
)
def test_reports_show_constraints_and_what_was_not_compared(
    tmp_path: Path, reporter: Any, suffix: str, locale: str
) -> None:
    output = tmp_path / f"diff.{suffix}"
    reporter(translator=Translator(locale)).render(REPORT, output)
    text = _text_of(output)
    assert "ck_x" in text
    assert "INVOKER" in text  # la única diferencia de la vista
    assert "T1, " in text
    assert "<t1>" not in text or suffix not in ("html",)
    assert ("No comparado" if locale == "es" else "Not compared") in text


def test_script_header_lists_what_was_not_compared_as_comments(tmp_path: Path) -> None:
    script = _sql(_diff(not_compared=REPORT.not_compared), tmp_path, "postgresql")
    assert "DROP TABLE x" in script
    assert _statements(script) == []


def test_every_not_compared_code_has_text() -> None:
    from typing import get_args, get_type_hints

    codes = get_args(get_type_hints(NotCompared)["code"])
    for locale in ("es", "en"):
        for code in codes:
            assert Translator(locale).t(f"comparar.not_compared.{code}", object="o", detail="d")


def test_new_fields_survive_json() -> None:
    assert SchemaDiff.from_dict(REPORT.to_dict()) == REPORT


def test_a_foreign_key_that_changes_its_referenced_column_shows_it() -> None:
    """Los informes mostraban ``cod → p`` en los dos lados (11.2.0)."""
    sides = {"source_referred_table": "p", "target_referred_table": "p"}
    changed = ForeignKeyDiff("f", "h", "modified", source_referred_columns="id", target_referred_columns="cod", **sides)
    same = ForeignKeyDiff("f", "h", "modified", source_referred_columns="id", target_referred_columns="id", **sides)

    assert (changed.source_reference, changed.target_reference) == ("p (id)", "p (cod)")
    assert (same.source_reference, same.target_reference) == ("p", "p")
