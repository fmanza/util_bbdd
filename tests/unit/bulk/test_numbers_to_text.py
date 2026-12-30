"""Números hacia columnas de texto: el modo seco escribe lo que guarda la carga (G104 de util_bbdd_web, 11.2.0)."""

from __future__ import annotations

import datetime as dt
import math

from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from sqlalchemy import Column, Engine, Float, Integer, MetaData, Numeric, String, Table, create_engine, insert
from sqlalchemy.dialects import mssql, mysql, oracle, postgresql, sqlite
from sqlalchemy.pool import StaticPool

from util_bbdd.bulk import BulkCrud
from util_bbdd.bulk._support.coerce import TableCoercer
from util_bbdd.bulk._support.key_values import as_stored_text, beyond_oracle_number
from util_bbdd.bulk._support.sql_helpers import generate_insert_sql, generate_update_sql
from util_bbdd.bulk.options import ExecutionOptions

pytestmark = pytest.mark.unit

TABLE = Table("t", MetaData(), Column("id", Integer, primary_key=True), Column("a", String(40)))
DIALECTS: dict[str, Any] = {
    "sqlite": sqlite.dialect(),
    "postgresql": postgresql.dialect(),
    "mysql": mysql.dialect(),
    "mssql": mssql.dialect(),
    "oracle": oracle.dialect(),
}


@pytest.fixture
def engine() -> Engine:
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE t (id INTEGER PRIMARY KEY, a VARCHAR(40))")
    return engine


def _rows(engine: Engine) -> list[Any]:
    with engine.connect() as conn:
        return [row[0] for row in conn.exec_driver_sql("SELECT a FROM t ORDER BY id")]


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize(
    ("value", "expected", "other"),
    [
        (28001, "'28001'", {}),
        (0.5, "'0.5'", {"oracle": "'.5'"}),
        (28001.0, "'28001.0'", {"oracle": "'28001'", "mysql": "'28001'"}),
        (Decimal("1.10"), "'1.10'", {"oracle": "'1.1'"}),
        (True, "'1'", {"oracle": "'TRUE'", "postgresql": "'t'"}),
        ("01", "'01'", {}),
        (None, "NULL", {}),
    ],
)
def test_the_literal_is_the_text_the_engine_stores(
    dialect: str, value: Any, expected: str, other: dict[str, str]
) -> None:
    wanted = other.get(dialect, expected)
    # La segunda fila tiene otras claves: va por el camino por fila.
    records: list[dict[str, Any]] = [{"id": 1, "a": value}, {"a": value}]

    lines = generate_insert_sql(insert(TABLE), records, DIALECTS[dialect])

    assert f"(1, {wanted})" in lines[0].replace("N'", "'")
    assert f"({wanted})" in lines[1].replace("N'", "'")


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize("value", [1e16, dt.date(2024, 1, 2), dt.datetime(2024, 1, 2, 3, 4, 5)])
def test_other_values_use_the_literal_of_their_type(dialect: str, value: Any) -> None:
    lines = generate_insert_sql(insert(TABLE), [{"id": 1, "a": value}, {"a": value}], DIALECTS[dialect])

    assert len(lines) == 2
    assert all(
        ("2024-01-02" in line) or ("1e+16" in line.lower().replace("1.0e", "1e")) or ("10000000000000000" in line)
        for line in lines
    )


def test_oracle_before_23_stores_booleans_as_numbers() -> None:
    dialect: Any = oracle.dialect()
    dialect.supports_native_boolean = False  # lo pone SQLAlchemy al conectar con un servidor anterior

    lines = generate_insert_sql(insert(TABLE), [{"id": 1, "a": True}, {"id": 2, "a": False}], dialect)

    assert ["(1, '1')" in lines[0], "(2, '0')" in lines[1]] == [True, True]


