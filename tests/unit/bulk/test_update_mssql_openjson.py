"""UPDATE de SQL Server por conjuntos con OPENJSON (U-13.6, util_bbdd_web G76).

Una sentencia y un parámetro JSON por lote en lugar de un UPDATE por fila. El lote va por ``executemany`` (``stmt``)
si alguna columna no se convierte exacta en el ``WITH`` de OPENJSON o si la base de datos no tiene OPENJSON.
"""

from __future__ import annotations

import datetime
import decimal
import json

from typing import Any
from unittest.mock import MagicMock

import pytest

from sqlalchemy import Boolean, Column, Date, DateTime, Float, Integer, MetaData, Numeric, String, Table, Text
from sqlalchemy.dialects import mssql
from sqlalchemy.dialects.mssql import DATETIME2, NVARCHAR, VARCHAR

from util_bbdd.bulk import BulkUpdateStrategy
from util_bbdd.bulk._execution.delete_strategies import MSSQLOpenJsonDeleteStrategy
from util_bbdd.bulk._execution.mssql_update import MSSQLOpenJsonUpdateStrategy, _json_column
from util_bbdd.bulk._execution.parallel_planner import ParallelPlanner, PlanInput
from util_bbdd.bulk._execution.staging_update import resolve_update_strategy
from util_bbdd.bulk.options import ParallelOptions

pytestmark = pytest.mark.unit

_META = MetaData()
_ITEMS = Table(
    "items",
    _META,
    Column("id", Integer, primary_key=True),
    Column("name", NVARCHAR(20)),
    Column("amount", Numeric(12, 2)),
    Column("at", DATETIME2),
    schema="dbo",
)
_PAIRS = Table(
    "pairs", _META, Column("a", Integer, primary_key=True), Column("b", String(5), primary_key=True), Column("v", Float)
)


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    MSSQLOpenJsonDeleteStrategy._compatibility.clear()


def _connection(level: Any = 160) -> MagicMock:
    connection = MagicMock()
    connection.dialect = mssql.dialect()
    connection.engine = None  # sin caché por engine
    connection.execute.return_value.scalar.return_value = level
    return connection


def _strategy(table: Table = _ITEMS, pk: list[str] | None = None, cols: list[str] | None = None) -> Any:
    return MSSQLOpenJsonUpdateStrategy(table=table, pk_cols=pk or ["id"], update_cols=cols or ["name", "amount", "at"])


def test_one_statement_and_one_json_parameter_per_batch() -> None:
    connection = _connection()
    stmt = object()
    records = [
        {"id": 1, "name": "ña", "amount": decimal.Decimal("1.50"), "at": datetime.datetime(2026, 1, 2, 3, 4, 5, 6)},
        {"id": 2, "name": None, "amount": None, "at": None},
    ]

    _strategy().execute(connection=connection, stmt=stmt, records=records)

    sql, params = connection.execute.call_args.args
    assert str(sql) == (
        "UPDATE _bulk_upd_t SET name = _bulk_upd_s.name, amount = _bulk_upd_s.amount, at = _bulk_upd_s.at "
        "FROM dbo.items AS _bulk_upd_t JOIN OPENJSON(:j) WITH (id INTEGER '$[0]', name NVARCHAR(20) '$[1]', "
        "amount NUMERIC(12, 2) '$[2]', at DATETIME2 '$[3]') AS _bulk_upd_s ON _bulk_upd_t.id = _bulk_upd_s.id"
    )
    assert json.loads(params["j"]) == [[1, "ña", "1.50", "2026-01-02T03:04:05.000006"], [2, None, None, None]]
    assert all(call.args[0] is not stmt for call in connection.execute.call_args_list)


def test_composite_pk_last_occurrence_wins_and_null_pk_is_skipped() -> None:
    connection = _connection()
    records = [
        {"a": 1, "b": "x", "v": 1.0},
        {"a": None, "b": "x", "v": 9.0},
        {"a": 1, "b": "x", "v": 2.5},
        {"a": 2, "b": "y", "v": None},
    ]

    _strategy(_PAIRS, ["a", "b"], ["v"]).execute(connection=connection, stmt=object(), records=records)

    sql, params = connection.execute.call_args.args
    assert "ON _bulk_upd_t.a = _bulk_upd_s.a AND _bulk_upd_t.b = _bulk_upd_s.b" in str(sql)
    assert json.loads(params["j"]) == [[1, "x", 2.5], [2, "y", None]]


@pytest.mark.parametrize(
    "record",
    [
        {"id": 1, "name": "x" * 21, "amount": None, "at": None},  # no cabe: SQL Server truncaría
        {"id": 1, "name": None, "amount": decimal.Decimal("1.005"), "at": None},  # se redondearía
        {"id": 1, "name": None, "amount": None, "at": datetime.datetime(2026, 1, 1, tzinfo=datetime.UTC)},
        {"id": 1, "name": b"bytes", "amount": None, "at": None},
    ],
)
def test_inexact_batches_go_by_executemany(record: dict[str, Any]) -> None:
    connection = _connection()
    stmt = object()

    _strategy().execute(connection=connection, stmt=stmt, records=[record])

    sent = {key: value for key, value in record.items() if key != "id"}  # la PK original no va al SET (B-12)
    connection.execute.assert_called_once_with(stmt, [sent])


