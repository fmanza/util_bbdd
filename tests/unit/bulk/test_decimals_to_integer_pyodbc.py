"""``Decimal`` hacia columnas enteras de SQL Server con ``pyodbc``: van sin decimales, como los guarda (11.2.6)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pandas as pd
import pytest

from sqlalchemy import BigInteger, Column, Float, Integer, MetaData, Numeric, Table

from util_bbdd.bulk._support.coerce import TableCoercer

pytestmark = pytest.mark.unit

TABLE = Table(
    "t",
    MetaData(),
    Column("id", BigInteger, primary_key=True),
    Column("a", Integer),
    Column("n", Numeric(12, 2)),
    Column("f", Float),
)


def _sent(name: str, values: list[Any], *, driver: str = "pyodbc", coerce: bool = False) -> list[Any]:
    coercer = TableCoercer(TABLE, coerce=coerce, dialect_name="mssql", driver_name=driver)
    return coercer.frame_columns(pd.DataFrame({name: pd.Series(values, dtype=object)}), [values])[0]


@pytest.mark.parametrize("coerce", [True, False])
@pytest.mark.parametrize("name", ["id", "a"])
def test_the_decimals_are_dropped_like_the_server_does(name: str, coerce: bool) -> None:
    values = [Decimal("1.5"), Decimal("-1.5"), Decimal("3.00"), Decimal("1E-10"), Decimal("9223372036854775807.9")]
    sent = _sent(name, [*values, 7, None], coerce=coerce)

    assert sent == [1, -1, 3, 0, 2**63 - 1, 7, None]
    assert {type(value) for value in sent} == {int, type(None)}


def test_what_does_not_fit_stays_as_it_is() -> None:
    values: list[Any] = [Decimal("1E+20"), Decimal("Infinity"), 1.5, "x", True]
    sent = _sent("a", values)

    assert sent == values
    assert [type(value) for value in sent] == [type(value) for value in values]


@pytest.mark.parametrize("name", ["n", "f"])
def test_other_columns_do_not_change(name: str) -> None:
    values: list[Any] = [Decimal("1.5")]

    assert _sent(name, values) is values


@pytest.mark.parametrize("driver", ["pymssql", "mssqlpython"])
def test_other_drivers_do_not_change(driver: str) -> None:
    values: list[Any] = [Decimal("1.5")]

    assert _sent("a", values, driver=driver) is values


def test_a_fractional_key_does_not_become_another_row() -> None:
    df = pd.DataFrame({"id": pd.Series([Decimal("1.5"), Decimal("2.00")], dtype=object)})
    coercer = TableCoercer(TABLE, coerce=True, dialect_name="mssql", driver_name="pyodbc")

    assert list(coercer.keys(df, ["id"])["id"]) == [None, 2]
