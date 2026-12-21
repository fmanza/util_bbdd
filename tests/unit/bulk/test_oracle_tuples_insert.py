"""INSERT de Oracle con tuplas posicionales (P-09, B-3 de la ola 16, ``OracleTuplesInsertStrategy``).

Cada lote va como tuplas al ``executemany`` del driver, con los ``bind_processor`` y ``setinputsizes`` que aplicaría
SQLAlchemy. Las tablas con columnas fuera de la lista segura (LOB, ``JSON``, intervalos) y las sentencias que no son un
``Insert`` van por ``connection.execute``. Con ``on_error="isolate"`` usa ``batcherrors`` él mismo. Sin BD: el dialecto
real de oracledb (sin conectar) y un cursor simulado.
"""

from __future__ import annotations

import datetime
import decimal

from typing import Any
from unittest.mock import MagicMock

import pytest

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Float,
    Integer,
    Interval,
    LargeBinary,
    MetaData,
    Numeric,
    String,
    Table,
    Text,
    create_engine,
    insert,
    text,
    update,
)
from sqlalchemy.dialects.oracle import RAW
from sqlalchemy.exc import IntegrityError

from util_bbdd.bulk import BulkCrud
from util_bbdd.bulk._execution.executors import BatchStatementExecutor
from util_bbdd.bulk._execution.insert_strategies import (
    DefaultInsertStrategy,
    InsertStrategyResolver,
    MySQLDriverExecutemanyStrategy,
    OracleTuplesInsertStrategy,
)
from util_bbdd.bulk._support import oracle_batch_errors
from util_bbdd.bulk._support.rejects import Isolator
from util_bbdd.bulk._support.sql_helpers import SqlColumns
from util_bbdd.bulk.options import ExecutionOptions

oracledb = pytest.importorskip("oracledb")

pytestmark = pytest.mark.unit

_META = MetaData()
_ITEMS = Table(
    "items",
    _META,
    Column("id", Integer, primary_key=True, autoincrement=False),
    Column("name", String(20)),
    Column("amount", Numeric(10, 2)),
    Column("ratio", Float),
    Column("flag", Boolean),
    Column("raw", RAW(4)),
    Column("at", DateTime),
    schema="app",
)
_COLS = ["id", "name", "amount", "ratio", "flag", "raw", "at"]


def _dialect() -> Any:
    from sqlalchemy.dialects.oracle import oracledb as oracledb_dialect

    return oracledb_dialect.dialect(dbapi=oracledb)


def _connection() -> MagicMock:
    connection = MagicMock()
    connection.dialect = _dialect()
    connection.in_transaction.return_value = True
    return connection


def _cursor(connection: MagicMock) -> MagicMock:
    cursor: MagicMock = connection.connection.cursor.return_value
    return cursor


def _block(rows: list[tuple[Any, ...]], cols: list[str] | None = None) -> SqlColumns:
    keys = cols or _COLS
    return SqlColumns(keys, [list(column) for column in zip(*rows, strict=True)])


_ROWS: list[tuple[Any, ...]] = [
    (1, "ña €", 1.255, 0.5, True, b"\x00\x01", datetime.datetime(2026, 1, 2, 3, 4, 5, 6)),
    (2, None, None, None, None, None, None),
]


def _expected_sizes(table: Table, cols: list[str]) -> list[Any]:
    dialect = _dialect()
    sizes: list[Any] = []
    for name in cols:
        dbapi_type = table.c[name].type.dialect_impl(dialect).get_dbapi_type(oracledb)
        sizes.append(dbapi_type if dbapi_type in dialect.include_set_input_sizes else None)
    return sizes


def test_columns_go_as_tuples_with_sqlalchemy_conversions() -> None:
    connection = _connection()

    OracleTuplesInsertStrategy().execute_columns(connection=connection, stmt=insert(_ITEMS), block=_block(_ROWS))

    cursor = _cursor(connection)
    sql, rows = cursor.executemany.call_args.args
    assert (
        sql
        == (
            'INSERT INTO app.items (id, name, amount, ratio, flag, "raw", at) VALUES (:1, :2, :3, :4, :5, :6, :7)'  # RAW, reservada
        )
    )
    assert cursor.executemany.call_args.kwargs == {}
    # NUMBER(10,2): el bind_processor de SQLAlchemy cuantiza el float a Decimal; Boolean va como entero.
    assert isinstance(rows[0][2], decimal.Decimal)
    assert rows[0][2].as_tuple().exponent == -2
    assert rows[0][4] in (1, True)
    assert rows[0][1] == "ña €"
    assert rows[1] == (2, None, None, None, None, None, None)
    cursor.setinputsizes.assert_called_once_with(*_expected_sizes(_ITEMS, _COLS))
    cursor.close.assert_called_once()
    connection.execute.assert_not_called()


