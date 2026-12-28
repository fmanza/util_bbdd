"""META-1 en ``comparar``: lo que el catálogo no deja leer (``<expresión>``) no es una diferencia ni una sentencia.

El caso real es SQL Server sin ``VIEW DEFINITION``: ``tests/integration/metadata/sqlserver/test_without_view_definition.py``.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import MagicMock

import pytest

from sqlalchemy import types as sqltypes

from util_bbdd.comparar import (
    ColumnDefinition,
    ColumnDiff,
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
from util_bbdd.comparar._columns import is_unread
from util_bbdd.comparar._constraints import compare_checks
from util_bbdd.comparar._indexes import index_info
from util_bbdd.comparar._sides import Side
from util_bbdd.comparar.comparator import _TableColumns
from util_bbdd.comparar.reporters import SqlDiffReporter
from util_bbdd.metadata.model import UNKNOWN_EXPRESSION as UNREAD, CheckMeta, IndexMeta, Kind, SchemaSnapshot

pytestmark = pytest.mark.unit


def _side(*checks: CheckMeta, engine: str = "sqlserver") -> Side:
    dialect = SimpleNamespace(name={"sqlserver": "mssql"}.get(engine, engine))
    side = Side(cast(Any, SimpleNamespace(dialect=dialect, default_schema_name="dbo")), None)
    side.details = SchemaSnapshot(engine, "dbo", {Kind.CHECKS: checks})
    return side


def test_the_mark_inside_a_literal_is_user_text() -> None:
    assert is_unread(UNREAD)
    assert is_unread(f"({UNREAD}) STORED")
    assert not is_unread(f"('{UNREAD}')")
    assert not is_unread(f"('sin {UNREAD}, no''s')")
    assert not is_unread(f"ARRAY['{UNREAD}'::text]")
    assert is_unread(f"ALTER TABLE [it's] ADD [o'k] AS ({UNREAD})")  # las comillas son de los nombres
    assert not is_unread("((1))")


# ─── Columnas ────────────────────────────────────────────────────────────────


def _computed(text: str, *, persisted: bool = False) -> dict[str, Any]:
    return {"computed": {"sqltext": text, "persisted": persisted}}


@pytest.mark.parametrize(
    ("source", "target", "changed", "noted"),
    [
        ({"default": UNREAD}, {"default": "((1))"}, [], True),
        ({"default": "((1))"}, {"default": UNREAD}, [], True),
        ({"default": UNREAD}, {"default": UNREAD}, [], True),  # las dos sin leer: tampoco se sabe
        ({"default": UNREAD}, {}, ["default"], False),  # que uno tenga y el otro no, sí se sabe
        ({}, {"default": UNREAD}, ["default"], False),
        ({"default": "((1))"}, {"default": "((2))"}, ["default"], False),
        (_computed(UNREAD), _computed("([a]+[b])"), [], True),
        (_computed(UNREAD), {}, ["generated"], False),
        (_computed(UNREAD, persisted=True), _computed("([a]+[b])"), ["generated"], True),
    ],
)
@pytest.mark.parametrize("engines", [("sqlserver", "sqlserver"), ("sqlserver", "postgresql")])
def test_columns(
    source: dict[str, Any], target: dict[str, Any], changed: list[str], noted: bool, engines: tuple[str, str]
) -> None:
    if engines[0] != engines[1] and source.get("computed", {}).get("persisted"):
        changed = []  # entre motores distintos solo se compara que exista
    column = {"name": "c", "type": sqltypes.Integer(), "nullable": True}
    sides = [_side(engine=engine) for engine in engines]
    notes: list[NotCompared] = []

    diffs = SchemaComparator()._diff_common_column(
        _TableColumns(sides[0], sides[1], "t", {}, {}),
        cast(Any, {**column, **source}),
        cast(Any, {**column, **target}),
        notes,
    )

    assert [d.attribute for d in diffs] == changed
    assert (NotCompared("DEFINITION_UNAVAILABLE", "t.c") in notes) is noted


# ─── CHECK ───────────────────────────────────────────────────────────────────


def _checks(source: list[CheckMeta], target: list[CheckMeta]) -> tuple[list[tuple[str, str]], list[str]]:
    diffs, _, unread = compare_checks(_side(*source), _side(*target), "t", "t", ([], []))
    return [(d.status, d.constraint_name) for d in diffs], unread


def test_named_check_is_not_compared() -> None:
    unread, read = CheckMeta("t", "ck", UNREAD), CheckMeta("t", "ck", "([a]>(0))")
    assert _checks([unread], [read]) == ([], ["ck"])
    assert _checks([read], [unread]) == ([], ["ck"])
    assert _checks([unread], []) == ([("added", "ck")], [])
    assert _checks([], [unread]) == ([("removed", "ck")], [])


def test_generated_names_are_paired_by_count() -> None:
    """El nombre que pone SQL Server cambia en cada base: sin la condición, solo se sabe cuántos hay."""
    source = [CheckMeta("t", "CK__t__a__11111111", UNREAD)]
    first, second = CheckMeta("t", "CK__t__a__AAAAAAAA", "([a]>(0))"), CheckMeta("t", "CK__t__b__BBBBBBBB", "([b]>(0))")
    assert _checks(source, [first]) == ([], ["CK__t__a__11111111"])
    # Sobra uno, pero no se sabe cuál: quitarlo podría borrar el que sí está en el origen
    assert _checks(source, [first, second]) == ([], ["CK__t__a__11111111", second.name])
    assert _checks([], [first]) == ([("removed", first.name)], [])


# ─── Índices ─────────────────────────────────────────────────────────────────


def _indexes(source: tuple[str, str | None], target: tuple[str, str | None]) -> tuple[list[str], list[str]]:
    def info(column: str, predicate: str | None) -> Any:
        return index_info(
            {"name": "ix", "unique": False, "column_names": [column]},
            IndexMeta("t", "ix", (column,), False, False, "NONCLUSTERED", predicate),
            table="t",
            columns=["a", "b"],
            engine="sqlserver",
            schema="dbo",
            quote=lambda name: name,
        )

    notes: list[NotCompared] = []
    diffs = SchemaComparator()._compare_indices(
        [info(*source)], [info(*target)], "t", "t", same_engine=True, notes=notes, renamed=[]
    )
    return [d.status for d in diffs], [n.object_name for n in notes]


def test_index_predicate_is_not_compared_but_the_rest_is() -> None:
    assert _indexes(("a", UNREAD), ("a", "([a]>(1))")) == ([], ["t.ix"])
    assert _indexes(("a", UNREAD), ("a", UNREAD)) == ([], ["t.ix"])
    assert _indexes(("a", UNREAD), ("b", "([a]>(1))")) == (["modified"], ["t.ix"])
    assert _indexes(("a", UNREAD), ("a", None)) == (["modified"], [])
    assert _indexes(("a", "([a]>(1))"), ("a", "([a]>(2))")) == (["modified"], [])


# ─── Script ──────────────────────────────────────────────────────────────────


def _script(tmp_path: Path, table: TableDiff, target: str = "sqlserver") -> tuple[str, list[str]]:
    """El script y sus líneas que se ejecutan."""
    output = tmp_path / "diff.sql"
    diff = SchemaDiff("a", "b", (table,), source_engine="sqlserver", target_engine=target)
    SqlDiffReporter(dialect=target).render(diff, output)
    script = output.read_text(encoding="utf-8")
    return script, [line for line in script.splitlines() if line and not line.startswith("--")]


@pytest.mark.parametrize("target", ["sqlserver", "postgresql", "mysql", "mariadb", "oracle", "sqlite", "generic"])
def test_unread_default_is_commented_out(tmp_path: Path, target: str) -> None:
    current = ColumnDefinition("c", "int", True)
    table = TableDiff("t", "modified", (ColumnDiff("c", "default", UNREAD, ""),), target_columns=(current,))
    script, executable = _script(tmp_path, table, target)
    assert UNREAD in script
    assert not any(UNREAD in line for line in executable)


def test_default_of_the_target_that_could_not_be_read_is_not_dropped(tmp_path: Path) -> None:
    """Cambiar el tipo obliga a quitar el DEFAULT y volver a crearlo: sin su texto, no se toca nada."""
    current = ColumnDefinition("c", "int", True, default=UNREAD)
    table = TableDiff("t", "modified", (ColumnDiff("c", "type", "bigint", "int"),), target_columns=(current,))
    script, executable = _script(tmp_path, table)
    assert "ALTER COLUMN" in script
    assert "DROP CONSTRAINT" in script
    assert not any("ALTER" in line or "DROP" in line or "DECLARE" in line for line in executable)


def test_unread_check_and_index_are_commented_out(tmp_path: Path) -> None:
    index = IndexDiff(
        "ix",
        "t",
        "modified",
        source_columns="a",
        target_columns="b",
        source_definition=f"CREATE INDEX ix ON t (a) WHERE {UNREAD}",
        target_definition="CREATE INDEX ix ON t (b)",
        source_engine_specific=True,
    )
    check = ConstraintDiff("ck", "t", "CHECK", "added", f"({UNREAD})")
    script, executable = _script(tmp_path, TableDiff("t", "modified", index_diffs=(index,), constraint_diffs=(check,)))
    assert f"-- CREATE INDEX ix ON t (a) WHERE {UNREAD};" in script
    assert f"CHECK ({UNREAD});" in script
    assert executable == []  # tampoco se borra el índice que hay


#: No se pueden cambiar la calculada ``v`` ni el tipo de ``b``, que tiene un DEFAULT; de ``d`` solo falta el DEFAULT
_UNREAD_COLUMNS = (
    ColumnDiff("w", "generated", "([b]+(1)) VIRTUAL", "([a]+(1)) VIRTUAL"),
    ColumnDiff("v", "generated", f"({UNREAD}) VIRTUAL", "([a]+(1)) VIRTUAL"),
    ColumnDiff("b", "type", "bigint", "int"),
    ColumnDiff("c", "default", "((1))", ""),
    ColumnDiff("d", "default", UNREAD, ""),
)
_TARGET_COLUMNS = (ColumnDefinition("b", "int", True, default=UNREAD),)


def _index(name: str, columns: str) -> IndexDiff:
    return IndexDiff(name, "t", "modified", source_columns=columns, target_columns="z")


def _fk(name: str, columns: str, referred: str = "p", referred_columns: str = "id") -> ForeignKeyDiff:
    return ForeignKeyDiff(
        name,
        "t",
        "modified",
        source_columns=columns,
        target_columns=columns,
        source_referred_table=referred,
        target_referred_table="old",
        source_referred_columns=referred_columns,
        target_referred_columns="id",
    )


def _check(name: str, text: str) -> ConstraintDiff:
    return ConstraintDiff(name, "t", "CHECK", "modified", text, "([z]>(0))")


def test_what_uses_an_unread_column_is_not_dropped(tmp_path: Path) -> None:
    """El script no quita un índice, un CHECK o una FK si no va a poder crearlos otra vez."""
    table = TableDiff(
        "t",
        "modified",
        _UNREAD_COLUMNS,
        index_diffs=(_index("ix_v", "a, V"), _index("ix_w", "w"), _index("ix_c", "c"), _index("ix_d", "d")),
        constraint_diffs=(_check("ck_b", "([b]>(0))"), _check("ck_c", "([c]>(0) AND [bb]>(0))")),
        fk_diffs=(_fk("fk_b", "b"), _fk("fk_c", "c")),
        target_columns=_TARGET_COLUMNS,
    )
    script, executable = _script(tmp_path, table)
    assert not any("DROP COLUMN w" in line for line in executable)  # ``w`` usa ``b``
    for name in ("ix_v", "ix_w", "ck_b", "fk_b"):
        assert not any(name in line for line in executable), name
        commented = [line for line in script.splitlines() if name in line]
        assert [("DROP" in line, line.startswith("--")) for line in commented] == [(True, True), (False, True)], name
    for name in ("ix_c", "ix_d", "ck_c", "fk_c"):
        assert ["DROP" in line for line in executable if name in line] == [True, False], name


def test_foreign_key_of_another_table_to_an_unread_column(tmp_path: Path) -> None:
    """La tabla con la columna sin leer puede ir después de la que la referencia."""
    child = TableDiff("a_child", "modified", fk_diffs=(_fk("fk", "x", "t", "v"),))
    parent = TableDiff("t", "modified", _UNREAD_COLUMNS, target_columns=_TARGET_COLUMNS)
    output = tmp_path / "diff.sql"
    diff = SchemaDiff("a", "b", (child, parent), source_engine="sqlserver", target_engine="sqlserver")
    SqlDiffReporter(dialect="sqlserver").render(diff, output)
    lines = [line for line in output.read_text(encoding="utf-8").splitlines() if "CONSTRAINT fk" in line]
    assert len(lines) == 2
    assert all(line.startswith("-- ALTER") for line in lines)


def test_foreign_key_of_a_new_table_to_an_unread_one_is_commented_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    columns = {"p": [{"name": "id", "type": sqltypes.Integer(), "nullable": False, "default": UNREAD}]}
    columns["t"] = [{"name": "id", "type": sqltypes.Integer(), "nullable": False}]
    columns["free"] = columns["t"]
    fk = {"name": "fk", "constrained_columns": ["id"], "referred_table": "p", "referred_columns": ["id"]}
    inspector = MagicMock()
    inspector.dialect.name = "sqlserver"
    inspector.get_columns.side_effect = lambda table, **_: columns[table]
    inspector.get_pk_constraint.return_value = {}
    inspector.get_indexes.return_value = []
    inspector.get_foreign_keys.side_effect = lambda table, **_: [fk] if table == "t" else []
    monkeypatch.setattr("util_bbdd.comparar.reporters._sql_source.schema_details", lambda *_a, **_k: None)
    output = tmp_path / "diff.sql"
    changed = TableDiff("z", "modified", fk_diffs=(_fk("fk_z", "x", "p"),))
    diff = SchemaDiff("a", "b", (*(TableDiff(name, "added") for name in ("free", "p", "t")), changed))
    SqlDiffReporter(dialect="sqlserver", source_inspector=inspector).render(diff, output)
    executable = [line for line in output.read_text(encoding="utf-8").splitlines() if not line.startswith("--")]
    # La tabla se crea: su clave foránea va aparte, al final del script (11.2.0)
    assert [line for line in executable if "CREATE TABLE" in line] == ["CREATE TABLE free (", "CREATE TABLE t ("]
    assert not any("FOREIGN KEY" in line for line in executable)
    assert not any("fk_z" in line for line in executable)


@pytest.mark.parametrize(
    ("body", "executed"),
    [
        ("SELECT a, B FROM dbo.t", False),
        ("SELECT a FROM t", True),
        ("SELECT b FROM other", True),
        ("SELECT id FROM t WHERE bb = 1", True),
    ],
)
def test_views_and_routines_that_use_an_unread_column_are_kept(tmp_path: Path, body: str, executed: bool) -> None:
    """La columna de la que dependen no está en el destino: crearlas fallaría."""
    view = ViewDiff("vw", "modified", f"-- mi vista\nCREATE VIEW vw AS\n{body}", "CREATE VIEW vw AS SELECT 1 x")
    routine = RoutineDiff(
        "p", "PROCEDURE", "modified", f"CREATE PROCEDURE p AS\n{body}", "CREATE PROCEDURE p AS SELECT 1"
    )
    table = TableDiff("t", "modified", _UNREAD_COLUMNS, target_columns=_TARGET_COLUMNS)
    output = tmp_path / "diff.sql"
    diff = SchemaDiff("a", "b", (table,), (view,), (routine,), source_engine="sqlserver", target_engine="sqlserver")
    SqlDiffReporter(dialect="sqlserver").render(diff, output)
    script = output.read_text(encoding="utf-8")
    lines = [line for line in script.splitlines() if not line.startswith("--")]
    for text in ("CREATE OR ALTER VIEW", "CREATE OR ALTER PROCEDURE", body):
        assert text in script
        assert any(text in line for line in lines) is executed, text


def test_new_computed_column_that_uses_an_unread_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """``x`` usa ``w`` y ``w`` usa ``b``: no se crea ninguna, ni se toca el índice que las necesita."""

    def computed(name: str, expression: str) -> dict[str, Any]:
        return {"name": name, "type": sqltypes.Integer(), "nullable": True, **_computed(expression)}

    inspector = MagicMock()
    inspector.dialect.name = "mssql"
    inspector.get_columns.return_value = [
        computed("x", "([w]+(1))"),
        computed("w", "([b]+(1))"),
        {"name": "b", "type": sqltypes.Integer(), "nullable": True, "default": UNREAD},
        computed("y", "([a]+(1))"),
    ]
    monkeypatch.setattr("util_bbdd.comparar.reporters._sql_source.schema_details", lambda *_a, **_k: None)
    added = tuple(ColumnDiff(name, "existence", "exists", "missing") for name in "xwby")
    table = TableDiff("t", "modified", added, index_diffs=(_index("ix", "a, x"),))
    output = tmp_path / "diff.sql"
    diff = SchemaDiff("a", "b", (table,), source_engine="sqlserver", target_engine="sqlserver")
    SqlDiffReporter("sqlserver", inspector).render(diff, output)
    executable = [
        line for line in output.read_text(encoding="utf-8").splitlines() if line and not line.startswith("--")
    ]
    assert [line.split(" AS")[0] for line in executable] == ["ALTER TABLE t ADD y"]