def test_psycopg2_stores_booleans_with_their_whole_name() -> None:
    """11.2.7: el script llevaba ``t``, que es lo que guarda psycopg 3."""
    lines = generate_insert_sql(
        insert(TABLE), [{"id": 1, "a": True}, {"id": 2, "a": False}], postgresql.psycopg2.dialect()
    )

    assert ["(1, 'true')" in lines[0], "(2, 'false')" in lines[1]] == [True, True]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (1.23456789012e30, "1.2345678901200001E+30"),
        (1.23456789012e-9, "1.23456789012E-9"),
        (-1e-7, "-9.9999999999999995E-8"),
        (1e16, "1.0E+16"),
        (5e-324, "4.9406564584124654E-324"),
    ],
)
def test_pyodbc_keeps_the_digits_of_a_float_with_exponent(value: float, expected: str) -> None:
    """11.2.7: con el literal del número, SQL Server guardaba ``1.23457e+030``."""
    dialect = mssql.pyodbc.dialect()
    lines = generate_insert_sql(insert(TABLE), [{"id": 1, "a": value}, {"a": value}], dialect)
    lines += generate_update_sql(
        table=TABLE, records=[{"id": 1, "a": value}], update_cols=["a"], pk_param_map={"id": "id"}, pk_cols=["id"],
        dialect=dialect,
    )  # fmt: skip

    assert len(lines) == 3
    assert all(f"'{expected}'" in line for line in lines)
    assert float(expected) == value


def test_update_literal() -> None:
    lines = generate_update_sql(
        table=TABLE,
        records=[{"id": 1, "a": 7}, {"id": None, "a": 7}],  # con la clave nula va por el camino por fila
        update_cols=["a"],
        pk_param_map={"id": "id"},
        pk_cols=["id"],
        dialect=DIALECTS["postgresql"],
    )

    assert all("a='7'" in line for line in lines)


@pytest.mark.parametrize(
    "values",
    [
        [28001, 5],
        [0.5, 2.0],
        [1.5, None],
        [True, False],
        ["x", 7],
        [Decimal("1.10"), Decimal("2")],
        [dt.date(2024, 1, 2)] * 2,
        [dt.datetime(2024, 1, 2, 3, 4, 5)] * 2,
    ],
)
def test_the_dry_run_script_stores_the_same_as_the_load(engine: Engine, tmp_path: Path, values: list[Any]) -> None:
    df = pd.DataFrame({"id": [1, 2], "a": values})
    crud = BulkCrud(engine)
    crud.bulk_insert_from_df(df, "t", dry_run=False)
    loaded = _rows(engine)
    crud.bulk_insert_from_df(df, "t", dry_run=True, path_sql=tmp_path)
    script = next(tmp_path.rglob("*.sql")).read_text(encoding="utf-8")
    with engine.begin() as conn:
        conn.exec_driver_sql("DELETE FROM t")
        for line in script.splitlines():
            if line.startswith("INSERT"):
                conn.exec_driver_sql(line)

    assert _rows(engine) == loaded
    assert all(value is None or isinstance(value, str) for value in loaded)


def test_mixed_cells_become_text_only_with_coerce_to_table() -> None:
    df = pd.DataFrame({"a": ["x", 7, None, 1.5]}, dtype=object)
    cells: list[Any] = ["x", 7, None, 1.5]

    def sent(coerce: bool) -> list[Any]:
        return TableCoercer(TABLE, coerce=coerce, dialect_name="mssql").frame_columns(df, [cells])[0]

    assert ExecutionOptions().coerce_to_table
    assert sent(True) == ["x", "7", None, "1.5"]
    assert sent(False) == cells


@pytest.mark.parametrize("driver", ["pyodbc", "pymssql", "mssqlpython"])
def test_decimals_go_as_text_to_sql_server_without_coerce_to_table(driver: str) -> None:
    exact = "0.123456789012345678901234567891"
    cells: list[Any] = [Decimal("1.5"), None, Decimal("3"), Decimal("0E-10"), Decimal(exact), "x", 7, 10**20]
    coercer = TableCoercer(TABLE, coerce=False, dialect_name="mssql", driver_name=driver)

    assert coercer.values("a", cells) == ["1.5", None, "3", "0.0000000000", exact, "x", "7", str(10**20)]


def test_without_decimals_the_values_do_not_change_without_coerce_to_table() -> None:
    cells: list[Any] = ["x", 7, None]

    assert TableCoercer(TABLE, coerce=False, dialect_name="mssql").values("a", cells) is cells


@pytest.mark.parametrize("dialect", ["postgresql", "mysql", "oracle"])
def test_other_engines_receive_the_decimal_without_coerce_to_table(dialect: str) -> None:
    cells: list[Any] = [Decimal("1.5"), None]

    assert TableCoercer(TABLE, coerce=False, dialect_name=dialect).values("a", cells) is cells


def test_decimals_to_a_numeric_column_are_not_text() -> None:
    table = Table("n", MetaData(), Column("a", Numeric(12, 2)))
    cells: list[Any] = [Decimal("1.50")]

    assert TableCoercer(table, coerce=False, dialect_name="mssql").values("a", cells) is cells


