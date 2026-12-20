"""UPDATE y DELETE de SQL Server por PK de fecha contra un servidor real (9.3.0, ``2026-12-20-fix-mssql-pk-datetime``).

Con ``UTIL_BBDD_TEST_MSSQL_URL``: con pymssql, pyodbc (``ODBC Driver 18 for SQL Server``) y mssql-python, por OPENJSON y
por la vía de respaldo (como con nivel de compatibilidad < 130), ``BulkCrud`` actualiza y borra todas las filas cuya PK
es ``DATETIME``, ``SMALLDATETIME``, ``DATETIME2`` o compuesta con ``DATETIME``, con milisegundos que no acaban en 0 y
con microsegundos. Antes, con pyodbc y mssql-python, solo coincidían los milisegundos que acaban en 0.
"""

from __future__ import annotations

import datetime
import importlib.util
import os
import uuid

from collections.abc import Iterator

import pandas as pd
import pytest

from sqlalchemy import URL, Column, Engine, Integer, MetaData, Table, create_engine, func, select
from sqlalchemy.dialects.mssql import DATETIME, DATETIME2, SMALLDATETIME
from sqlalchemy.engine import make_url

from util_bbdd.bulk import BulkCrud
from util_bbdd.bulk._execution.delete_strategies import MSSQLOpenJsonDeleteStrategy

pytestmark = [pytest.mark.integration, pytest.mark.cross_db]

_BASE = datetime.datetime(2026, 1, 2, 3, 0, 0)
_MICROS = (0, 990000, 997000, 998999, 123456, 999999, 2500)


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
    if driver == "mssql_python":
        pytest.importorskip("mssql_python")
        return url.set(drivername="mssql+mssqlpython", query={"TrustServerCertificate": "yes"})
    return url.set(drivername="mssql+pymssql", query={})


@pytest.fixture(params=["pymssql", "pyodbc", "mssql_python"])
def engine(request: pytest.FixtureRequest) -> Iterator[Engine]:
    eng = create_engine(_url(request.param))
    yield eng
    eng.dispose()


@pytest.fixture(params=["openjson", "respaldo"])
def via(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    if request.param == "respaldo":  # como una base con nivel de compatibilidad < 130: sin OPENJSON
        monkeypatch.setattr(MSSQLOpenJsonDeleteStrategy, "_openjson_available", classmethod(lambda cls, conn: False))
    return str(request.param)


_SHAPES = {
    "datetime": (DATETIME, False),
    "smalldatetime": (SMALLDATETIME, False),
    "datetime2": (DATETIME2, False),
    "datetime-compuesta": (DATETIME, True),
}


@pytest.mark.parametrize("shape", list(_SHAPES))
def test_update_and_delete_find_every_row(engine: Engine, via: str, shape: str) -> None:
    column_type, composite = _SHAPES[shape]
    name = f"zz_util_bbdd_it_pkdt_{uuid.uuid4().hex[:8]}"
    columns = [Column("at", column_type, primary_key=True), Column("v", Integer)]
    if composite:
        columns.insert(0, Column("id", Integer, primary_key=True, autoincrement=False))
    table = Table(name, MetaData(), *columns)
    # Una hora por valor: ni DATETIME (1/300 s) ni SMALLDATETIME (minuto) los juntan.
    values = [_BASE.replace(hour=i, minute=i, second=29 if i % 2 else 5, microsecond=m) for i, m in enumerate(_MICROS)]
    keys = pd.DataFrame({"at": values} | ({"id": list(range(len(values)))} if composite else {}))
    table.create(engine)
    try:
        crud = BulkCrud(engine)
        crud.bulk_insert_from_df(keys.assign(v=0), name, generar_sql=False)

        crud.bulk_update_from_df(keys.assign(v=1), name, generar_sql=False)
        with engine.connect() as conn:
            updated = conn.execute(select(func.sum(table.c.v))).scalar()
        crud.bulk_delete_from_df(keys, name, generar_sql=False)
        with engine.connect() as conn:
            left = conn.execute(select(func.count()).select_from(table)).scalar()
    finally:
        table.drop(engine, checkfirst=True)

    assert (updated, left) == (len(values), 0), f"{engine.dialect.driver} {via} {shape}"