def test_values_match_what_sqlalchemy_would_bind() -> None:
    """Cada valor es el que da el ``bind_processor`` del tipo en el dialecto (el mismo que aplica SQLAlchemy)."""
    connection = _connection()
    dialect = connection.dialect

    OracleTuplesInsertStrategy().execute_columns(connection=connection, stmt=insert(_ITEMS), block=_block(_ROWS))

    rows = _cursor(connection).executemany.call_args.args[1]
    for position, name in enumerate(_COLS):
        processor = _ITEMS.c[name].type.dialect_impl(dialect).bind_processor(dialect)
        expected = processor(_ROWS[0][position]) if processor else _ROWS[0][position]
        assert rows[0][position] == expected
        assert type(rows[0][position]) is type(expected)


def test_records_path_sends_the_same_sql_and_rows() -> None:
    by_columns, by_records = _connection(), _connection()
    records = [dict(zip(_COLS, row, strict=True)) for row in _ROWS]

    OracleTuplesInsertStrategy().execute_columns(connection=by_columns, stmt=insert(_ITEMS), block=_block(_ROWS))
    OracleTuplesInsertStrategy().execute(connection=by_records, stmt=insert(_ITEMS), records=records)

    assert _cursor(by_records).executemany.call_args == _cursor(by_columns).executemany.call_args
    assert _cursor(by_records).setinputsizes.call_args == _cursor(by_columns).setinputsizes.call_args


@pytest.mark.parametrize("unsafe", [Text, LargeBinary, JSON, Interval])
def test_tables_with_unsafe_columns_use_sqlalchemy(unsafe: Any) -> None:
    table = Table("t", MetaData(), Column("id", Integer), Column("other", unsafe))
    connection = _connection()

    OracleTuplesInsertStrategy().execute_columns(
        connection=connection, stmt=insert(table), block=_block([(1, None), (2, None)], ["id", "other"])
    )

    stmt, records = connection.execute.call_args.args
    assert records == [{"id": 1, "other": None}, {"id": 2, "other": None}]
    _cursor(connection).executemany.assert_not_called()


def test_column_not_in_table_uses_sqlalchemy() -> None:
    connection = _connection()

    OracleTuplesInsertStrategy().execute(connection=connection, stmt=insert(_ITEMS), records=[{"id": 1, "nope": 2}])

    assert connection.execute.call_args.args[1] == [{"id": 1, "nope": 2}]
    _cursor(connection).executemany.assert_not_called()


def test_non_insert_statements_and_empty_batches() -> None:
    connection = _connection()
    strategy = OracleTuplesInsertStrategy()
    stmt = text("INSERT INTO items (id) VALUES (:id)")

    strategy.execute(connection=connection, stmt=stmt, records=[{"id": 1}])
    strategy.execute(connection=connection, stmt=update(_ITEMS), records=[{"id": 2}])
    strategy.execute(connection=connection, stmt=insert(_ITEMS), records=[])
    strategy.execute_columns(connection=connection, stmt=insert(_ITEMS), block=SqlColumns(_COLS, [[]] * 7))

    assert [c.args[1] for c in connection.execute.call_args_list] == [[{"id": 1}], [{"id": 2}]]
    _cursor(connection).executemany.assert_not_called()


def test_no_setinputsizes_when_no_column_needs_it() -> None:
    table = Table("plain", MetaData(), Column("id", Integer), Column("name", String(10)))
    connection = _connection()
    sizes = _expected_sizes(table, ["id", "name"])

    OracleTuplesInsertStrategy().execute_columns(
        connection=connection, stmt=insert(table), block=_block([(1, "a")], ["id", "name"])
    )

    if all(size is None for size in sizes):
        _cursor(connection).setinputsizes.assert_not_called()
    else:
        _cursor(connection).setinputsizes.assert_called_once_with(*sizes)


def test_begins_the_transaction_if_needed() -> None:
    connection = _connection()
    connection.in_transaction.return_value = False

    OracleTuplesInsertStrategy().execute_columns(connection=connection, stmt=insert(_ITEMS), block=_block(_ROWS))

    connection.begin.assert_called_once()


def test_driver_errors_are_wrapped_like_sqlalchemy() -> None:
    connection = _connection()
    connection.dialect.is_disconnect = lambda *_a: False
    _cursor(connection).executemany.side_effect = oracledb.IntegrityError("ORA-00001: unique constraint violated")

    with pytest.raises(IntegrityError):
        OracleTuplesInsertStrategy().execute_columns(connection=connection, stmt=insert(_ITEMS), block=_block(_ROWS))

    _cursor(connection).close.assert_called_once()


def test_uses_batcherrors_when_a_collector_is_active() -> None:
    connection = _connection()
    cursor = _cursor(connection)
    cursor.getbatcherrors.return_value = ["error-1"]

    with oracle_batch_errors.collect() as errors:
        OracleTuplesInsertStrategy().execute_columns(connection=connection, stmt=insert(_ITEMS), block=_block(_ROWS))

    assert cursor.executemany.call_args.kwargs == {"batcherrors": True}
    assert errors == ["error-1"]


