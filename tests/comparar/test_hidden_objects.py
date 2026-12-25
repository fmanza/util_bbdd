"""Lo que el usuario de un lado no puede ver no es una diferencia ni un ``DROP`` (10.5.0).

Los permisos reales de cada motor: ``tests/integration/test_comparar_hidden_objects.py``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from sqlalchemy import Inspector, create_engine, inspect

from util_bbdd._core.i18n import Translator
from util_bbdd.comparar import NotCompared, SchemaComparator, SchemaDiff, comparator
from util_bbdd.comparar.reporters import SqlDiffReporter
from util_bbdd.comparar.reporters._base import not_compared_texts
from util_bbdd.metadata.visibility import COMPLETE, UNKNOWN, SchemaVisibility

pytestmark = pytest.mark.unit

FULL = (
    "CREATE TABLE parent (id INTEGER PRIMARY KEY)",
    "CREATE TABLE child (id INTEGER PRIMARY KEY, p INTEGER, CONSTRAINT fk_p FOREIGN KEY (p) REFERENCES parent (id))",
    "CREATE VIEW v AS SELECT id FROM child",
)
#: Lo que enseña el catálogo a quien solo tiene permiso sobre ``child``
PARTIAL = ("CREATE TABLE child (id INTEGER PRIMARY KEY, p INTEGER)",)


def _inspector(statements: tuple[str, ...]) -> Inspector:
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        for statement in statements:
            conn.exec_driver_sql(statement)
    return inspect(engine)


def _compare(
    monkeypatch: pytest.MonkeyPatch,
    source: tuple[tuple[str, ...], SchemaVisibility],
    target: tuple[tuple[str, ...], SchemaVisibility],
) -> SchemaDiff:
    left, right = _inspector(source[0]), _inspector(target[0])
    sees = {id(left): source[1], id(right): target[1]}
    monkeypatch.setattr(comparator, "schema_visibility", lambda insp, _schema, **_kwargs: sees[id(insp)])
    return SchemaComparator().compare(left, right, include_views=True)


def _script(diff: SchemaDiff, path: Path) -> str:
    return SqlDiffReporter(dialect="sqlserver").render(diff, path / "s.sql").read_text(encoding="utf-8")


LIMITED = SchemaVisibility(tables=False, routines=False, hidden_fks=(("CHILD", "FK_P"),))
NOTES = {
    NotCompared("OBJECTS_NOT_VISIBLE", "parent", "TABLES"),
    NotCompared("OBJECTS_NOT_VISIBLE", "v", "VIEWS"),
    NotCompared("DEFINITION_UNAVAILABLE", "child.FK_P"),
}


def test_hidden_in_source_is_not_removed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    diff = _compare(monkeypatch, (PARTIAL, LIMITED), (FULL, COMPLETE))
    assert not diff.has_differences
    assert set(diff.not_compared) == NOTES
    script = _script(diff, tmp_path)
    assert "DROP" not in script
    assert "parent" in script  # en la cabecera


def test_hidden_in_target_is_not_added(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    diff = _compare(monkeypatch, (FULL, COMPLETE), (PARTIAL, LIMITED))
    assert not diff.has_differences
    assert set(diff.not_compared) == NOTES
    assert "CREATE" not in _script(diff, tmp_path)


def test_only_the_side_that_may_be_hiding_is_doubtful(monkeypatch: pytest.MonkeyPatch) -> None:
    """El origen ve menos: lo que solo tiene él falta de verdad en el destino."""
    extra = (*PARTIAL, "CREATE TABLE extra (id INTEGER)")
    diff = _compare(monkeypatch, (extra, LIMITED), (FULL, COMPLETE))
    assert [(d.table_name, d.status) for d in diff.table_diffs] == [("extra", "added")]


def test_real_differences_with_full_visibility(monkeypatch: pytest.MonkeyPatch) -> None:
    diff = _compare(monkeypatch, (PARTIAL, COMPLETE), (FULL, COMPLETE))
    assert {(d.table_name, d.status) for d in diff.table_diffs} == {("parent", "removed"), ("child", "modified")}
    assert [(d.view_name, d.status) for d in diff.view_diffs] == [("v", "removed")]
    assert diff.not_compared == ()


def test_other_fk_of_the_same_table_is_still_a_difference(monkeypatch: pytest.MonkeyPatch) -> None:
    sees = SchemaVisibility(hidden_fks=(("child", "fk_otra"),))
    diff = _compare(monkeypatch, (PARTIAL, sees), (FULL, COMPLETE))
    (child,) = [d for d in diff.table_diffs if d.table_name == "child"]
    assert [(fk.fk_name, fk.status) for fk in child.fk_diffs] == [("fk_p", "removed")]


def test_fk_with_a_generated_name_matches_any_hidden_generated_one(monkeypatch: pytest.MonkeyPatch) -> None:
    full = (FULL[0], FULL[1].replace("fk_p", "FK__child__p__0A1B2C3D"))
    sees = SchemaVisibility(hidden_fks=(("child", "FK__child__p__4E5F6071"),))
    diff = _compare(monkeypatch, ((full[0], *PARTIAL), sees), (full, COMPLETE))
    assert not diff.has_differences
    assert diff.not_compared == (NotCompared("DEFINITION_UNAVAILABLE", "child.FK__child__p__4E5F6071"),)


@pytest.mark.parametrize("name", ["child_p_fkey", "child_ibfk_1"])
def test_generated_names_of_other_engines(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    """Oracle limitado frente a PostgreSQL o MySQL, en los dos sentidos."""
    full, sees = (FULL[0], FULL[1].replace("fk_p", name)), SchemaVisibility(hidden_fks=(("CHILD", "SYS_C0012"),))
    partial = ((full[0], *PARTIAL), sees)
    assert not _compare(monkeypatch, partial, (full, COMPLETE)).has_differences
    assert not _compare(monkeypatch, (full, COMPLETE), partial).has_differences


def test_fk_whose_actions_cannot_be_read(monkeypatch: pytest.MonkeyPatch) -> None:
    """MariaDB con solo ``SELECT``: la FK se ve, sin su ``ON DELETE``."""
    cascade = (FULL[0], FULL[1].replace("(id))", "(id) ON DELETE CASCADE)"))
    sees = SchemaVisibility(hidden_fks=(("child", "fk_p"),))
    diff = _compare(monkeypatch, (FULL[:2], sees), (cascade, COMPLETE))
    assert not diff.has_differences
    assert diff.not_compared == (NotCompared("DEFINITION_UNAVAILABLE", "child.fk_p"),)
    assert _compare(monkeypatch, (FULL[:2], COMPLETE), (cascade, COMPLETE)).has_differences


def test_new_table_with_a_hidden_fk_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    diff = _compare(monkeypatch, (PARTIAL, LIMITED), ((), COMPLETE))
    assert [(d.table_name, d.status) for d in diff.table_diffs] == [("child", "added")]
    assert NotCompared("DEFINITION_UNAVAILABLE", "child.FK_P") in diff.not_compared


def test_table_with_hidden_columns_is_not_compared(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """MySQL y MariaDB ocultan las columnas sin permiso: no se quitan, ni sus índices."""
    full = (
        "CREATE TABLE t (id INTEGER PRIMARY KEY, x INTEGER)",
        "CREATE INDEX ix ON t (x)",
        "CREATE TABLE u (a INTEGER)",
    )
    partial = ("CREATE TABLE t (id INTEGER PRIMARY KEY)", "CREATE TABLE u (b INTEGER)")
    sees = SchemaVisibility(columns=False, full_tables=frozenset({"u"}))
    diff = _compare(monkeypatch, (partial, sees), (full, COMPLETE))
    assert [d.table_name for d in diff.table_diffs] == ["u"]  # de esta ve todas las columnas
    assert diff.not_compared == (NotCompared("DEFINITION_UNAVAILABLE", "t"),)
    assert "ix" not in _script(diff, tmp_path)


def _routines(monkeypatch: pytest.MonkeyPatch, source_sees: SchemaVisibility) -> SchemaDiff:
    left, right = _inspector(()), _inspector(())
    found: dict[int, list[dict[str, Any]]] = {
        id(left): [],
        id(right): [{"name": "p1", "type": "PROCEDURE", "definition": "CREATE PROCEDURE p1 AS SELECT 1"}],
    }
    monkeypatch.setitem(SchemaComparator._ROUTINE_FETCHERS, "sqlite", lambda insp, _schema: found[id(insp)])
    monkeypatch.setattr(
        comparator, "schema_visibility", lambda insp, _schema, **_kw: source_sees if insp is left else COMPLETE
    )
    return SchemaComparator().compare(left, right, include_tables=False, include_routines=True)


def test_hidden_routine_is_not_removed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    diff = _routines(monkeypatch, SchemaVisibility(tables=True, routines=False))
    assert diff.routine_diffs == ()
    assert diff.not_compared == (NotCompared("OBJECTS_NOT_VISIBLE", "p1", "ROUTINES"),)
    assert "DROP" not in _script(diff, tmp_path)


def test_missing_routine_is_removed(monkeypatch: pytest.MonkeyPatch) -> None:
    diff = _routines(monkeypatch, COMPLETE)
    assert [(d.routine_name, d.status) for d in diff.routine_diffs] == [("p1", "removed")]


@pytest.mark.parametrize("locale", ["es", "en"])
def test_note_without_names_has_its_own_text(monkeypatch: pytest.MonkeyPatch, locale: str) -> None:
    """Los dos lados ven lo mismo, pero puede faltar algo que ninguno enseña."""
    diff = _compare(monkeypatch, (PARTIAL, UNKNOWN), (PARTIAL, UNKNOWN))
    assert not diff.has_differences
    assert diff.not_compared == tuple(NotCompared("OBJECTS_NOT_VISIBLE", "", kind) for kind in ("TABLES", "VIEWS"))
    assert SchemaDiff.from_dict(diff.to_dict()) == diff
    texts = not_compared_texts(diff, Translator(locale))
    assert len(texts) == 2
    assert all(text.endswith(".") and ": ." not in text and "{" not in text for text in texts)
