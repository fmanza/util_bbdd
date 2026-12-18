"""INSERT de SQL Server por conjuntos con OPENJSON contra un servidor real (L1.1 de la ola 15, P-02).

Con ``UTIL_BBDD_TEST_MSSQL_URL`` y pymssql (la única vía que usa OPENJSON): el INSERT por defecto deja la tabla igual que
el ``executemany`` (``insert_via_openjson=False``) con DECIMAL, DATETIME (redondeo a 1/300 s), NVARCHAR(MAX), VARCHAR,
BIT, FLOAT, nulos, VARBINARY (por la ruta actual) e IDENTITY con valores explícitos. La excepción es ``DATETIME2``: el
``executemany`` de pymssql lo trunca a milisegundos (medido) y OPENJSON guarda los microsegundos del origen. Un error
dentro del INSERT no deja ``IDENTITY_INSERT`` activo y ``on_error="isolate"`` aparta la fila que viola un CHECK.
"""

from __future__ import annotations

import datetime
import decimal
import os
import uuid

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from sqlalchemy import (
    CheckConstraint,
    Column,
    Engine,
    Float,
    Identity,
    Integer,
    MetaData,
    Table,
    create_engine,
    event,
    select,
)
from sqlalchemy.dialects.mssql import BIT, DATETIME, DATETIME2, DECIMAL, NVARCHAR, VARBINARY, VARCHAR
from sqlalchemy.engine import make_url

from util_bbdd.bulk import BulkCrud
from util_bbdd.bulk.options import ExecutionOptions, RejectOptions

pytestmark = [pytest.mark.integration, pytest.mark.cross_db]


@pytest.fixture
def engine() -> Iterator[Engine]:
    raw = os.environ.get("UTIL_BBDD_TEST_MSSQL_URL")
    if not raw:
        pytest.skip("sin UTIL_BBDD_TEST_MSSQL_URL")
    eng = create_engine(make_url(raw).set(drivername="mssql+pymssql", query={}))
    yield eng
    eng.dispose()


def _typed(name: str, *, identity: bool = False) -> Table:
    pk = Column("id", Integer, Identity(), primary_key=True) if identity else Column("id", Integer, primary_key=True)
    return Table(
        name,
        MetaData(),
        pk,
        Column("amount", DECIMAL(12, 2)),
        Column("at2", DATETIME2),
        Column("at1", DATETIME),
        Column("txt", NVARCHAR(None)),
        Column("code", VARCHAR(10)),
        Column("flag", BIT),
        Column("ratio", Float),
        Column("raw", VARBINARY(None)),
        CheckConstraint("amount IS NULL OR amount >= 0", name=f"ck_{name}"),
    )


@pytest.fixture
def pair(engine: Engine, request: pytest.FixtureRequest) -> Iterator[tuple[Table, Table]]:
    identity = getattr(request, "param", False)
    suffix = uuid.uuid4().hex[:8]
    tables = (_typed(f"zz_util_bbdd_ins_oj_{suffix}", identity=identity), _typed(f"zz_util_bbdd_ins_em_{suffix}"))
    if identity:
        tables = (tables[0], _typed(f"zz_util_bbdd_ins_em_{suffix}", identity=True))
    for table in tables:
        table.create(engine)
    try:
        yield tables
    finally:
        for table in tables:
            table.drop(engine, checkfirst=True)


def _frame(with_binary: bool = False) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "id": [1, 2, 3, 4],
            "amount": [decimal.Decimal("10.25"), None, decimal.Decimal("0.01"), decimal.Decimal("9999999999.99")],
            "at2": [datetime.datetime(2026, 1, 2, 3, 4, 5, 123456), None, datetime.datetime(1900, 1, 1), None],
            "at1": [datetime.datetime(2026, 1, 2, 3, 4, 5, 998999), datetime.datetime(2026, 1, 2), None, None],
            "txt": ["ñandú €", None, "x" * 5000, ""],
            "code": ["abc", "z", None, "0123456789"],
            "flag": [True, False, None, True],
            "ratio": [0.1, None, -1e300, 3.5],
            "raw": [b"\x00\x01", None, b"", b"\xff"] if with_binary else [None] * 4,
        }
    )


def _rows(engine: Engine, table: Table) -> list[tuple[Any, ...]]:
    with engine.connect() as conn:
        return [tuple(row) for row in conn.execute(select(table).order_by(table.c.id))]


