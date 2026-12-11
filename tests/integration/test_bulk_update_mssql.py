"""UPDATE de SQL Server por conjuntos con OPENJSON contra un servidor real (U-13.6, util_bbdd_web G76).

Con ``UTIL_BBDD_TEST_MSSQL_URL``, con pymssql y con pyodbc (``ODBC Driver 18 for SQL Server``): el UPDATE por
OPENJSON deja la tabla igual que el de ``executemany`` (``update_via_staging=False``) con DECIMAL, DATETIME2, DATETIME,
NVARCHAR(MAX), VARCHAR, VARBINARY, BIT, FLOAT, nulos, PK repetida en el lote, PK inexistente y PK compuesta; un lote con
una fila que viola un CHECK se aísla con ``on_error="isolate"``.
"""

from __future__ import annotations

import datetime
import decimal
import importlib.util
import os
import uuid

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from sqlalchemy import (
    URL,
    CheckConstraint,
    Column,
    Engine,
    Float,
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


def _url(driver: str) -> URL:
    raw = os.environ.get("UTIL_BBDD_TEST_MSSQL_URL")
    if not raw:
        pytest.skip("sin UTIL_BBDD_TEST_MSSQL_URL")
    url = make_url(raw)
    if driver == "pyodbc":
        if importlib.util.find_spec("pyodbc") is None:
            pytest.skip("pyodbc no instalado")
        return url.set(
            drivername="mssql+pyodbc",
            query={"driver": "ODBC Driver 18 for SQL Server", "TrustServerCertificate": "yes"},
        )
    return url.set(drivername="mssql+pymssql", query={})


@pytest.fixture(params=["pymssql", "pyodbc"])
def engine(request: pytest.FixtureRequest) -> Iterator[Engine]:
    eng = create_engine(_url(request.param))
    yield eng
    eng.dispose()


def _typed_table(name: str) -> Table:
    return Table(
        name,
        MetaData(),
        Column("id", Integer, primary_key=True, autoincrement=False),
        Column("amount", DECIMAL(12, 2)),
        Column("at2", DATETIME2),
        Column("txt", NVARCHAR(None)),
        Column("code", VARCHAR(10)),
        Column("flag", BIT),
        Column("ratio", Float),
        CheckConstraint("amount IS NULL OR amount >= 0", name=f"ck_{name}"),
    )


@pytest.fixture
def tables(engine: Engine) -> Iterator[tuple[Table, Table]]:
    """Dos tablas iguales (OPENJSON y executemany), con 5 filas; se borran al terminar."""
    suffix = uuid.uuid4().hex[:8]
    pair = (_typed_table(f"zz_util_bbdd_it_oj_{suffix}"), _typed_table(f"zz_util_bbdd_it_em_{suffix}"))
    base = pd.DataFrame(
        {
            "id": [1, 2, 3, 4, 5],
            "amount": [decimal.Decimal("1.00")] * 5,
            "at2": [datetime.datetime(2026, 1, 1)] * 5,
            "txt": ["a"] * 5,
            "code": ["c"] * 5,
            "flag": [False] * 5,
            "ratio": [0.5] * 5,
        }
    )
    for table in pair:
        table.create(engine)
        BulkCrud(engine).bulk_insert_from_df(base, table.name, generar_sql=False)
    try:
        yield pair
    finally:
        for table in pair:
            table.drop(engine, checkfirst=True)


def _rows(engine: Engine, table: Table) -> list[tuple[Any, ...]]:
    with engine.connect() as conn:
        return [tuple(row) for row in conn.execute(select(table).order_by(table.c.id))]


def _statements(engine: Engine) -> tuple[list[str], Any]:
    seen: list[str] = []

    def capture(*args: Any) -> None:
        seen.append(str(args[2]))

    event.listen(engine, "before_cursor_execute", capture)
    return seen, capture


def _update_both(engine: Engine, tables: tuple[Table, Table], df: pd.DataFrame) -> list[str]:
    """Actualiza la primera tabla por defecto (OPENJSON) y la segunda con executemany; devuelve el SQL de la primera."""
    seen, capture = _statements(engine)
    try:
        BulkCrud(engine).bulk_update_from_df(df, tables[0].name, generar_sql=False)
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    legacy = BulkCrud(engine, execution=ExecutionOptions(update_via_staging=False))
    legacy.bulk_update_from_df(df, tables[1].name, generar_sql=False)
    return seen


def test_same_result_as_executemany(engine: Engine, tables: tuple[Table, Table]) -> None:
    df = pd.DataFrame(
        {
            "id": [1, 2, 2, 3, 99],  # 2 repetida (gana la última), 99 no existe
            "amount": [decimal.Decimal("10.25"), None, decimal.Decimal("7.50"), decimal.Decimal("0.01"), None],
            "at2": [
                datetime.datetime(2026, 5, 6, 7, 8, 9, 123000),  # milisegundos: ver test_datetime2_keeps_microseconds
                None,
                datetime.datetime(2026, 2, 3),
                datetime.datetime(1900, 1, 1),
                None,
            ],
            "txt": ["ñandú 🚀" * 500, None, "dos", "", "x"],
            "code": ["ABC", None, "x", "0123456789", "y"],
            "flag": [True, None, False, True, None],
            "ratio": [1.25, None, -3.5e-10, 1e300, 0.0],
        }
    )

    seen = _update_both(engine, tables, df)

    assert any("OPENJSON" in sql for sql in seen)
    assert _rows(engine, tables[0]) == _rows(engine, tables[1])


def test_datetime2_keeps_microseconds(engine: Engine, tables: tuple[Table, Table]) -> None:
    """OPENJSON guarda los microsegundos de DATETIME2 también con pymssql, cuyo executemany los trunca a milisegundos."""
    at = datetime.datetime(2026, 5, 6, 7, 8, 9, 123456)
    df = pd.DataFrame(
        {
            "id": [1],
            "amount": [decimal.Decimal("1.00")],
            "at2": [at],
            "txt": ["a"],
            "code": ["c"],
            "flag": [False],
            "ratio": [0.5],
        }
    )

    _update_both(engine, tables, df)

    assert _rows(engine, tables[0])[0][2] == at
    expected_legacy = at.replace(microsecond=123000) if engine.dialect.driver == "pymssql" else at
    assert _rows(engine, tables[1])[0][2] == expected_legacy


def test_columns_without_exact_json_go_by_executemany(engine: Engine) -> None:
    """VARBINARY: el lote entero va por executemany, con el mismo resultado."""
    suffix = uuid.uuid4().hex[:8]
    pair = tuple(
        Table(
            f"zz_util_bbdd_it_{kind}_{suffix}",
            MetaData(),
            Column("id", Integer, primary_key=True, autoincrement=False),
            Column("bin", VARBINARY(50)),
            Column("old", DATETIME),
        )
        for kind in ("oj", "em")
    )
    try:
        for table in pair:
            table.create(engine)
            BulkCrud(engine).bulk_insert_from_df(
                pd.DataFrame({"id": [1, 2], "bin": [b"a", b"b"], "old": [datetime.datetime(2026, 1, 1)] * 2}),
                table.name,
                generar_sql=False,
            )
        df = pd.DataFrame(
            {"id": [1, 2], "bin": [b"\x00\xff", None], "old": [datetime.datetime(2026, 3, 4, 5, 6, 7, 3000), None]}
        )
        seen = _update_both(engine, pair, df)  # type: ignore[arg-type]
        assert not any("OPENJSON" in sql for sql in seen)
        assert _rows(engine, pair[0]) == _rows(engine, pair[1])
    finally:
        for table in pair:
            table.drop(engine, checkfirst=True)


def test_legacy_datetime(engine: Engine) -> None:
    """DATETIME heredado por OPENJSON (como DATETIME2(7), truncado a milisegundos como lo envían pymssql y pyodbc):
    mismo valor que executemany tras el redondeo de SQL Server a 1/300 s, con 500 microsegundos distintos."""
    suffix = uuid.uuid4().hex[:8]
    pair = tuple(
        Table(
            f"zz_util_bbdd_it_{kind}_{suffix}",
            MetaData(),
            Column("id", Integer, primary_key=True, autoincrement=False),
            Column("old", DATETIME),
        )
        for kind in ("oj", "em")
    )
    ids = list(range(1, 501))
    start = datetime.datetime(2026, 3, 4, 5, 6, 7)
    stamps = [start + datetime.timedelta(microseconds=(i * 7919) % 1_000_000) for i in ids]
    try:
        for table in pair:
            table.create(engine)
            BulkCrud(engine).bulk_insert_from_df(
                pd.DataFrame({"id": ids, "old": [start] * len(ids)}), table.name, generar_sql=False
            )
        seen = _update_both(engine, pair, pd.DataFrame({"id": ids, "old": stamps}))  # type: ignore[arg-type]
        assert any("OPENJSON" in sql for sql in seen)
        new, legacy = _rows(engine, pair[0]), _rows(engine, pair[1])
        assert new == legacy
    finally:
        for table in pair:
            table.drop(engine, checkfirst=True)


def test_composite_pk(engine: Engine) -> None:
    suffix = uuid.uuid4().hex[:8]
    pair = tuple(
        Table(
            f"zz_util_bbdd_it_{kind}_{suffix}",
            MetaData(),
            Column("a", Integer, primary_key=True, autoincrement=False),
            Column("b", NVARCHAR(10), primary_key=True),
            Column("v", Integer),
        )
        for kind in ("oj", "em")
    )
    try:
        for table in pair:
            table.create(engine)
            BulkCrud(engine).bulk_insert_from_df(
                pd.DataFrame({"a": [1, 1, 2], "b": ["x", "y", "x"], "v": [0, 0, 0]}), table.name, generar_sql=False
            )
        df = pd.DataFrame({"a": [1, 2, 1, 3], "b": ["y", "x", "y", "z"], "v": [5, 6, 7, 8]})
        seen = _update_both(engine, pair, df)  # type: ignore[arg-type]
        assert any("OPENJSON" in sql for sql in seen)
        with engine.connect() as conn:
            rows = [tuple(r) for r in conn.execute(select(pair[0]).order_by(pair[0].c.a, pair[0].c.b))]
        assert rows == [(1, "x", 0), (1, "y", 7), (2, "x", 6)]
        assert _rows_by(engine, pair[0]) == _rows_by(engine, pair[1])
    finally:
        for table in pair:
            table.drop(engine, checkfirst=True)


def _rows_by(engine: Engine, table: Table) -> list[tuple[Any, ...]]:
    with engine.connect() as conn:
        return [tuple(r) for r in conn.execute(select(table).order_by(*table.primary_key.columns))]


def test_isolate_rejects_the_bad_row(engine: Engine, tables: tuple[Table, Table], tmp_path: Path) -> None:
    df = pd.DataFrame(
        {
            "id": [1, 2, 3],
            "amount": [decimal.Decimal("2.00"), decimal.Decimal("-1.00"), decimal.Decimal("3.00")],  # 2 viola el CHECK
            "at2": [datetime.datetime(2026, 1, 1)] * 3,
            "txt": ["a", "b", "c"],
            "code": ["c"] * 3,
            "flag": [True] * 3,
            "ratio": [1.0] * 3,
        }
    )
    crud = BulkCrud(engine, rejects=RejectOptions(on_error="isolate", csv_path=tmp_path / "rejects.csv"))

    crud.bulk_update_from_df(df, tables[0].name, generar_sql=False)

    assert crud.rows_rejected == 1
    amounts = {row[0]: row[1] for row in _rows(engine, tables[0])}
    assert amounts[1] == decimal.Decimal("2.00")
    assert amounts[2] == decimal.Decimal("1.00")
    assert amounts[3] == decimal.Decimal("3.00")