# ------------------------------------------------------------------------------------------- aislador (on_error)


class _Savepoints:
    def __init__(self) -> None:
        self.log: list[str] = []

    def begin_nested(self) -> Any:
        log = self.log

        class _Savepoint:
            def commit(self) -> None:
                log.append("commit")

            def rollback(self) -> None:
                log.append("rollback")

        log.append("savepoint")
        return _Savepoint()


class _BatchError:
    def __init__(self, offset: int) -> None:
        self.offset = offset
        self.full_code = "ORA-12899"

    def __str__(self) -> str:
        return f"{self.full_code}: value too large for column"


def test_isolator_sends_the_block_once_with_batcherrors() -> None:
    """Con la estrategia de tuplas, el bloque va una vez con ``batcherrors`` (ORA-12899 se aísla), sin bisección."""
    rejected: list[tuple[int, dict[str, Any]]] = []
    isolator = Isolator(on_reject=lambda p, v, _e: rejected.append((p, dict(v))), batch_errors=True)
    block = SqlColumns(["id"], [[10, 11, 12]])
    sends: list[int] = []

    def send_columns(columns: Any) -> None:
        sends.append(len(columns))
        sink = oracle_batch_errors.active_sink()
        assert sink is not None
        sink.append(_BatchError(1))

    def send_records(_records: Any) -> None:
        raise AssertionError("no debe pasar a registros")

    connection = _Savepoints()
    isolator.run_columns(connection, block, send_columns, send_records, first_row=50, batch_errors=True)

    assert sends == [3]
    assert rejected == [(51, {"id": 11})]
    assert connection.log == ["savepoint", "commit"]


def test_isolator_keeps_bisection_for_strategies_without_batcherrors() -> None:
    isolator = Isolator(on_reject=lambda *_a: None, batch_errors=True)
    block = SqlColumns(["id"], [[1, 2]])
    seen: list[Any] = []

    isolator.run_columns(
        _Savepoints(),
        block,
        lambda columns: seen.append(oracle_batch_errors.active_sink()),
        lambda _r: None,
        first_row=0,
    )

    assert seen == [None]  # sin colector: camino de siempre


# ------------------------------------------------------------------------------------------- resolución y opción


def test_resolver_picks_it_for_oracledb_only_and_when_enabled() -> None:
    resolver = InsertStrategyResolver()
    assert isinstance(resolver.resolve("oracle", "oracle+oracledb"), OracleTuplesInsertStrategy)
    assert isinstance(resolver.resolve("oracle", "oracle"), OracleTuplesInsertStrategy)  # oracledb por defecto
    assert isinstance(resolver.resolve("oracle", "oracle+cx_oracle"), DefaultInsertStrategy)
    assert isinstance(resolver.resolve("sqlite", "sqlite"), DefaultInsertStrategy)
    assert isinstance(
        InsertStrategyResolver(oracle_tuples=False).resolve("oracle", "oracle+oracledb"), DefaultInsertStrategy
    )


def test_bulk_crud_honours_insert_via_tuples_oracle() -> None:
    engine = create_engine("oracle+oracledb://u:p@127.0.0.1:1/?service_name=x")  # no conecta
    on = BulkCrud(engine)
    off = BulkCrud(engine, execution=ExecutionOptions(insert_via_tuples_oracle=False))
    custom = BulkCrud(
        engine,
        execution=ExecutionOptions(
            insert_via_tuples_oracle=True,
            insert_resolver=InsertStrategyResolver(
                default_strategy=MySQLDriverExecutemanyStrategy(), oracle_tuples=False
            ),
        ),
    )

    assert isinstance(on._batch_statement_executor.insert_strategy, OracleTuplesInsertStrategy)
    assert on._batch_statement_executor.supports_columns
    assert isinstance(off._batch_statement_executor.insert_strategy, DefaultInsertStrategy)
    assert isinstance(custom._batch_statement_executor.insert_strategy, MySQLDriverExecutemanyStrategy)


def test_executor_passes_batch_errors_to_the_isolator() -> None:
    engine = create_engine("oracle+oracledb://u:p@127.0.0.1:1/?service_name=x")
    executor = BatchStatementExecutor(engine=engine, chunk_size=10)
    calls: list[dict[str, Any]] = []

    class _Isolator:
        def run_columns(self, *_args: Any, **kwargs: Any) -> None:
            calls.append(kwargs)

    executor.isolator = _Isolator()  # type: ignore[assignment]
    executor.session.connection = MagicMock()
    executor.execute_columns(block=SqlColumns(["id"], [[1]]), stmt=insert(_ITEMS))

    assert calls == [{"first_row": 0, "batch_errors": True}]
