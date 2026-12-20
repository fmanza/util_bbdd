"""INSERT de SQL Server por conjuntos con OPENJSON (L1.1 de la ola 15, P-02).

Una sentencia y un parámetro JSON por lote en lugar de un viaje por fila. El lote va por ``executemany`` (``stmt``) si
alguna columna no se convierte exacta en el ``WITH`` de OPENJSON, si ``stmt`` no es un ``Insert`` o si la base de datos
no tiene OPENJSON. Solo con pymssql y ``ExecutionOptions(insert_via_openjson=True)`` (por defecto).
"""

from __future__ import annotations

import datetime
import decimal
import json

from typing import Any
from unittest.mock import MagicMock

import pytest

from sqlalchemy import Column, DateTime, Identity, Integer, LargeBinary, MetaData, Numeric, Table, insert, text
from sqlalchemy.dialects import mssql
from sqlalchemy.dialects.mssql import DATETIME2, NVARCHAR

from util_bbdd.bulk._execution.batch import DefaultInsertStrategy, InsertStrategyResolver
from util_bbdd.bulk._execution.delete_strategies import MSSQLOpenJsonDeleteStrategy
from util_bbdd.bulk._execution.mssql_insert import MSSQLOpenJsonInsertStrategy

pytestmark = pytest.mark.unit

_META = MetaData()
_ITEMS = Table(
    "items",
    _META,
    Column("id", Integer, primary_key=True, autoincrement=False),
    Column("name", NVARCHAR(20)),
    Column("amount", Numeric(12, 2)),
    Column("at", DATETIME2),
    Column("legacy", DateTime),
    Column("blob", LargeBinary),
    schema="dbo",
)
_AUTO = Table("auto", _META, Column("id", Integer, Identity(), primary_key=True), Column("name", NVARCHAR(20)))


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    MSSQLOpenJsonDeleteStrategy._compatibility.clear()


def _connection(level: Any = 160) -> MagicMock:
    connection = MagicMock()
    connection.dialect = mssql.dialect()
    connection.engine = None  # sin caché por engine
    connection.execute.return_value.scalar.return_value = level
    return connection


def test_one_insert_select_and_one_json_parameter_per_batch() -> None:
    connection = _connection()
    stmt = insert(_ITEMS)
    records = [
        {
            "id": 1,
            "name": "ña",
            "amount": decimal.Decimal("1.50"),
            "at": datetime.datetime(2026, 1, 2, 3, 4, 5, 6),
            "legacy": datetime.datetime(2026, 1, 2, 3, 4, 5, 123456),
        },
        {"id": 2, "name": None, "amount": None, "at": None, "legacy": None},
    ]

    MSSQLOpenJsonInsertStrategy().execute(connection=connection, stmt=stmt, records=records)

    sql, params = connection.execute.call_args.args
    assert str(sql) == (
        "INSERT INTO dbo.items (id, name, amount, at, legacy) SELECT id, name, amount, at, legacy FROM OPENJSON(:j) "
        "WITH (id INTEGER '$[0]', name NVARCHAR(20) '$[1]', amount NUMERIC(12, 2) '$[2]', at DATETIME2 '$[3]', "
        "legacy DATETIME2(7) '$[4]')"
    )
    # DATETIME heredado: milisegundos, como los envía el driver (SQL Server redondea a 1/300 s al asignar)
    assert json.loads(params["j"]) == [
        [1, "ña", "1.50", "2026-01-02T03:04:05.000006", "2026-01-02T03:04:05.123"],
        [2, None, None, None, None],
    ]


def test_identity_column_turns_identity_insert_on_and_always_off() -> None:
    connection = _connection()

    MSSQLOpenJsonInsertStrategy().execute(connection=connection, stmt=insert(_AUTO), records=[{"id": 7, "name": "x"}])

    sql = str(connection.execute.call_args.args[0])
    assert sql.startswith("SET IDENTITY_INSERT auto ON; BEGIN TRY INSERT INTO auto (id, name) SELECT id, name")
    assert sql.endswith(
        "END TRY BEGIN CATCH SET IDENTITY_INSERT auto OFF; THROW; END CATCH; SET IDENTITY_INSERT auto OFF"
    )