def _same_except_datetime2(openjson: list[tuple[Any, ...]], legacy: list[tuple[Any, ...]], df: pd.DataFrame) -> None:
    """Filas iguales salvo ``at2`` (índice 2), que con OPENJSON es exactamente el valor del origen."""
    assert [row[:2] + row[3:] for row in openjson] == [row[:2] + row[3:] for row in legacy]
    expected = {int(i): (None if pd.isna(v) else v.to_pydatetime()) for i, v in zip(df["id"], df["at2"], strict=True)}
    assert {row[0]: row[2] for row in openjson} == expected
    # executemany de pymssql: milisegundos
    assert legacy[0][2] == datetime.datetime(2026, 1, 2, 3, 4, 5, 123000)


def _insert_both(engine: Engine, pair: tuple[Table, Table], df: pd.DataFrame) -> list[str]:
    """Inserta en la primera tabla por defecto (OPENJSON) y en la segunda con executemany; devuelve el SQL de la primera."""
    seen: list[str] = []

    def capture(*args: Any) -> None:
        seen.append(str(args[2]))

    event.listen(engine, "before_cursor_execute", capture)
    try:
        BulkCrud(engine).bulk_insert_from_df(df, pair[0].name, generar_sql=False)
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    legacy = BulkCrud(engine, execution=ExecutionOptions(insert_via_openjson=False))
    legacy.bulk_insert_from_df(df, pair[1].name, generar_sql=False)
    return seen


def test_same_rows_as_executemany(engine: Engine, pair: tuple[Table, Table]) -> None:
    seen = _insert_both(engine, pair, _frame())

    assert any("OPENJSON" in sql for sql in seen)
    _same_except_datetime2(_rows(engine, pair[0]), _rows(engine, pair[1]), _frame())


def test_binary_batches_keep_the_current_path(engine: Engine, pair: tuple[Table, Table]) -> None:
    seen = _insert_both(engine, pair, _frame(with_binary=True))

    assert not any("OPENJSON" in sql for sql in seen)
    assert _rows(engine, pair[0]) == _rows(engine, pair[1])


def test_large_binary_batches_are_sent_in_byte_bounded_slices(
    engine: Engine, pair: tuple[Table, Table], monkeypatch: pytest.MonkeyPatch
) -> None:
    """H-1: con binarios, el ``executemany`` va en trozos acotados por bytes y la tabla queda igual."""
    from util_bbdd.bulk._execution.mssql_insert import MSSQLOpenJsonInsertStrategy

    monkeypatch.setattr(MSSQLOpenJsonInsertStrategy, "max_executemany_bytes", 3000)
    df = _frame(with_binary=True)
    df["raw"] = [bytes([i]) * 2000 for i in range(4)]
    seen = _insert_both(engine, pair, df)

    assert sum(sql.lstrip().upper().startswith("INSERT") for sql in seen) == 4  # una fila por trozo
    assert _rows(engine, pair[0]) == _rows(engine, pair[1])


@pytest.mark.parametrize("pair", [True], indirect=True)
def test_identity_values_are_kept_and_identity_insert_is_turned_off(engine: Engine, pair: tuple[Table, Table]) -> None:
    seen = _insert_both(engine, pair, _frame())

    assert any("SET IDENTITY_INSERT" in sql and "OPENJSON" in sql for sql in seen)
    _same_except_datetime2(_rows(engine, pair[0]), _rows(engine, pair[1]), _frame())
    # Con IDENTITY_INSERT activo en otra tabla, este INSERT fallaría.
    BulkCrud(engine).bulk_insert_from_df(_frame().assign(id=[11, 12, 13, 14]), pair[1].name, generar_sql=False)


@pytest.mark.parametrize("pair", [True], indirect=True)
def test_failed_insert_does_not_leave_identity_insert_on(engine: Engine, pair: tuple[Table, Table]) -> None:
    from sqlalchemy.exc import DBAPIError

    bad = _frame().assign(amount=[decimal.Decimal("-1")] * 4)  # viola el CHECK
    with engine.connect() as conn:
        crud = BulkCrud(conn.engine)
        with pytest.raises(DBAPIError):
            crud.bulk_insert_from_df(bad, pair[0].name, generar_sql=False)
    BulkCrud(engine).bulk_insert_from_df(_frame(), pair[1].name, generar_sql=False)
    assert len(_rows(engine, pair[1])) == 4


def test_isolate_sets_aside_the_row_that_violates_a_check(
    engine: Engine, pair: tuple[Table, Table], tmp_path: Path
) -> None:
    df = _frame()
    df.loc[1, "amount"] = decimal.Decimal("-5")
    rejects = tmp_path / "rechazos.csv"
    crud = BulkCrud(engine, rejects=RejectOptions(on_error="isolate", csv_path=rejects))

    crud.bulk_insert_from_df(df, pair[0].name, generar_sql=False)

    assert [row[0] for row in _rows(engine, pair[0])] == [1, 3, 4]
    assert rejects.exists()
