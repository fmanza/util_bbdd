"""Números sin decimales hacia columnas enteras con ``psycopg``: COPY rechaza ``1.0`` (11.2.6)."""

from __future__ import annotations

import math

from decimal import Decimal
from typing import Any

import numpy as np
import pandas as pd
import pytest

from sqlalchemy import BigInteger, Column, Float, Integer, MetaData, Numeric, SmallInteger, Table
from sqlalchemy.dialects.postgresql import DOMAIN

from util_bbdd.bulk._support.coerce import TableCoercer

pytestmark = pytest.mark.unit

TABLE = Table(
    "t",
    MetaData(),
    Column("id", BigInteger, primary_key=True),
    Column("a", Integer),
    Column("s", SmallInteger),
    Column("d", DOMAIN("entero", Integer)),
    Column("n", Numeric(12, 2)),
    Column("f", Float),
)


def _coercer(driver: str = "psycopg", coerce: bool = True) -> TableCoercer:
    return TableCoercer(TABLE, coerce=coerce, dialect_name="postgresql", driver_name=driver)


@pytest.mark.parametrize("coerce", [True, False])
@pytest.mark.parametrize("name", ["id", "a", "s", "d"])
def test_whole_numbers_go_as_int(name: str, coerce: bool) -> None:
    sent = _coercer(coerce=coerce).values(name, [1.0, None, Decimal("3.00"), -2.0, 7, 1e18, Decimal("1E+2")])

    assert sent == [1, None, 3, -2, 7, 10**18, 100]
    assert {type(value) for value in sent} == {int, type(None)}


def test_a_column_with_nulls_of_pandas() -> None:
    df = pd.DataFrame({"a": pd.Series([1, None, 3])})
    assert df["a"].dtype == np.float64

    sent = _coercer().frame_columns(df, [[1.0, None, 3.0]])[0]

    assert [type(value) for value in sent] == [int, type(None), int]


def test_nothing_is_rounded() -> None:
    values: list[Any] = [1.5, Decimal("2.5"), 1e-7, math.inf]
    sent = _coercer().values("a", values)

    assert sent == values
    assert [type(value) for value in sent] == [float, Decimal, float, float]
    assert math.isnan(_coercer().values("a", [math.nan])[0])


@pytest.mark.parametrize("name", ["n", "f"])
def test_other_columns_do_not_change(name: str) -> None:
    values: list[Any] = [1.0, Decimal("3.00")]

    assert _coercer(coerce=False).values(name, values) is values


def test_other_drivers_do_not_change() -> None:
    values: list[Any] = [1.0, Decimal("3.00")]
    df = pd.DataFrame({"a": [1.0, 2.0]})

    assert _coercer("psycopg2", coerce=False).values("a", values) is values
    assert _coercer("psycopg2", coerce=False).frame_columns(df, [values])[0] is values


def test_a_fractional_key_does_not_become_another_row() -> None:
    df = pd.DataFrame({"id": pd.Series([Decimal("1.5"), Decimal("2.00")], dtype=object)})

    assert list(_coercer().keys(df, ["id"])["id"]) == [None, 2]