def test_identity_left_to_the_engine_needs_no_identity_insert() -> None:
    connection = _connection()

    MSSQLOpenJsonInsertStrategy().execute(connection=connection, stmt=insert(_AUTO), records=[{"name": "x"}])

    assert str(connection.execute.call_args.args[0]).startswith("INSERT INTO auto (name) SELECT name FROM OPENJSON")


@pytest.mark.parametrize(
    "records",
    [
        [{"id": 1, "blob": b"\x00\x01"}],  # binarios: por la ruta actual
        [{"id": 1, "name": "x" * 21}],  # no cabe: el driver daría el error de truncado
        [{"id": 1, "at": datetime.datetime(2026, 1, 1, tzinfo=datetime.UTC)}],  # con zona
        [{"id": 1, "amount": decimal.Decimal("1.5")}, {"id": 2, "amount": 1.5}],  # tipos mezclados
        [{"id": 1, "name": "a"}, {"id": 2}],  # claves distintas
    ],
)
def test_batches_that_would_not_be_exact_go_by_executemany(records: list[dict[str, Any]]) -> None:
    connection = _connection()
    stmt = insert(_ITEMS)

    MSSQLOpenJsonInsertStrategy().execute(connection=connection, stmt=stmt, records=records)

    connection.execute.assert_called_once_with(stmt, records)


def test_large_binary_batches_go_by_executemany_in_byte_bounded_slices(monkeypatch: pytest.MonkeyPatch) -> None:
    """H-1 (ola 15): pymssql envía los binarios como literales hexadecimales en el texto de la sentencia; un lote de 400
    filas con 130 MB de BLOB cortaba la conexión. El lote se envía en trozos de ``max_executemany_bytes`` como mucho."""
    monkeypatch.setattr(MSSQLOpenJsonInsertStrategy, "max_executemany_bytes", 100)
    connection = _connection()
    stmt = insert(_ITEMS)
    records = [{"id": i, "blob": b"x" * size} for i, size in enumerate([60, 30, 20, 150, 10, 10])]

    MSSQLOpenJsonInsertStrategy().execute(connection=connection, stmt=stmt, records=records)

    slices = [call.args[1] for call in connection.execute.call_args_list]
    assert [[r["id"] for r in part] for part in slices] == [[0, 1], [2], [3], [4, 5]]


def test_text_statements_and_old_compatibility_levels_go_by_executemany() -> None:
    stmt = text("INSERT INTO items (id) VALUES (:id)")
    connection = _connection()
    MSSQLOpenJsonInsertStrategy().execute(connection=connection, stmt=stmt, records=[{"id": 1}])
    connection.execute.assert_called_once_with(stmt, [{"id": 1}])

    old = _connection(level=120)
    MSSQLOpenJsonInsertStrategy().execute(connection=old, stmt=insert(_ITEMS), records=[{"id": 1}])
    assert old.execute.call_args.args[1] == [{"id": 1}]


def test_resolver_only_picks_it_with_pymssql_and_when_enabled() -> None:
    resolver = InsertStrategyResolver()
    assert isinstance(resolver.resolve("mssql", "mssql+pymssql"), MSSQLOpenJsonInsertStrategy)
    assert isinstance(resolver.resolve("mssql", "mssql+pyodbc"), DefaultInsertStrategy)
    assert isinstance(resolver.resolve("oracle", "oracle+cx_oracle"), DefaultInsertStrategy)
    assert isinstance(
        InsertStrategyResolver(mssql_openjson=False).resolve("mssql", "mssql+pymssql"), DefaultInsertStrategy
    )


def test_bulk_crud_honours_insert_via_openjson() -> None:
    from sqlalchemy import create_engine

    from util_bbdd.bulk import BulkCrud
    from util_bbdd.bulk.options import ExecutionOptions

    engine = create_engine("mssql+pymssql://u:p@127.0.0.1:1/x")  # no conecta: solo resuelve la estrategia
    on = BulkCrud(engine)
    off = BulkCrud(engine, execution=ExecutionOptions(insert_via_openjson=False))

    assert isinstance(on._batch_statement_executor.insert_strategy, MSSQLOpenJsonInsertStrategy)
    assert isinstance(off._batch_statement_executor.insert_strategy, DefaultInsertStrategy)
