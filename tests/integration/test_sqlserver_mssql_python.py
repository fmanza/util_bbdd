"""SQL Server con ``mssql-python`` contra un servidor real (B-4, 9.3.0).

Con ``UTIL_BBDD_TEST_MSSQL_URL`` y ``mssql_python`` instalado: el manager conecta con y sin pool; INSERT (OPENJSON y,
con binarios, ``executemany``), UPDATE y DELETE de ``BulkCrud`` dejan la tabla igual que con pymssql, también con un
``DATETIME`` de microsegundos (``.998999`` → ``.997`` en los dos, D-3), salvo que en ``executemany`` mssql-python
conserva los microsegundos de ``DATETIME2`` y pymssql, según su versión, los corta a milisegundos (2.4.7 ya no); una PK duplicada se aísla con
``on_error="isolate"``.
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

from sqlalchemy import URL, Column, Engine, Integer, MetaData, Table, create_engine, select
from sqlalchemy.dialects.mssql import DATETIME, DATETIME2, DECIMAL, NVARCHAR, VARBINARY
from sqlalchemy.engine import make_url

from util_bbdd import SyncDatabaseManager
from util_bbdd.bulk import BulkCrud
from util_bbdd.bulk._execution.mssql_insert import MSSQLOpenJsonInsertStrategy
from util_bbdd.bulk.options import RejectOptions

pytestmark = [pytest.mark.integration, pytest.mark.cross_db]

DRIVERS = ("pymssql", "mssql_python")
_AT = datetime.datetime(2026, 1, 2, 3, 4, 5, 998999)


def _base_url() -> URL:
    raw = os.environ.get("UTIL_BBDD_TEST_MSSQL_URL")
    if not raw:
        pytest.skip("sin UTIL_BBDD_TEST_MSSQL_URL")
    pytest.importorskip("mssql_python")
    return make_url(raw)


def _engine(driver: str) -> Engine:
    url = _base_url()
    if driver == "mssql_python":
        return create_engine(url.set(drivername="mssql+mssqlpython", query={"TrustServerCertificate": "yes"}))
    return create_engine(url.set(drivername="mssql+pymssql", query={}))


@pytest.mark.parametrize("use_pool", [True, False])
def test_manager_connects_with_and_without_pool(use_pool: bool) -> None:
    url = _base_url()
    conn_params = {
        "host": url.host,
        "port": url.port,
        "user": url.username,
        "password": url.password,
        "database": url.database,
        "driver": "mssql_python",
        "tls_mode": "require",
        "query_timeout": 30,
    }
    with SyncDatabaseManager(db_type="sqlserver", conn_params=conn_params, use_pool=use_pool) as manager:
        assert manager.ping() >= 0
        assert manager.execute_custom_many("SELECT name FROM sys.schemas WHERE name = %(s)s", {"s": "dbo"}) == [
            ("dbo",)
        ]
        assert "dbo" in manager.get_schema_names()
        assert manager.get_sqlalchemy_engine().url.drivername == "mssql+mssqlpython"


def _table(name: str, *, binary: bool = False) -> Table:
    columns = [
        Column("id", Integer, primary_key=True, autoincrement=False),
        Column("amount", DECIMAL(38, 10)),
        Column("at", DATETIME),
        Column("at2", DATETIME2),
        Column("txt", NVARCHAR(None)),
    ]
    if binary:
        columns.append(Column("blob", VARBINARY(None)))
    return Table(name, MetaData(), *columns)


def _frame(ids: list[int], *, binary: bool = False, txt: str = "ñ€") -> pd.DataFrame:
    data: dict[str, Any] = {
        "id": ids,
        "amount": [decimal.Decimal("12345678901234567890.0123456789")] * len(ids),
        "at": [_AT] * len(ids),
        "at2": [_AT] * len(ids),
        "txt": [txt] * len(ids),
    }
    if binary:
        data["blob"] = [b"\x00\xff"] * len(ids)
    return pd.DataFrame(data)


@pytest.fixture
def engines() -> Iterator[dict[str, Engine]]:
    created = {driver: _engine(driver) for driver in DRIVERS}
    yield created
    for engine in created.values():
        engine.dispose()


def _rows(engine: Engine, table: Table) -> list[tuple[Any, ...]]:
    with engine.connect() as conn:
        return [tuple(row) for row in conn.execute(select(table).order_by(table.c.id))]


@pytest.mark.parametrize("binary", [False, True], ids=["openjson", "executemany"])
def test_insert_update_delete_match_pymssql(engines: dict[str, Engine], binary: bool) -> None:
    suffix = uuid.uuid4().hex[:8]
    tables = {driver: _table(f"zz_util_bbdd_it_p04_{driver}_{suffix}", binary=binary) for driver in DRIVERS}
    seen: dict[str, list[tuple[Any, ...]]] = {}
    try:
        for driver, table in tables.items():
            engine = engines[driver]
            table.create(engine)
            crud = BulkCrud(engine)
            assert isinstance(crud._batch_statement_executor.insert_strategy, MSSQLOpenJsonInsertStrategy)
            crud.bulk_insert_from_df(_frame([1, 2, 3], binary=binary), table.name, generar_sql=False)
            crud.bulk_update_from_df(_frame([2], binary=binary, txt="cambiado"), table.name, generar_sql=False)
            crud.bulk_delete_from_df(pd.DataFrame({"id": [3]}), table.name, generar_sql=False)
            seen[driver] = _rows(engine, table)
    finally:
        for driver, table in tables.items():
            table.drop(engines[driver], checkfirst=True)

    assert [row[0] for row in seen["pymssql"]] == [1, 2]
    assert seen["pymssql"][1][4] == "cambiado"
    assert seen["mssql_python"][0][2] == _AT.replace(microsecond=997000)  # DATETIME: ms, redondeo a 1/300 s (D-3)
    assert seen["mssql_python"][0][3] == _AT  # DATETIME2 conserva los microsegundos por las dos vías
    if binary:  # executemany: mssql-python manda DATETIME2 entero; pymssql, según su versión, en milisegundos
        assert seen["pymssql"][0][3] in (_AT, _AT.replace(microsecond=998000))
        seen["pymssql"] = [(*row[:3], seen["mssql_python"][i][3], *row[4:]) for i, row in enumerate(seen["pymssql"])]
    assert seen["mssql_python"] == seen["pymssql"]


def test_isolate_rejects_a_duplicate_primary_key(engines: dict[str, Engine], tmp_path: Path) -> None:
    engine = engines["mssql_python"]
    table = _table(f"zz_util_bbdd_it_p04_iso_{uuid.uuid4().hex[:8]}")
    table.create(engine)
    try:
        BulkCrud(engine).bulk_insert_from_df(_frame([2]), table.name, generar_sql=False)
        crud = BulkCrud(engine, rejects=RejectOptions(on_error="isolate", csv_path=tmp_path / "rejects.csv"))

        crud.bulk_insert_from_df(_frame([1, 2, 3]), table.name, generar_sql=False)

        assert crud.rows_rejected == 1
        assert [row[0] for row in _rows(engine, table)] == [1, 2, 3]
    finally:
        table.drop(engine, checkfirst=True)
