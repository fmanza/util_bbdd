"""``Decimal`` hacia columnas numéricas de SQL Server con ``pyodbc``: van como los guarda el servidor (11.2.6)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pandas as pd
import pytest

from sqlalchemy import BigInteger, Column, Float, Integer, MetaData, Numeric, String, Table
from sqlalchemy.dialects.mssql import MONEY, REAL, SMALLMONEY

from util_bbdd.bulk._support.coerce import TableCoercer

pytestmark = pytest.mark.unit

TABLE = Table(
    "t",
    MetaData(),
    Column("id", BigInteger, primary_key=True),
    Column("a", Integer),
    Column("n", Numeric(12, 2)),
    Column("f", Float),
    Column("r", REAL),
    Column("m", MONEY),
    Column("sm", SMALLMONEY),
    Column("wide", Numeric(38, 20)),
    Column("free", Numeric),
    Column("v", String(40)),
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


@pytest.mark.parametrize("coerce", [True, False])
@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("n", ["0.01", "-2.56", "0.00", "1.5", "0.00", "1E+3"]),
        ("m", ["0.005", "-2.555", "0.0050", "1.5", "0.0000", "1E+3"]),
        ("sm", ["0.005", "-2.555", "0.0050", "1.5", "0.0000", "1E+3"]),
        ("wide", ["0.005", "-2.555", "0.00500000000000000000", "1.5", "1E-10", "1E+3"]),
    ],
)
def test_the_decimals_are_rounded_to_the_scale_of_the_column(name: str, expected: list[str], coerce: bool) -> None:
    """Medido en SQL Server 2022: la mitad se aleja del cero."""
    values = [Decimal(v) for v in ("0.005", "-2.555", "0.00499999999999999999999999", "1.5", "1E-10", "1E+3")]
    sent = _sent(name, [*values, 7, None], coerce=coerce)

    assert [str(value) for value in sent[:6]] == expected
    assert sent[6:] == [7, None]


def test_a_number_with_many_digits_is_rounded_exactly() -> None:
    whole = "9" * 45

    assert _sent("n", [Decimal(f"{whole}.125")]) == [Decimal(f"{whole}.13")]


@pytest.mark.parametrize("name", ["f", "r"])
def test_the_decimals_go_as_float_to_a_float_column(name: str) -> None:
    values: list[Any] = [Decimal("1.555"), Decimal("1E-10"), Decimal(0), 7, 2.5, None, Decimal("1E+400")]
    sent = _sent(name, values)

    assert sent == [1.555, 1e-10, 0.0, 7, 2.5, None, Decimal("1E+400")]
    assert [type(value) for value in sent] == [float, float, float, int, float, type(None), Decimal]


def test_a_column_without_scale_does_not_change() -> None:
    values: list[Any] = [Decimal("1.555")]

    assert _sent("free", values) == values


def test_a_text_column_keeps_every_digit() -> None:
    assert _sent("v", [Decimal("1.5550")]) == ["1.5550"]


@pytest.mark.parametrize("name", ["a", "n", "f", "m"])
def test_without_decimals_the_values_do_not_change(name: str) -> None:
    values: list[Any] = [1.555, 7, None]

    assert _sent(name, values) is values


@pytest.mark.parametrize("name", ["a", "n", "f", "m"])
@pytest.mark.parametrize("driver", ["pymssql", "mssqlpython"])
def test_other_drivers_do_not_change(driver: str, name: str) -> None:
    values: list[Any] = [Decimal("1.555")]

    assert _sent(name, values, driver=driver) is values


def test_a_fractional_key_does_not_become_another_row() -> None:
    df = pd.DataFrame({"id": pd.Series([Decimal("1.5"), Decimal("2.00")], dtype=object)})
    coercer = TableCoercer(TABLE, coerce=True, dialect_name="mssql", driver_name="pyodbc")

    assert list(coercer.keys(df, ["id"])["id"]) == [None, 2]


@pytest.mark.parametrize("key_type", [MONEY(), SMALLMONEY(), Numeric(10, 4)])
@pytest.mark.parametrize("driver", ["pyodbc", "pymssql", "mssqlpython"])
def test_a_key_with_more_decimals_than_the_column_matches_nothing(driver: str, key_type: Any) -> None:
    """Redondeada, ``1.5600001`` cambiaría o borraría la fila ``1.5600``."""
    table = Table("k", MetaData(), Column("id", key_type, primary_key=True))
    df = pd.DataFrame({"id": pd.Series([Decimal("1.5600001"), Decimal("1.56")], dtype=object)})
    coercer = TableCoercer(table, coerce=True, dialect_name="mssql", driver_name=driver)

    assert list(coercer.keys(df, ["id"])["id"]) == [None, Decimal("1.56")]
    assert list(coercer.matching_keys(df, ["id"])["id"]) == [None, Decimal("1.56")]
