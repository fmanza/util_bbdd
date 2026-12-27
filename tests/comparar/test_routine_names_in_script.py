"""Nombres de rutina con paréntesis o comillas en el script de PostgreSQL (11.0.2).

Hasta la 11.0.1 el script partía el nombre por el primer ``(`` y no citaba lo que seguía: el nombre de una función del
catálogo podía añadir sentencias al script.
"""

from __future__ import annotations

import json
import re

from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from util_bbdd.comparar import ConstraintDiff, RoutineDiff, SchemaComparator, SchemaDiff, TableDiff
from util_bbdd.comparar.reporters import SqlDiffReporter
from util_bbdd.metadata.model import RoutineMeta

pytestmark = pytest.mark.unit

_HOSTILE = "f(); DROP TABLE clientes; --"


def _function(name: str, arguments: str = "") -> RoutineMeta:
    return RoutineMeta(name, "FUNCTION", signature=arguments, definition=f"CREATE FUNCTION {name}({arguments}) …")


def _compare(
    monkeypatch: pytest.MonkeyPatch, source: tuple[RoutineMeta, ...], target: tuple[RoutineMeta, ...]
) -> SchemaDiff:
    """Compara dos schemas de PostgreSQL que solo tienen rutinas, leídas como en el catálogo real."""
    routines = {"source": source, "target": target}
    monkeypatch.setattr(
        "util_bbdd.comparar.comparator.schema_routines", lambda inspector, schema: routines[inspector.side]
    )
    sides = []
    for side in routines:
        inspector = MagicMock(side=side)
        inspector.engine.dialect.name = "postgresql"
        inspector.engine.url = None
        sides.append(inspector)
    return SchemaComparator().compare(*sides, include_tables=False, include_views=False, include_routines=True)


def _drops(diff: SchemaDiff, tmp_path: Path) -> list[str]:
    script = SqlDiffReporter("postgresql").render(diff, tmp_path / "diff.sql").read_text(encoding="utf-8")
    return [line for line in script.splitlines() if re.match(r"\s*DROP ", line)]


@pytest.mark.parametrize(
    ("name", "quoted"),
    [
        (_HOSTILE, '"f(); DROP TABLE clientes; --"'),
        ("f(integer)", '"f(integer)"'),
        ('a"(b', '"a""(b"'),
        ("calcula", "calcula"),
    ],
)
def test_a_name_with_parentheses_is_quoted_whole(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, name: str, quoted: str
) -> None:
    diff = _compare(monkeypatch, (), (_function(name, "a integer"),))
    assert _drops(diff, tmp_path) == [f"DROP FUNCTION IF EXISTS {quoted};"]


def test_overloads_keep_their_arguments(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    target = (
        _function(_HOSTILE),
        _function(_HOSTILE, 'a "t(1)"'),
        _function("f"),
        _function("f", "a integer"),
        _function("f", "a text"),
    )
    diff = _compare(monkeypatch, (_function("f", "a text"),), target)
    assert sorted(_drops(diff, tmp_path)) == [
        'DROP FUNCTION IF EXISTS "f(); DROP TABLE clientes; --"();',
        'DROP FUNCTION IF EXISTS "f(); DROP TABLE clientes; --"(a "t(1)");',
        "DROP FUNCTION IF EXISTS f();",
        "DROP FUNCTION IF EXISTS f(a integer);",
    ]
    # El nombre que se muestra en los informes no cambia, y el diff guardado conserva los argumentos aparte
    assert {rd.routine_name for rd in diff.routine_diffs} >= {"f()", "f(a integer)"}
    assert SchemaDiff.from_dict(json.loads(json.dumps(diff.to_dict()))) == diff


def test_a_diff_without_separate_arguments_adds_no_sql(tmp_path: Path) -> None:
    """Un diff guardado con la 11.0.1, o hecho a mano: sin los argumentos aparte, todo es el nombre."""
    diff = SchemaDiff("a", "b", source_engine="postgresql", target_engine="postgresql",
                      routine_diffs=(RoutineDiff(_HOSTILE, "FUNCTION", "removed"),))  # fmt: skip
    assert _drops(diff, tmp_path) == ['DROP FUNCTION IF EXISTS "f(); DROP TABLE clientes; --";']


def test_a_new_function_with_parentheses_goes_before_the_check_that_calls_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    names = ("a", "z(1)")
    bodies = {"a": "SELECT 1", "z(1)": "SELECT 1"}
    routines = tuple(
        RoutineMeta(n, "FUNCTION", definition=f'CREATE FUNCTION "{n}"() RETURNS int LANGUAGE sql AS $$ {bodies[n]} $$')
        for n in names
    )
    check = ConstraintDiff("ck", "t", "CHECK", "added", source_definition='("z(1)"() > 0)')
    diff = replace(
        _compare(monkeypatch, routines, ()),
        source_engine="postgresql",
        target_engine="postgresql",
        table_diffs=(TableDiff("t", "modified", constraint_diffs=(check,)),),
    )
    script = SqlDiffReporter("postgresql").render(diff, tmp_path / "diff.sql").read_text(encoding="utf-8")
    assert re.findall(r'^CREATE FUNCTION ("[^"]+")|ADD CONSTRAINT (ck)', script, re.MULTILINE) == [
        ('"z(1)"', ""),
        ("", "ck"),
        ('"a"', ""),
    ]
