"""Números que no caben en su columna, con ``pyodbc``: se detectan antes de enviarlos (11.2.6)."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from sqlalchemy import Column, Float, Integer, MetaData, Numeric, String, Table, insert, update
from sqlalchemy.dialects import mssql
from sqlalchemy.dialects.mssql import MONEY, SMALLMONEY
from sqlalchemy.exc import DataError

from util_bbdd.bulk._execution.pyodbc_ranges import check_ranges
from util_bbdd.bulk._support.rejects import is_row_error

pytestmark = pytest.mark.unit

TABLE = Table(
    "t",
    MetaData(),
    Column("id", Numeric(4, 1), primary_key=True),
    Column("n", Numeric(4, 1)),
    Column("wide", Numeric(38, 0)),
    Column("m", MONEY),
    Column("sm", SMALLMONEY),
    Column("f", Float),
    Column("i", Integer),
    Column("free", Numeric),
    Column("v", String(5)),
)


class _DriverError(Exception):
    pass


class _DriverDataError(_DriverError):
    pass


_DriverDataError.__name__ = "DataError"  # SQLAlchemy elige su clase por el nombre de la del driver


def _engine(driver: str = "pyodbc", *, fast: bool = True, name: str = "mssql") -> Any:
    dialect: Any = mssql.dialect()  # type: ignore[no-untyped-call]
    dialect.name, dialect.driver, dialect.fast_executemany = name, driver, fast
    dialect.dbapi = SimpleNamespace(Error=_DriverError, DataError=_DriverDataError)
    return SimpleNamespace(dialect=dialect)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("n", Decimal("1000")),
        ("n", Decimal("-1000")),
        ("n", Decimal("999.95")),
        ("n", Decimal("Infinity")),
        ("n", 99999),
        ("n", np.int64(99999)),
        ("n", "99999.5"),
        ("n", " 1E5 "),
        ("wide", 10**38),
        ("m", Decimal("1E15")),
    ],
)
def test_a_number_that_does_not_fit_is_a_row_error(name: str, value: Any) -> None:
    with pytest.raises(DataError, match=f"no cabe en la columna {name}") as info:
        check_ranges(_engine(), insert(TABLE), [{"id": 1, name: None}, {"id": 2, name: value}])

    assert is_row_error(info.value, "mssql")
    assert str(value).strip() not in str(info.value.orig)  # los datos no van en el mensaje


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("n", Decimal("999.9")),
        ("n", Decimal("-999.94")),
        ("n", "999.94"),
        ("n", "abc"),
        ("n", ""),
        ("n", None),
        ("n", Decimal("NaN")),
        ("n", 99999.5),  # un ``float`` da el error 8115, que se aísla
        ("wide", 10**38 - 1),
        ("m", Decimal("922337203685477.5807")),
        ("sm", Decimal("300000")),
        ("f", Decimal("1E300")),
        ("i", 10**20),
        ("free", 10**20),
        ("v", "99999.5"),
    ],
)
def test_the_rest_is_left_to_the_server(name: str, value: Any) -> None:
    batch = [{"id": 1, name: value}]

    assert check_ranges(_engine(), insert(TABLE), batch) is batch


@pytest.mark.parametrize("engine", [_engine("pymssql"), _engine(fast=False), _engine(name="postgresql")])
def test_only_with_the_fast_path_of_pyodbc(engine: Any) -> None:
    batch = [{"id": 1, "n": 99999}]

    assert check_ranges(engine, insert(TABLE), batch) is batch


def test_an_update_leaves_out_the_keys_that_cannot_match() -> None:
    fits, too_big = {"id": Decimal("1.5"), "n": 1}, {"id": 99999, "n": 99999}

    assert check_ranges(_engine(), update(TABLE), [fits, too_big]) == [fits]
    assert check_ranges(_engine(), update(TABLE), [too_big]) == []
    with pytest.raises(DataError, match="columna n"):
        check_ranges(_engine(), update(TABLE), [{"id": 1, "n": 99999}])