@pytest.mark.parametrize("level", [120, None])
def test_without_openjson_goes_by_executemany(level: Any) -> None:
    connection = _connection(level)
    stmt = object()
    records = [{"id": 1, "name": "a", "amount": None, "at": None}]

    _strategy().execute(connection=connection, stmt=stmt, records=records)

    assert connection.execute.call_args.args == (stmt, [{"name": "a", "amount": None, "at": None}])


@pytest.mark.parametrize(
    ("values", "column_type", "expected"),
    [
        ([True, None, False], Boolean(), [True, None, False]),
        ([1, 0], Boolean(), None),  # int en BIT: executemany
        ([1.25, None], Float(), [1.25, None]),
        ([float("nan")], Float(), None),
        ([1.5], Numeric(10, 2), None),  # float en DECIMAL: executemany
        ([datetime.date(2026, 1, 2)], Date(), ["2026-01-02"]),
        ([datetime.datetime(2026, 1, 2)], DateTime(), None),  # DATETIME heredado (3,33 ms)
        (["abc"], Text(), None),
        (["ñ"], VARCHAR(5), None),  # no ASCII en VARCHAR: best fit del code page
        (["ñ"], NVARCHAR(5), ["ñ"]),
        ([1, "1"], Integer(), None),  # tipos mezclados
        ([None, None], Integer(), [None, None]),
    ],
)
def test_json_column(values: list[Any], column_type: Any, expected: list[Any] | None) -> None:
    assert _json_column(values, column_type) == expected


def test_resolve_mssql() -> None:
    available = resolve_update_strategy(_connection(), enabled=True, schema=None)
    MSSQLOpenJsonDeleteStrategy._compatibility.clear()
    old = resolve_update_strategy(_connection(120), enabled=True, schema=None)
    disabled = resolve_update_strategy(_connection(), enabled=False, schema=None)

    assert available == BulkUpdateStrategy("staging", "BULK_UPDATE_STAGING_AVAILABLE")
    assert old == BulkUpdateStrategy("executemany", "BULK_UPDATE_OPENJSON_UNAVAILABLE")
    assert disabled == BulkUpdateStrategy("executemany", "BULK_UPDATE_STAGING_DISABLED")


@pytest.mark.parametrize("staging_update", [True, False])
def test_parallel_update_rule_of_mssql_does_not_depend_on_staging(staging_update: bool) -> None:
    """La regla paralela del UPDATE de SQL Server se midió sin tabla temporal: no se exige (como antes de 7.2.0)."""
    plan = ParallelPlanner.plan(
        PlanInput(
            dialect="mssql",
            operation="update",
            rows=2_000_000,
            options=ParallelOptions(mode="auto"),
            staging_update=staging_update,
        )
    )
    assert plan.workers == 4


def test_pymssql_plain_decimals_are_decimals() -> None:
    """Con pymssql los registros llevan ``_PlainDecimal`` (PD-13): mismo valor, también por OPENJSON."""
    from util_bbdd.bulk._execution._driver_quirks import _PlainDecimal

    assert _json_column([_PlainDecimal("0E-10"), None], Numeric(12, 10)) == ["0.0000000000", None]


def test_legacy_datetime_in_update_columns() -> None:
    """``DATETIME`` heredado en columnas a actualizar: leído como DATETIME2(7), en milisegundos."""
    table = Table("legacy", MetaData(), Column("id", Integer, primary_key=True), Column("old", DateTime))
    connection = _connection()
    at = datetime.datetime(2026, 1, 2, 3, 4, 5, 123456)

    _strategy(table, ["id"], ["old"]).execute(connection=connection, stmt=object(), records=[{"id": 1, "old": at}])

    sql, params = connection.execute.call_args.args
    assert "old DATETIME2(7) '$[1]'" in str(sql)
    assert json.loads(params["j"]) == [[1, "2026-01-02T03:04:05.123"]]  # milisegundos, como el driver
    assert _json_column([at], DateTime(), legacy_datetime=True) == ["2026-01-02T03:04:05.123"]
    assert _json_column([at], DateTime()) is None  # sin legacy_datetime


def test_legacy_datetime_pk_is_compared_as_datetime() -> None:
    """9.3.0: ``DATETIME`` como PK va por OPENJSON en ms y el ``ON`` compara con ``CAST(… AS DATETIME)``."""
    table = Table("legacy_pk", MetaData(), Column("at", DateTime, primary_key=True), Column("v", Integer))
    connection = _connection()
    at = datetime.datetime(2026, 1, 2, 3, 4, 5, 998999)

    _strategy(table, ["at"], ["v"]).execute(connection=connection, stmt=object(), records=[{"at": at, "v": 1}])

    sql, params = connection.execute.call_args.args
    assert "at DATETIME2(7) '$[0]'" in str(sql)
    assert "ON _bulk_upd_t.at = CAST(_bulk_upd_s.at AS DATETIME)" in str(sql)
    assert json.loads(params["j"]) == [["2026-01-02T03:04:05.998", 1]]
