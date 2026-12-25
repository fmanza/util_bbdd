"""META-1 en ``comparar``: lo que el catálogo no deja leer (``<expresión>``) no es una diferencia ni una sentencia.

El caso real es SQL Server sin ``VIEW DEFINITION``: ``tests/integration/metadata/sqlserver/test_without_view_definition.py``.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from sqlalchemy import types as sqltypes

from util_bbdd.comparar import (
    ColumnDefinition,
    ColumnDiff,
    ConstraintDiff,
    IndexDiff,
    NotCompared,
    SchemaComparator,
    SchemaDiff,
    TableDiff,
)
from util_bbdd.comparar._columns import is_unread
from util_bbdd.comparar._constraints import compare_checks
from util_bbdd.comparar._indexes import index_info
from util_bbdd.comparar._sides import Side
from util_bbdd.comparar.comparator import _TableColumns
from util_bbdd.comparar.reporters import SqlDiffReporter
from util_bbdd.metadata.model import UNKNOWN_EXPRESSION as UNREAD, CheckMeta, IndexMeta

pytestmark = pytest.mark.unit


def _side(*checks: CheckMeta, engine: str = "sqlserver") -> Side:
    return cast(Side, SimpleNamespace(engine=engine, own_schema="dbo", checks=lambda _table: checks))


def test_the_mark_inside_a_literal_is_user_text() -> None:
    assert is_unread(UNREAD)
    assert is_unread(f"({UNREAD}) STORED")
    assert not is_unread(f"('{UNREAD}')")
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
        [info(*source)], [info(*target)], "t", "t", same_engine=True, notes=notes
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
