"""Adaptación de valores por columna según el tipo de destino (L1.2, D-01, ola 15).

``dataframe_to_sql_columns(..., targets=…)`` convierte una vez por columna los valores que el driver no aceptaría en la
columna de destino (``oracledb`` rechaza ``UUID`` y ``time``) y deja los ``bytes`` sin decodificar hacia un binario. Sin
``targets`` el resultado es el de siempre. ``exact_numeric_binds`` evita que un ``NUMBER`` sin precisión pase el
``Decimal`` a ``float``.
"""

from __future__ import annotations

import datetime as dt
import decimal
import uuid

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from sqlalchemy import (
    CHAR,
    JSON,
    BigInteger,
    Column,
    Date,
    Float,
    Integer,
    LargeBinary,
    MetaData,
    Numeric,
    String,
    Table,
    Text,
    create_engine,
    select,
)
from sqlalchemy.dialects import mysql, oracle
from sqlalchemy.dialects.oracle import oracledb

from util_bbdd.bulk import BulkCrud
from util_bbdd.bulk._support.sql_helpers import column_targets, exact_numeric_binds
from util_bbdd.bulk.normalize import dataframe_to_sql_columns

pytestmark = pytest.mark.unit

UUID_1 = uuid.UUID("12345678-1234-5678-1234-567812345678")


def _column(df: pd.DataFrame, target: str | None, *, strip_strings: bool = True) -> list[object]:
    targets = {"c": target} if target else None
    _keys, columns = dataframe_to_sql_columns(df, strip_strings=strip_strings, targets=targets)  # type: ignore[arg-type]
    return columns[0]


class TestColumnTargets:
    def test_families_by_target_type(self) -> None:
        table = Table(
            "t",
            MetaData(),
            Column("b", LargeBinary),
            Column("s", String(10)),
            Column("ch", CHAR(36)),
            Column("tx", Text),
            Column("i", Integer),
            Column("bi", BigInteger),
            Column("n", Numeric(10, 2)),
            Column("d", Date),
            Column("j", JSON),
        )
        assert column_targets(table, ["b", "s", "ch", "tx", "i", "bi", "n", "d", "j", "missing"]) == {
            "b": "binary",
            "s": "text",
            "ch": "text",
            "tx": "text",
            "i": "integer",
            "bi": "integer",
        }


class TestTextTarget:
    def test_uuid_and_time_to_text(self) -> None:
        df = pd.DataFrame({"c": [UUID_1, dt.time(10, 20, 30), dt.time(1, 2, 3, 4500), None, "x"]}, dtype=object)
        assert _column(df, "text") == [str(UUID_1), "10:20:30", "01:02:03.004500", None, "x"]

    def test_passthrough_column_of_times(self) -> None:
        # Columna solo de time y None: la vía rápida PD-05 de dump también se adapta.
        df = pd.DataFrame({"c": [dt.time(10, 20, 30), None]}, dtype=object)
        assert _column(df, "text", strip_strings=False) == ["10:20:30", None]

    def test_text_column_unchanged(self) -> None:
        df = pd.DataFrame({"c": [" a ", None, "b"]}, dtype=object)
        assert _column(df, "text") == _column(df, None) == ["a", None, "b"]

    def test_without_target_uuid_and_time_unchanged(self) -> None:
        df = pd.DataFrame({"c": [UUID_1, dt.time(10, 20, 30)]}, dtype=object)
        assert _column(df, None) == [UUID_1, dt.time(10, 20, 30)]


