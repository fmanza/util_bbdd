"""COPY binario de PostgreSQL contra un servidor real (L2.4 de la ola 15, P-05).

Con ``UTIL_BBDD_TEST_POSTGRESQL_URL`` y psycopg: el INSERT con ``pg_copy_format="auto"`` (por defecto) deja la tabla
igual que con ``"text"``, tanto en un bloque que va en binario (enteros, ``numeric``, texto, ``bytea``, fechas con y sin
zona, ``uuid``, nulos) como en uno que va en texto porque lleva JSON.
"""

from __future__ import annotations

import datetime as dt
import decimal
import os
import uuid

from collections.abc import Iterator
from typing import Any

import pandas as pd
import pytest

from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    Engine,
    Float,
    Integer,
    LargeBinary,
    MetaData,
    Numeric,
    String,
    Table,
    Uuid,
    create_engine,
    select,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import make_url

from util_bbdd.bulk import BulkCrud
from util_bbdd.bulk._execution.insert_strategies import PostgresCopyStrategy
from util_bbdd.bulk.options import ExecutionOptions

pytestmark = [pytest.mark.integration, pytest.mark.cross_db]


@pytest.fixture
def engine() -> Iterator[Engine]:
    raw = os.environ.get("UTIL_BBDD_TEST_POSTGRESQL_URL")
    if not raw:
        pytest.skip("sin UTIL_BBDD_TEST_POSTGRESQL_URL")
    eng = create_engine(make_url(raw).set(drivername="postgresql+psycopg"))
    yield eng
    eng.dispose()


def _table(name: str, *, with_json: bool) -> Table:
    columns = [
        Column("id", Integer, primary_key=True, autoincrement=False),
        Column("big", BigInteger),
        Column("amount", Numeric(14, 4)),
        Column("ratio", Float),
        Column("name", String(40)),
        Column("code", CHAR(4)),
        Column("raw", LargeBinary),
        Column("day", Date),
        Column("at", DateTime),
        Column("at_tz", DateTime(timezone=True)),
        Column("flag", Boolean),
        Column("guid", Uuid),
    ]
    if with_json:
        columns.append(Column("doc", JSONB))
    return Table(name, MetaData(), *columns)


def _frame(with_json: bool) -> pd.DataFrame:
    data: dict[str, Any] = {
        "id": [1, 2, 3],
        "big": [2**60, None, -1],
        "amount": [decimal.Decimal("12.3456"), None, decimal.Decimal("-0.0001")],
        "ratio": [0.1, None, -1e300],
        "name": ["ñandú €", None, ""],
        "code": ["ñ€", None, "abcd"],
        "raw": [b"\x00\xff", None, b""],
        "day": [dt.date(2026, 1, 2), None, dt.date(1, 1, 1)],
        "at": [dt.datetime(2026, 1, 2, 3, 4, 5, 123456), None, dt.datetime(1999, 12, 31)],
        "at_tz": [dt.datetime(2026, 1, 2, 3, 4, 5, 123456, tzinfo=dt.timezone(dt.timedelta(hours=2))), None, None],
        "flag": [True, None, False],
        "guid": [uuid.UUID(int=7), None, uuid.UUID(int=2**128 - 1)],
    }
    if with_json:
        data["doc"] = ['{"a": [1, "ñ"]}', None, "[]"]
    return pd.DataFrame({name: pd.Series(values, dtype=object) for name, values in data.items()})


def _rows(engine: Engine, table: Table) -> list[tuple[Any, ...]]:
    with engine.connect() as conn:
        return [tuple(row) for row in conn.execute(select(table).order_by(table.c.id))]


@pytest.mark.parametrize("with_json", [False, True], ids=["binario", "texto-por-json"])
def test_auto_leaves_the_same_rows_as_text(engine: Engine, with_json: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    suffix = uuid.uuid4().hex[:8]
    auto_table, text_table = (
        _table(f"zz_copy_auto_{suffix}", with_json=with_json),
        _table(f"zz_copy_text_{suffix}", with_json=with_json),
    )
    formats: list[bool] = []
    original = PostgresCopyStrategy._binary_oids

    def spy(self: PostgresCopyStrategy, *args: Any) -> list[int] | None:
        oids = original(self, *args)
        formats.append(oids is not None)
        return oids

    monkeypatch.setattr(PostgresCopyStrategy, "_binary_oids", spy)
    for table in (auto_table, text_table):
        table.create(engine)
    try:
        df = _frame(with_json)
        BulkCrud(engine).bulk_insert_from_df(df, auto_table.name, generar_sql=False)
        BulkCrud(engine, execution=ExecutionOptions(pg_copy_format="text")).bulk_insert_from_df(
            df, text_table.name, generar_sql=False
        )

        assert formats == [not with_json]  # un bloque; en binario salvo con JSON
        assert _rows(engine, auto_table) == _rows(engine, text_table)
    finally:
        for table in (auto_table, text_table):
            table.drop(engine, checkfirst=True)