@pytest.mark.parametrize("driver", ["pymssql", "mssqlpython"])
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (1e-7, "1e-007"),
        (-1.5e300, "-1.5e+300"),
        (1.23e-5, "1.23e-005"),
        (1e16, "1e+016"),
        (0.25, "0.25"),
        (1.2345678e-12, "1.2345678e-012"),
        (1.2345678901234568e16, "1.2345678901234568e+016"),
        (1234567.891, "1234567.891"),
    ],
)
def test_sql_server_never_gets_a_float_next_to_a_text(driver: str, value: float, expected: str) -> None:
    """11.2.1: con un ``float`` en el bloque, el servidor guardaba ``01234`` como ``1234``."""
    assert as_stored_text(value, "mssql", driver) == expected


def test_other_floats_stay_as_they_are() -> None:
    assert as_stored_text(1e-7, "mssql", "pyodbc") == 1e-7  # envía cada valor con su tipo
    assert as_stored_text(float("inf"), "mssql", "pymssql") == "inf"
    assert math.isnan(as_stored_text(float("nan"), "mssql", "pymssql"))


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (dt.date(2024, 1, 2), "2024-01-02"),
        (dt.datetime(2024, 1, 2, 3, 4, 5, 678900), "2024-01-02 03:04:05.6789000"),
        (dt.datetime(2024, 1, 2, tzinfo=dt.UTC), "2024-01-02 00:00:00.0000000 +00:00"),
        (pd.Timestamp("2024-01-02"), "2024-01-02 00:00:00.0000000"),
    ],
)
def test_mssqlpython_gets_dates_as_text(value: Any, expected: str) -> None:
    """11.2.1: con una fecha en la columna, el texto ``20240102`` se guardaba también como fecha."""
    assert as_stored_text(value, "mssql", "mssqlpython") == expected
    assert as_stored_text(value, "mssql", "pymssql") is value


@pytest.mark.parametrize(("native", "expected"), [(True, ["TRUE", "7", "x", None]), (False, ["1", "7", "x", None])])
def test_oracle_gets_booleans_as_text(native: bool, expected: list[Any]) -> None:
    """11.2.1: detrás de un lógico, ``oracledb`` guardaba todo como ``TRUE``; detrás de un texto, fallaba."""
    cells: list[Any] = [True, 7, "x", None]
    df = pd.DataFrame({"a": cells}, dtype=object)
    coercer = TableCoercer(TABLE, coerce=True, dialect_name="oracle", native_boolean=native)

    assert coercer.frame_columns(df, [cells])[0] == expected


@pytest.mark.parametrize(("driver", "whole"), [("pymssql", "3.0"), ("mssqlpython", "3")])
@pytest.mark.parametrize("dtype", ["float64", object])
def test_floats_keep_their_digits_in_a_sql_server_text(driver: str, whole: str, dtype: Any) -> None:
    """11.2.5: ``1e-10`` dejaba en seis cifras los demás valores del lote, sin error."""
    cells: list[Any] = [1234567.891, 1e-10, 3.0]
    df = pd.DataFrame({"a": pd.Series(cells, dtype=dtype)})

    for coerce in (True, False):
        coercer = TableCoercer(TABLE, coerce=coerce, dialect_name="mssql", driver_name=driver)
        sent = coercer.frame_columns(df, [cells])[0]

        assert sent == ["1234567.891", "1e-010", whole]
        assert [float(text) for text in sent] == cells


def test_pyodbc_still_receives_the_floats() -> None:
    cells: list[Any] = [1234567.891, 1e-10]
    df = pd.DataFrame({"a": cells})

    assert (
        TableCoercer(TABLE, coerce=False, dialect_name="mssql", driver_name="pyodbc").frame_columns(df, [cells])[0]
        is cells
    )


def test_floats_to_a_float_column_are_not_text() -> None:
    table = Table("f", MetaData(), Column("a", Float(53)))
    cells: list[Any] = [1234567.891, 1e-10]
    coercer = TableCoercer(table, coerce=False, dialect_name="mssql", driver_name="pymssql")

    assert coercer.frame_columns(pd.DataFrame({"a": cells}), [cells])[0] is cells


