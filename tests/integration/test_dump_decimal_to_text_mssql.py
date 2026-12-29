"""Volcado de decimales hacia una columna de texto de SQL Server: mismo texto que en el origen, con cada driver (11.2.3).

``pyodbc`` rechazaba el lote (``Converting decimal loses precision``) y ``pymssql`` guardaba otro texto sin error: hace falta
más de una fila, y por eso no lo veía ``test_dump_type_fidelity.py``. Oracle entrega un ``NUMBER`` como enteros y ``Decimal``
mezclados: con ``pymssql``, la 11.2.3 rechazaba el lote (11.2.4).
"""

from __future__ import annotations

import os
import uuid

from collections.abc import Iterator
from pathlib import Path

import pytest

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine, make_url

from util_bbdd.dump import DumpConfig, DumpOrchestrator

pytestmark = [pytest.mark.integration, pytest.mark.cross_db]

#: Origen → (variable con su URL, tipo sin escala fija, tipo de la clave).
SOURCES = {
    "postgresql": ("UTIL_BBDD_TEST_POSTGRESQL_URL", "NUMERIC", "INT"),
    "oracle": ("UTIL_BBDD_TEST_ORACLE_URL", "NUMBER", "NUMBER(10)"),
}
TARGET_URL = os.environ.get("UTIL_BBDD_TEST_MSSQL_URL")
if not TARGET_URL:
    pytest.skip("UTIL_BBDD_TEST_MSSQL_URL no definida", allow_module_level=True)


@pytest.fixture(params=["pyodbc", "pymssql"])
def target(request: pytest.FixtureRequest) -> Iterator[Engine]:
    pytest.importorskip(request.param)
    assert TARGET_URL is not None
    url = make_url(TARGET_URL).set(drivername=f"mssql+{request.param}", query={})
    if request.param == "pyodbc":
        import pyodbc

        drivers = [name for name in pyodbc.drivers() if name.startswith("ODBC Driver")]
        if not drivers:
            pytest.skip("sin ODBC Driver para SQL Server")
        url = url.set(query={"driver": drivers[-1], "TrustServerCertificate": "yes"})
    engine = create_engine(url)
    yield engine
    engine.dispose()


@pytest.mark.parametrize("source_key", list(SOURCES))
@pytest.mark.parametrize("target_type", ["NVARCHAR(100)", "VARCHAR(100)", "NVARCHAR(MAX)"])
@pytest.mark.parametrize(
    "values",
    [
        ["1.5", "12345.25", "-3.75"],
        ["1.5", "2.25", "3"],
        [None, "1.5"],
        ["3", "4", "0.5"],
        ["1.5", "0.123456789012345678901234567891", "3"],
        ["12345678901234567890.5", "0.12345678901234567891"],
    ],
)
def test_the_target_stores_the_text_of_the_source(
    target: Engine, source_key: str, target_type: str, values: list[str | None], tmp_path: Path
) -> None:
    variable, number, key = SOURCES[source_key]
    if not os.environ.get(variable):
        pytest.skip(f"{variable} no definida")
    source, name = create_engine(os.environ[variable]), f"zzdectxt_{uuid.uuid4().hex[:8]}"
    try:
        with source.begin() as conn:
            conn.exec_driver_sql(f"CREATE TABLE {name} (id {key} PRIMARY KEY, v {number})")
            for i, value in enumerate(values):
                conn.exec_driver_sql(f"INSERT INTO {name} VALUES ({i}, {value or 'NULL'})")
        with target.begin() as conn:
            conn.exec_driver_sql(f"CREATE TABLE {name} (id INT PRIMARY KEY, v {target_type})")

        result = DumpOrchestrator(
            DumpConfig(source_engine=source, target_engine=target, tables=[name], output_dir=tmp_path)
        ).run()

        assert [(r.status, r.error_msg) for r in result.table_results] == [("success", "")]
        with target.connect() as conn:
            assert [row[0] for row in conn.exec_driver_sql(f"SELECT v FROM {name} ORDER BY id")] == values
    finally:
        for engine in (source, target):
            with engine.begin() as conn:
                conn.exec_driver_sql(f"DROP TABLE IF EXISTS {name}")
        source.dispose()
