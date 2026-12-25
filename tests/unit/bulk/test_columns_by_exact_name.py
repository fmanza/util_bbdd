"""Columnas que solo difieren en mayúsculas (BK-11, 10.6.0).

Antes, dos columnas del ``DataFrame`` hacia la misma de la tabla guardaban solo la última sin avisar y, con ``Foo`` y
``foo`` en la tabla, los valores de ``Foo`` iban a ``foo``.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pandas as pd
import pytest

from sqlalchemy import Column, Integer, MetaData, Table, create_engine, text
from sqlalchemy.engine import Engine

from util_bbdd.bulk import BulkCrud, ParallelOptions
from util_bbdd.bulk._support.validation import ColumnMatcher, reject_repeated_columns
from util_bbdd.bulk.preview import resolve_mapping
from util_bbdd.exceptions import InvalidArgumentError

pytestmark = pytest.mark.unit


@pytest.fixture
def engine() -> Engine:
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE d (id INTEGER PRIMARY KEY, v TEXT)"))
        conn.execute(text("INSERT INTO d VALUES (1, 'previa')"))
    return engine


def _rows(engine: Engine) -> list[tuple[object, ...]]:
    with engine.connect() as conn:
        return [tuple(row) for row in conn.execute(text("SELECT id, v FROM d ORDER BY id"))]


@pytest.mark.parametrize(
    ("name", "columns", "dialect", "expected"),
    [
        ("Foo", ["id", "Foo", "foo"], "postgresql", "Foo"),
        ("foo", ["id", "Foo", "foo"], "postgresql", "foo"),
        ("FOO", ["id", "Foo", "foo"], "postgresql", "foo"),  # como un identificador sin comillas
        ("FOO", ["id", "Foo"], "postgresql", "Foo"),
        ("foo", ["ID", "Foo", "FOO"], "mssql", "FOO"),
        ("foo", ["Foo", "FOO"], "mysql", None),  # no se sabe cuál
        ("otra", ["id"], "sqlite", None),
        (7, ["id"], "sqlite", None),
    ],
)
def test_match_column(name: object, columns: list[str], dialect: str, expected: str | None) -> None:
    assert ColumnMatcher(columns, dialect).match(name) == expected


@pytest.mark.parametrize("operation", ["insert", "update"])
def test_two_columns_to_the_same_one_are_rejected(engine: Engine, operation: str) -> None:
    df = pd.DataFrame({"id": [1], "V": ["primera"], "v": ["segunda"]})
    crud = BulkCrud(engine)

    with pytest.raises(InvalidArgumentError) as info:
        getattr(crud, f"bulk_{operation}_from_df")(df, "d")

    assert info.value.code == "BULK_REPEATED_TARGET"
    assert info.value.params == {"table": "d", "columns": ["v"]}
    assert _rows(engine) == [(1, "previa")]


def test_chunks_are_rejected_and_nothing_is_kept(engine: Engine) -> None:
    good = pd.DataFrame({"id": [2], "v": ["a"]})
    bad = pd.DataFrame([[3, "b", "c"]], columns=["id", "v", "v"])

    with pytest.raises(InvalidArgumentError, match="v, v → v"):
        BulkCrud(engine).bulk_insert_from_chunks(iter([good, bad]), "d")

    assert _rows(engine) == [(1, "previa")]


def test_parallel_load_is_rejected_before_partitioning(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    crud = BulkCrud(engine, parallel=ParallelOptions(max_workers=2))
    monkeypatch.setattr(crud, "parallel_plan", lambda *_: MagicMock(parallel=True, workers=2))
    df = pd.DataFrame({"id": [2, 3], "V": ["a", "b"], "v": ["c", "d"]})

    with pytest.raises(InvalidArgumentError) as info:
        crud.bulk_insert_from_df(df, "d")

    assert info.value.code == "BULK_REPEATED_TARGET"
    assert _rows(engine) == [(1, "previa")]


def test_repeated_columns_that_are_not_sent_do_not_matter(engine: Engine) -> None:
    BulkCrud(engine).bulk_delete_from_df(pd.DataFrame({"id": [1], "V": ["x"], "v": ["y"]}), "d")

    assert _rows(engine) == []


def test_ambiguous_column_is_rejected_and_preview_reports_it() -> None:
    table = Table(
        "t", MetaData(), Column("id", Integer, primary_key=True), Column("Foo", Integer), Column("FOO", Integer)
    )
    names = [column.name for column in table.columns]

    with pytest.raises(InvalidArgumentError) as info:
        reject_repeated_columns(["id", "fOO"], table, "postgresql", set(names))

    assert info.value.code == "BULK_AMBIGUOUS_COLUMN"
    assert info.value.params == {"table": "t", "column": "fOO", "candidates": ["FOO", "Foo"]}
    assert resolve_mapping(["id", "fOO"], names, None, "postgresql")[1] == ["fOO"]
    reject_repeated_columns(["id", "fOO"], table, "postgresql", {"id"})  # en un DELETE no se envía


def test_ambiguous_column_that_is_not_sent_is_fine_for_both() -> None:
    names = ["id", "Foo", "FOO"]

    assert resolve_mapping(["id", "fOO"], names, None, "postgresql", {"id"})[1] == []


def test_repeated_generated_column_is_not_sent_by_an_insert(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE g (id INTEGER PRIMARY KEY, g INTEGER GENERATED ALWAYS AS (id * 2))"))
    df = pd.DataFrame({"id": [1], "G": [0], "g": [0]})

    assert "BULK_PREVIEW_REPEATED_TARGET" not in {
        i.code for i in BulkCrud(engine).preview(df, "g", operation="insert").issues
    }
    BulkCrud(engine).bulk_insert_from_df(df, "g")

    with engine.connect() as conn:
        assert conn.execute(text("SELECT id, g FROM g")).all() == [(1, 2)]


def test_each_column_goes_to_its_own_and_preview_agrees() -> None:
    table = Table(
        "t", MetaData(), Column("id", Integer, primary_key=True), Column("Foo", Integer), Column("foo", Integer)
    )
    names = [column.name for column in table.columns]

    reject_repeated_columns(["id", "Foo", "foo"], table, "postgresql", set(names))
    resolved, unknown, missing = resolve_mapping(["id", "Foo", "foo"], names, None, "postgresql")

    assert (resolved, unknown, missing) == ({"id": "id", "Foo": "Foo", "foo": "foo"}, [], [])