def test_sqlite_loads_decimals_into_a_text_column_without_coerce_to_table(engine: Engine) -> None:
    """11.2.5: es como carga ``dump``; ``sqlite3`` no admite ``Decimal``."""
    values = [Decimal("1.50"), 7, None, Decimal("1E-7"), Decimal("12345678901234567890.123456789")]
    df = pd.DataFrame({"id": range(5), "a": pd.Series(values, dtype=object)})

    BulkCrud(engine, execution=ExecutionOptions(coerce_to_table=False)).bulk_insert_from_df(df, "t")

    assert _rows(engine) == ["1.50", "7", None, "0.0000001", "12345678901234567890.123456789"]


WIDE = Table("w", MetaData(), Column("id", Numeric(38, 0), primary_key=True), Column("a", Numeric(38, 2)))


@pytest.mark.parametrize("coerce", [True, False])
@pytest.mark.parametrize("wide", [10**20, 2**64, -(10**20), -(2**63) - 1])
def test_the_mariadb_connector_gets_wide_integers_as_decimal(coerce: bool, wide: int) -> None:
    """11.2.5: guardaba ``10**20`` como ``18446744073709551615`` y ``-10**20`` como ``-1``, sin error."""
    coercer = TableCoercer(WIDE, coerce=coerce, dialect_name="mariadb", driver_name="mariadbconnector")

    sent = coercer.values("a", [wide, 5, None, Decimal("0.5")])

    assert sent == [wide, 5, None, Decimal("0.5")]
    assert [type(value) for value in sent] == [Decimal, Decimal, type(None), Decimal]


@pytest.mark.parametrize("coerce", [True, False])
def test_a_wide_integer_key_goes_as_decimal(coerce: bool) -> None:
    """11.2.5: el DELETE de ``10**20`` borraba la fila ``18446744073709551615``."""
    df = pd.DataFrame({"id": pd.Series([10**20, 5], dtype=object)})
    coercer = TableCoercer(WIDE, coerce=coerce, dialect_name="mariadb", driver_name="mariadbconnector")

    keys = list(coercer.keys(df, ["id"])["id"])

    assert keys == [10**20, 5]
    assert {type(key) for key in keys} == {Decimal}


@pytest.mark.parametrize(
    ("driver", "values"), [("mariadbconnector", [2**64 - 1, -(2**63), True]), ("pymysql", [10**20, 5])]
)
def test_other_integers_do_not_change(driver: str, values: list[Any]) -> None:
    coercer = TableCoercer(WIDE, coerce=False, dialect_name="mariadb", driver_name=driver)

    assert coercer.values("a", values) is values


@pytest.mark.parametrize("coerce", [True, False])
@pytest.mark.parametrize("dtype", ["float64", object])
def test_oracle_gets_as_text_the_floats_that_are_not_a_number_for_it(dtype: Any, coerce: bool) -> None:
    """11.2.7: ``oracledb`` rechazaba ``1.5e300`` (``DPY-4003``) aunque la columna fuera de texto."""
    cells: list[Any] = [1.5e300, -1e126, 1e-131, 1234.0, None]
    df = pd.DataFrame({"a": pd.Series(cells, dtype=dtype)})

    sent = TableCoercer(TABLE, coerce=coerce, dialect_name="oracle").frame_columns(df, [cells])[0]

    assert all(isinstance(text, str) for text in sent[:4])
    assert [float(text) for text in sent[:4]] == cells[:4]
    assert sent[3:] == ["1234", None]


@pytest.mark.parametrize("coerce", [True, False])
def test_oracle_still_receives_the_floats_that_fit(coerce: bool) -> None:
    cells: list[Any] = [9.99e125, -1e-130, 0.0, None]

    coercer = TableCoercer(TABLE, coerce=coerce, dialect_name="oracle")

    assert coercer.frame_columns(pd.DataFrame({"a": cells}), [cells])[0] is cells


def test_a_float_beyond_the_range_of_a_numeric_column_is_not_text() -> None:
    table = Table("n", MetaData(), Column("a", Numeric(12, 2)))
    cells: list[Any] = [1.5e300]

    coercer = TableCoercer(table, coerce=True, dialect_name="oracle")

    assert coercer.frame_columns(pd.DataFrame({"a": cells}), [cells])[0] is cells


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (Decimal("1E+126"), True),
        (Decimal("9.99E+125"), False),
        (Decimal("1E-131"), True),
        (Decimal("NaN"), False),
        (Decimal("0E-200"), False),
        (float("inf"), False),
        (float("nan"), False),
        (7, False),
        ("x", False),
    ],
)
def test_range_of_an_oracle_number(value: Any, expected: bool) -> None:
    assert beyond_oracle_number(value) is expected
