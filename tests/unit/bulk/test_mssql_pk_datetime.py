"""PK de fecha en el UPDATE y el DELETE de SQL Server (9.3.0, sesión ``2026-12-20-fix-mssql-pk-datetime``).

Con pyodbc y mssql-python el parámetro de un ``DATETIME`` llegaba como ``datetime2`` y no coincidía con el valor
guardado; ahora va truncado a milisegundos y con ``CAST`` al tipo de la columna, solo en SQL Server y solo en
``DATETIME``/``SMALLDATETIME``.
"""

from __future__ import annotations

import datetime

import pandas as pd
import pytest

from sqlalchemy import Column, DateTime, Integer, MetaData, Table, create_engine, select, update
from sqlalchemy.dialects import mssql, sqlite
from sqlalchemy.dialects.mssql import DATETIME2, SMALLDATETIME

from util_bbdd.bulk import BulkCrud
from util_bbdd.bulk._execution.mssql_datetime import (
    datetime_json,
    is_legacy_datetime,
    pk_bind,
    pk_placeholder,
    pk_value,
    truncate_to_ms,
)

pytestmark = pytest.mark.unit

_AT = datetime.datetime(2026, 1, 2, 3, 4, 5, 998999)
_TABLE = Table("t", MetaData(), Column("at", DateTime, primary_key=True), Column("v", Integer))


@pytest.mark.parametrize(
    ("column_type", "expected"),
    [(DateTime(), True), (mssql.DATETIME(), True), (SMALLDATETIME(), True), (DATETIME2(), False), (Integer(), False)],
)
def test_is_legacy_datetime(column_type: object, expected: bool) -> None:
    assert is_legacy_datetime(column_type) is expected


def test_truncate_to_ms() -> None:
    assert truncate_to_ms(_AT) == _AT.replace(microsecond=998000)
    assert truncate_to_ms(pd.Timestamp(_AT)) == _AT.replace(microsecond=998000)
    assert type(truncate_to_ms(pd.Timestamp(_AT))) is datetime.datetime
    assert truncate_to_ms("x") == "x"
    assert truncate_to_ms(None) is None


def test_pk_bind_casts_only_legacy_datetime_in_sqlserver() -> None:
    where = _TABLE.c.at == pk_bind(_TABLE.c.at, "pk_at", "mssql")
    assert str(where.compile(dialect=mssql.dialect())) == "t.at = CAST(:pk_at AS DATETIME)"
    assert str((_TABLE.c.at == pk_bind(_TABLE.c.at, "pk_at", "sqlite")).compile(dialect=sqlite.dialect())) == (
        "t.at = ?"
    )
    assert str((_TABLE.c.v == pk_bind(_TABLE.c.v, "pk_v", "mssql")).compile(dialect=mssql.dialect())) == "t.v = :pk_v"


def test_pk_bind_truncates_the_parameter() -> None:
    stmt = update(_TABLE).where(_TABLE.c.at == pk_bind(_TABLE.c.at, "pk_at", "mssql")).values(v=1)
    compiled = stmt.compile(dialect=mssql.dialect())
    processors = compiled._bind_processors  # noqa: SLF001 - el TypeDecorator se aplica aquí
    assert processors["pk_at"](_AT) == _AT.replace(microsecond=998000)


def test_placeholder_and_value_only_in_sqlserver() -> None:
    assert pk_placeholder(_TABLE.c.at, "p", mssql.dialect()) == "CAST(:p AS DATETIME)"
    assert pk_value(_TABLE.c.at, _AT, mssql.dialect()) == _AT.replace(microsecond=998000)
    assert pk_placeholder(_TABLE.c.at, "p", sqlite.dialect()) == ":p"
    assert pk_value(_TABLE.c.at, _AT, sqlite.dialect()) == _AT
    assert pk_placeholder(_TABLE.c.v, "p", mssql.dialect()) == ":p"


def test_datetime_json() -> None:
    assert datetime_json([_AT, None, pd.NaT], DateTime()) == ["2026-01-02T03:04:05.998", None, None]
    assert datetime_json([_AT], DATETIME2()) == ["2026-01-02T03:04:05.998999"]
    assert datetime_json([_AT.replace(microsecond=0)], DATETIME2()) == ["2026-01-02T03:04:05.000000"]
    assert datetime_json([_AT.replace(tzinfo=datetime.UTC)], DateTime()) is None
    assert datetime_json([datetime.date(2026, 1, 2)], DateTime()) is None
    assert datetime_json([_AT], Integer()) is None


def test_update_and_delete_by_datetime_pk_unchanged_in_sqlite() -> None:
    engine = create_engine("sqlite://")
    table = Table("t", MetaData(), Column("at", DateTime, primary_key=True), Column("v", Integer))
    table.create(engine)
    crud = BulkCrud(engine)
    crud.bulk_insert_from_df(pd.DataFrame({"at": [_AT], "v": [0]}), "t", generar_sql=False)

    crud.bulk_update_from_df(pd.DataFrame({"at": [_AT], "v": [1]}), "t", generar_sql=False)
    with engine.connect() as conn:
        assert conn.execute(select(table.c.v)).scalar() == 1
    crud.bulk_delete_from_df(pd.DataFrame({"at": [_AT]}), "t", generar_sql=False)
    with engine.connect() as conn:
        assert conn.execute(select(table)).fetchall() == []
