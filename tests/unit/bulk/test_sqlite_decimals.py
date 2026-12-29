"""``Decimal`` hacia columnas de SQLite que no son de texto ni decimales: ``sqlite3`` no los admite (11.2.6)."""

from __future__ import annotations

import math

from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from sqlalchemy import Column, Engine, Integer, LargeBinary, MetaData, Table, create_engine
from sqlalchemy.pool import StaticPool

from util_bbdd.bulk import BulkCrud
from util_bbdd.bulk._support.coerce import TableCoercer
from util_bbdd.bulk.options import ExecutionOptions

pytestmark = pytest.mark.unit

LONG = Decimal("12345678901234567.123")
NUMBERS: list[Any] = [Decimal("1.50"), 7, None, Decimal("3.00"), Decimal(2**53 + 1), Decimal(10**20), Decimal("NaN")]
STORED: list[Any] = [1.5, 7, None, 3, 2**53 + 1, 1e20, None]


def _engine(column_type: str, key: str = "INTEGER") -> Engine:
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    with engine.begin() as conn:
        conn.exec_driver_sql(f"CREATE TABLE t (id {key} PRIMARY KEY, a {column_type})")
    return engine


def _frame(values: list[Any]) -> pd.DataFrame:
    return pd.DataFrame({"id": range(len(values)), "a": pd.Series(values, dtype=object)})


def _rows(engine: Engine, column: str = "a") -> list[Any]:
    with engine.connect() as conn:
        return [row[0] for row in conn.exec_driver_sql(f"SELECT {column} FROM t ORDER BY id")]


def _load(engine: Engine, values: list[Any], coerce: bool = True) -> list[Any]:
    crud = BulkCrud(engine, execution=ExecutionOptions(coerce_to_table=coerce))
    crud.bulk_insert_from_df(_frame(values), "t", dry_run=False)
    return _rows(engine)


@pytest.mark.parametrize("coerce", [True, False])
@pytest.mark.parametrize("column_type", ["INTEGER", "BIGINT", "JSON", ""])
def test_decimals_are_stored_as_exact_numbers(column_type: str, coerce: bool) -> None:
    stored = _load(_engine(column_type), NUMBERS, coerce)

    assert stored == STORED
    assert [type(value) for value in stored] == [type(value) for value in STORED]


@pytest.mark.parametrize("coerce", [True, False])
def test_an_untyped_column_keeps_every_digit_as_text(coerce: bool) -> None:
    assert _load(_engine(""), [LONG, Decimal("0.5")], coerce) == [str(LONG), 0.5]


@pytest.mark.parametrize("coerce", [True, False])
def test_an_integer_column_rejects_what_it_would_round(coerce: bool) -> None:
    engine = _engine("INTEGER")

    with pytest.raises(Exception, match="not supported"):
        _load(engine, [LONG, Decimal(1)], coerce)
    assert _rows(engine) == []


@pytest.mark.parametrize("coerce", [True, False])
def test_numbers_go_to_a_blob_as_the_bytes_of_their_text(coerce: bool) -> None:
    values = [Decimal("1.50"), LONG, 7, 0.5, None, Decimal("NaN"), b"\x00\xff"]

    assert _load(_engine("BLOB"), values, coerce) == [
        b"1.50",
        str(LONG).encode(),
        b"7",
        b"0.5",
        None,
        None,
        b"\x00\xff",
    ]


def test_numpy_columns_also_go_to_a_blob() -> None:
    table = Table("b", MetaData(), Column("a", LargeBinary))
    coercer = TableCoercer(table, coerce=False, dialect_name="sqlite")
    df = pd.DataFrame({"a": np.array([1, 2])})

    assert coercer.frame_columns(df, [[1, 2]]) == [[b"1", b"2"]]


@pytest.mark.parametrize("column_type", ["INTEGER", "BLOB"])
def test_the_dry_run_script_stores_the_same_as_the_load(column_type: str, tmp_path: Path) -> None:
    engine = _engine(column_type)
    values = [Decimal("3.00"), Decimal(10**20), None]
    loaded = _load(engine, values)
    BulkCrud(engine).bulk_insert_from_df(_frame(values), "t", dry_run=True, path_sql=tmp_path)
    script = next(tmp_path.rglob("*.sql")).read_text(encoding="utf-8")
    with engine.begin() as conn:
        conn.exec_driver_sql("DELETE FROM t")
        for line in script.splitlines():
            if line.startswith("INSERT"):
                conn.exec_driver_sql(line)

    assert _rows(engine) == loaded


@pytest.mark.parametrize("key", ["BIGINT", "", "BLOB"])
def test_a_decimal_key_deletes_only_its_row(key: str) -> None:
    engine = _engine("INTEGER", key)
    ids = pd.Series([Decimal("1"), Decimal("1.5"), Decimal("2")], dtype=object)
    crud = BulkCrud(engine)
    crud.bulk_insert_from_df(pd.DataFrame({"id": ids, "a": [1, 2, 3]}), "t", dry_run=False)

    crud.bulk_delete_from_df(pd.DataFrame({"id": ids[1:2]}), "t", dry_run=False)

    assert _rows(engine) == [1, 3]


@pytest.mark.parametrize("dialect", ["postgresql", "mysql", "oracle", "mssql"])
def test_other_engines_receive_the_same_values(dialect: str) -> None:
    table = Table("n", MetaData(), Column("a", Integer), Column("b", LargeBinary), Column("c"))
    cells: list[Any] = [Decimal("1.5"), 7]
    coercer = TableCoercer(table, coerce=False, dialect_name=dialect)

    assert all(coercer.values(name, cells) is cells for name in "abc")


def test_without_decimals_the_values_do_not_change() -> None:
    table = Table("n", MetaData(), Column("a", Integer), Column("c"))
    cells: list[Any] = [7, 0.5, None, True, "x", math.inf]
    coercer = TableCoercer(table, coerce=False, dialect_name="sqlite")

    assert all(coercer.values(name, cells) is cells for name in "ac")