class TestBinaryTarget:
    def test_bytes_are_not_decoded(self) -> None:
        payload = b"texto UTF-8 valido"
        df = pd.DataFrame({"c": [payload, b"\xff\x00", bytearray(b"ab"), memoryview(b"cd"), None, UUID_1]})
        values = _column(df, "binary")
        assert values == [payload, b"\xff\x00", b"ab", b"cd", None, UUID_1.bytes]
        assert values[0] is payload  # sin copia
        assert all(type(value) is bytes for value in values if value is not None)

    def test_strings_and_nulls_as_before(self) -> None:
        df = pd.DataFrame({"c": [" s ", np.nan, pd.NA, np.int64(3)]}, dtype=object)
        assert _column(df, "binary") == ["s", None, None, 3]
        assert _column(df, "binary", strip_strings=False) == [" s ", None, None, 3]

    def test_uuid_text_to_16_bytes(self) -> None:
        # 9.3.0 (C-12 de R-0): el UUID de MariaDB y el UNIQUEIDENTIFIER de pyodbc llegan como texto; en RAW(16) son
        # sus 16 bytes. Otro texto (aunque se parezca) sigue igual.
        upper = str(UUID_1).upper()
        df = pd.DataFrame({"c": [str(UUID_1), f" {upper} ", "no-es-un-uuid", "{" + str(UUID_1) + "}"]}, dtype=object)
        assert _column(df, "binary") == [UUID_1.bytes, UUID_1.bytes, "no-es-un-uuid", "{" + str(UUID_1) + "}"]

    def test_uuid_text_in_string_dtype_to_16_bytes(self) -> None:
        df = pd.DataFrame({"c": [str(UUID_1), None]}, dtype="string")
        assert _column(df, "binary") == [UUID_1.bytes, None]


class TestIntegerTarget:
    def test_timedelta_to_microseconds(self) -> None:
        df = pd.DataFrame({"c": [dt.timedelta(days=1, microseconds=5), None, 7]}, dtype=object)
        assert _column(df, "integer") == [86_400_000_005, None, 7]

    def test_numpy_int_column_unchanged(self) -> None:
        df = pd.DataFrame({"c": [1, 2, 3]})
        assert _column(df, "integer") == [1, 2, 3]


class TestBitsTarget:
    """9.3.0 (R-1, D-4): psycopg devuelve ``BIT(n)`` de PostgreSQL como ``'0101'``; ``BIT(n)`` de MariaDB/MySQL lo
    rechaza como texto (error 1406) y lo admite como entero."""

    def test_mysql_bit_column_is_bits(self) -> None:
        table = Table("t", MetaData(), Column("b", mysql.BIT(8)), Column("s", String(8)))
        assert column_targets(table, ["b", "s"]) == {"b": "bits", "s": "text"}

    def test_bit_string_to_int(self) -> None:
        df = pd.DataFrame({"c": ["10100101", "0", None, 5, "10x1", ""]}, dtype=object)
        assert _column(df, "bits") == [0b10100101, 0, None, 5, "10x1", ""]

    def test_bit_string_in_string_dtype_to_int(self) -> None:
        df = pd.DataFrame({"c": ["11", None]}, dtype="string")
        assert _column(df, "bits") == [3, None]


class TestExactNumericBinds:
    def _bind(self, column_type: object) -> object:
        table = Table("t", MetaData(), Column("n", column_type))  # type: ignore[call-overload]
        exact_numeric_binds(table)
        dialect = oracledb.dialect()
        processor = table.c.n.type.dialect_impl(dialect).bind_processor(dialect)
        value = decimal.Decimal("1.23456789012345678901")
        return processor(value) if processor else value

    def test_number_without_precision_keeps_decimal(self) -> None:
        assert self._bind(oracle.NUMBER(asdecimal=False)) == decimal.Decimal("1.23456789012345678901")

    def test_float_types_unchanged(self) -> None:
        assert isinstance(self._bind(oracle.BINARY_DOUBLE()), float)
        assert isinstance(self._bind(Float()), float)

    def test_integer_scale_unchanged(self) -> None:
        table = Table("t", MetaData(), Column("n", oracle.NUMBER(10, 0)))
        original = table.c.n.type
        exact_numeric_binds(table)
        assert table.c.n.type is original


def test_bulk_insert_uuid_and_time_into_text_columns(tmp_path: Path) -> None:
    """De extremo a extremo con SQLite: UUID y time llegan como texto a columnas de cadena."""
    engine = create_engine(f"sqlite:///{tmp_path / 'adapt.db'}")
    table = Table(
        "t", MetaData(), Column("id", Integer, primary_key=True), Column("u", String(36)), Column("h", String(15))
    )
    table.create(engine)
    df = pd.DataFrame({"id": [1, 2], "u": [UUID_1, None], "h": [dt.time(10, 20, 30), None]})
    BulkCrud(engine).bulk_insert_from_df(df, "t", generar_sql=False)
    with engine.connect() as conn:
        rows = conn.execute(select(table.c.u, table.c.h).order_by(table.c.id)).all()
    assert [tuple(row) for row in rows] == [(str(UUID_1), "10:20:30"), (None, None)]
    engine.dispose()
