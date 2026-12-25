"""Claves ajustadas a su columna antes de compararlas (BK-01, BK-04, BK-16 y BK-17, 10.1.0)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

from sqlalchemy import CHAR, Column, Enum, Float, Integer, MetaData, Numeric, String, Table, create_engine, text
from sqlalchemy.dialects import mysql, postgresql

from util_bbdd._core.exceptions import InvalidArgumentError
from util_bbdd.bulk import BulkCrud
from util_bbdd.bulk._execution.match_count import _matching
from util_bbdd.bulk._support.coerce import TableCoercer
from util_bbdd.bulk._support.key_values import is_not_a_number, matching_values, needs_check, pg_key_type

pytestmark = pytest.mark.unit

ENGINES = ("mysql", "mariadb", "mssql", "oracle", "postgresql")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (1234, ("1234",) * 5),
        (np.int64(7), ("7",) * 5),
        (1234.0, ("1234", "1234", "1234.0", "1234", "1234.0")),
        (0.5, ("0.5", "0.5", "0.5", ".5", "0.5")),
        (-0.5, ("-0.5", "-0.5", "-0.5", "-.5", "-0.5")),
        (Decimal("12.50"), ("12.50", "12.50", "12.50", "12.5", "12.50")),
        (1e20, (None, None, None, "100000000000000000000", "1e+20")),
        ("01234", ("01234",) * 5),
        (None, (None,) * 5),
    ],
)
def test_number_to_text_as_the_insert_stores_it(value: Any, expected: tuple[Any, ...]) -> None:
    """BK-04: lo que guarda cada motor, medido con un INSERT de ``bulk``."""
    result = tuple((matching_values([value, 0], String(40), engine) or [value])[0] for engine in ENGINES)
    assert result == expected


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize(
    ("column_type", "value", "expected"),
    [
        (Integer(), 1.5, None),
        (Integer(), Decimal("1.5"), None),
        (Integer(), "1.5", None),
        (Integer(), 1234.0, 1234),
        (Integer(), "1234.0", "1234.0"),
        (Numeric(6, 2), Decimal("1.234"), None),
        (Numeric(6, 2), 1.234, None),
        (Numeric(6, 2), " 1.234 ", None),
        (Numeric(6, 2), Decimal("1.100"), Decimal("1.100")),
        (Numeric(6, 2), 1.23, 1.23),
        (Numeric(20, 2), 123456789012345.67, 123456789012345.67),
        (Numeric(), Decimal("1.234"), Decimal("1.234")),
        (Float(), 1.234, 1.234),
        (Integer(), float("inf"), None),
        (Integer(), "abc", "abc"),
    ],
)
def test_number_that_the_column_cannot_hold(engine: str, column_type: Any, value: Any, expected: Any) -> None:
    """BK-17: una clave que se redondearía no es la de ninguna fila."""
    values = matching_values([value], column_type, engine) or [value]
    assert values == [expected] and type(values[0]) is type(expected)


def test_untouched_cases() -> None:
    assert matching_values([1234], String(5), "sqlite") is None  # guarda y compara el valor como llega
    assert matching_values([1], Enum("a", "b"), "mysql") is None
    assert matching_values(["a", None], String(5), "mysql") is None
    nan = matching_values([float("nan"), 1.5], Integer(), "mysql")
    assert nan == [None, None]


def test_integer_columns_are_not_scanned() -> None:
    assert not needs_check(np.dtype("int64"), Integer())
    assert not needs_check(np.dtype("int64"), Numeric(6, 2))
    assert needs_check(np.dtype("int64"), String(5))
    assert needs_check(np.dtype("float64"), Integer())
    assert needs_check(pd.Int64Dtype(), String(5))


@pytest.mark.parametrize(
    ("column_type", "expected"),
    [
        (String(5), "VARCHAR"),
        (postgresql.VARCHAR(5, collation="C"), "VARCHAR"),
        (CHAR(5), "BPCHAR"),
        (Numeric(6, 2), "NUMERIC"),
        (Integer(), "INTEGER"),
        (postgresql.TIMESTAMP(precision=0), "TIMESTAMP(0) WITHOUT TIME ZONE"),
    ],
)
def test_postgresql_key_type_does_not_cut(column_type: Any, expected: str) -> None:
    """BK-01: ``VARCHAR(5)[]`` recortaba la clave ``abcdeXYZ`` y se borraba ``abcde``."""
    assert pg_key_type(column_type).compile(dialect=postgresql.dialect()) == expected


def test_not_a_number_only_where_the_engine_reads_another_key() -> None:
    assert [is_not_a_number("1234abc", Integer(), engine) for engine in ENGINES] == [True, True, False, False, False]
    assert not is_not_a_number(" 12 ", Integer(), "mariadb")
    assert not is_not_a_number("abc", String(5), "mariadb")


def test_coercer_adjusts_only_the_keys() -> None:
    table = Table("t", MetaData(), Column("k", String(9), primary_key=True), Column("v", String(9)))
    coercer = TableCoercer(table, coerce=True, dialect_name="mysql")
    df = pd.DataFrame({"k": [1234, 7], "v": [1, 2]}, index=[5, 9])
    result = coercer.matching_keys(df, ["k"])
    assert result["k"].tolist() == ["1234", "7"] and result["v"].tolist() == [1, 2]
    assert result.index.tolist() == [5, 9] and df["k"].tolist() == [1234, 7]


@pytest.mark.parametrize(
    "column_type", [Integer(), Numeric(6, 2), Numeric(20, 4), Numeric(5, -1), Numeric(), String(9)]
)
@pytest.mark.parametrize("dialect", ["mysql", "postgresql", "sqlite"])
@pytest.mark.parametrize(
    "values",
    [
        [1.0, 2.0],
        [1.23, 0.1],
        [1.234, 1.23],
        [1.5, float("nan")],
        [1e17, 3.0],
        [1.0, float("inf")],
        [0.1 + 0.2, 0.3],
        [-0.0, 1.0],
        [1.005, 2.675],
        [9007199254740993.0, 90071992547409.93],
        [],
    ],
)
def test_the_fast_path_for_floats_changes_nothing(column_type: Any, dialect: str, values: list[float]) -> None:
    """El atajo con numpy da lo mismo que mirar los valores uno a uno."""
    table = Table("t", MetaData(), Column("k", column_type, primary_key=True))
    coercer = TableCoercer(table, coerce=True, dialect_name=dialect)
    result = coercer.matching_keys(pd.DataFrame({"k": np.array(values, dtype=float)}), ["k"])["k"].tolist()
    expected = matching_values(values, column_type, dialect) or values
    assert [repr(v) for v in result] == [repr(v) for v in expected]


def test_a_column_outside_the_key_keeps_its_data() -> None:
    """``ParallelOptions.partition_column`` reparte por cualquier columna y sus valores se escriben después."""
    table = Table("t", MetaData(), Column("k", Integer, primary_key=True), Column("v", Numeric(6, 2)))
    df = pd.DataFrame({"k": [1.5, 2.0], "v": [1.234, 2.0]})
    result = TableCoercer(table, coerce=True, dialect_name="mysql").keys(df, ["k", "v"])
    assert result["v"].tolist() == [1.234, 2.0]
    assert result["k"].tolist() == [None, 2]


def test_a_partition_column_missing_in_the_table_is_ignored() -> None:
    table = Table("t", MetaData(), Column("k", Integer, primary_key=True))
    df = pd.DataFrame({"grupo": [1.5, 2.0]})
    assert TableCoercer(table, coerce=True, dialect_name="mysql").keys(df, ["grupo"]) is df


def test_null_floats_and_float32() -> None:
    """Un ``NaN`` junto a textos o enteros no lo sabe enviar psycopg; el ``float32`` de 1.1 es 1.10000002384."""
    assert matching_values([1234.0, float("nan")], String(9), "postgresql") == ["1234.0", None]
    assert matching_values([1.0, float("nan")], Integer(), "postgresql") == [1, None]
    table = Table("t", MetaData(), Column("k", Numeric(6, 2), primary_key=True))
    coercer = TableCoercer(table, coerce=True, dialect_name="postgresql")
    for values, expected in (([1.1, 2.2], [1.1, 2.2]), ([1.1, 1.234], [1.1, None])):
        df = pd.DataFrame({"k": np.array(values, dtype=np.float32)})
        assert coercer.matching_keys(df, ["k"])["k"].tolist() == expected


def test_floats_to_text_that_depend_on_the_driver() -> None:
    """``mssql-python`` deja que convierta el servidor (seis cifras); MySQL usa exponente desde 1e15."""
    values = [1234.0, 0.5, 1 / 3, 1234567.0]
    assert matching_values(values, String(40), "mssql", "mssqlpython") == ["1234", "0.5", None, None]
    assert matching_values([1e14, 1e15], String(40), "mysql") == ["100000000000000", None]


def test_domains_and_doubles() -> None:
    code = postgresql.DOMAIN("cod5", String(5))
    price = postgresql.DOMAIN("precio", Numeric(6, 2))
    assert [pg_key_type(t).compile(dialect=postgresql.dialect()) for t in (code, price)] == ["VARCHAR", "NUMERIC"]
    assert matching_values([12], code, "postgresql") == ["12"]
    assert matching_values([1.234], price, "postgresql") == [None]
    assert is_not_a_number("abc", mysql.DOUBLE(), "mariadb")


def test_count_adjusts_raw_keys() -> None:
    """util_bbdd_web llama a ``count_matches`` con las claves del fichero."""
    columns: list[Column[Any]] = [Column("a", String(9)), Column("b", Integer)]
    assert _matching([(1234, 1), ("7", 1)], columns, "mysql") == [("1234", 1), ("7", 1)]
    assert _matching([("7", 1.5), ("7", 2.0), ("7", "abc")], columns, "mariadb") == [("7", 2)]
    keys: list[tuple[Any, ...]] = [("7", 1)]
    assert _matching(keys, columns, "mysql") is keys


def test_delete_rejects_text_that_is_not_a_number(tmp_path: Path) -> None:
    """BK-16: en MariaDB, ``abc`` borraba la fila 0."""
    engine = create_engine(f"sqlite:///{tmp_path / 'k.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE t (id INTEGER PRIMARY KEY)"))
        conn.execute(text("INSERT INTO t VALUES (0)"))
    crud = BulkCrud(engine)
    with (
        patch("util_bbdd.bulk._support.key_values.MYSQL_FAMILY", frozenset({"sqlite"})),
        pytest.raises(InvalidArgumentError) as info,
    ):
        crud.bulk_delete_from_df(pd.DataFrame({"id": ["abc"]}), "t")
    assert info.value.code == "BULK_KEY_NOT_A_NUMBER"
    assert info.value.params == {"table": "t", "columns": ["id"]}
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM t")).scalar() == 1
    engine.dispose()


def test_a_parallel_delete_is_rejected_before_any_partition(tmp_path: Path) -> None:
    """Cada partición confirma por su cuenta: hay que mirar todas las claves antes de repartir."""
    engine = create_engine(f"sqlite:///{tmp_path / 'p.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE t (id INTEGER PRIMARY KEY)"))
    crud = BulkCrud(engine)
    with (
        patch("util_bbdd.bulk._support.key_values.MYSQL_FAMILY", frozenset({"sqlite"})),
        pytest.raises(InvalidArgumentError, match="no son un número"),
    ):
        crud._parallel.partitions(pd.DataFrame({"ID": ["abc", "1", "2"]}), "t", "delete", 2)
    engine.dispose()
