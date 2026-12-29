"""Números que se guardaban con otro valor, sin error, según el driver del destino (11.2.5).

* Conector ``mariadb``: un entero que no cabe en 64 bits se guardaba como otro y, como clave, borraba otra fila.
* ``pymssql`` y ``mssql-python``: un ``float`` hacia una columna de texto se quedaba en seis cifras.
* SQLite: ``dump`` no cargaba un ``Decimal`` en una columna de texto (este, con error).
* SQLite: tampoco en una entera, ``JSON``, ``BLOB`` o sin tipo (11.2.6; también con error).
"""

from __future__ import annotations

import os
import uuid

from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine, make_url

from util_bbdd.bulk import BulkCrud
from util_bbdd.dump import DumpConfig, DumpOrchestrator

pytestmark = [pytest.mark.integration, pytest.mark.cross_db]

WIDE = 10**20


def _engine(variable: str, **changes: Any) -> Engine:
    url = os.environ.get(variable)
    if not url:
        pytest.skip(f"{variable} no definida")
    return create_engine(make_url(url).set(**changes))


@contextmanager
def _table(*engines: tuple[Engine, str]) -> Iterator[str]:
    """La misma tabla en cada motor, con sus columnas; al salir la borra y cierra los motores."""
    name = f"zznum_{uuid.uuid4().hex[:8]}"
    try:
        for engine, columns in engines:
            with engine.begin() as conn:
                conn.exec_driver_sql(f"CREATE TABLE {name} ({columns})")
        yield name
    finally:
        for engine, _columns in engines:
            with engine.begin() as conn:
                conn.exec_driver_sql(f"DROP TABLE IF EXISTS {name}")
            engine.dispose()


def _fill(engine: Engine, name: str, values: list[str]) -> None:
    with engine.begin() as conn:
        for i, value in enumerate(values):
            conn.exec_driver_sql(f"INSERT INTO {name} VALUES ({i}, {value})")


def _rows(engine: Engine, name: str, column: str = "v") -> list[Any]:
    with engine.connect() as conn:
        return [row[0] for row in conn.exec_driver_sql(f"SELECT {column} FROM {name} ORDER BY id")]


def _dump(source: Engine, target: Engine, name: str, path: Path) -> None:
    result = DumpOrchestrator(
        DumpConfig(source_engine=source, target_engine=target, tables=[name], output_dir=path)
    ).run()
    assert [(r.status, r.error_msg) for r in result.table_results] == [("success", "")]


def _mariadb() -> Engine:
    pytest.importorskip("mariadb")
    return _engine("UTIL_BBDD_TEST_MARIADB_URL", drivername="mariadb+mariadbconnector", query={})


@pytest.mark.parametrize("target_type", ["VARCHAR(60)", "DECIMAL(40,2)"])
@pytest.mark.parametrize("values", [[str(WIDE), "5"], ["1.5", str(WIDE)], [str(-WIDE), "0.5"], [str(WIDE)]])
def test_dump_of_wide_integers_to_mariadb(target_type: str, values: list[str], tmp_path: Path) -> None:
    source, target = _engine("UTIL_BBDD_TEST_ORACLE_URL"), _mariadb()
    with _table(
        (source, "id NUMBER(10) PRIMARY KEY, v NUMBER"), (target, f"id INT PRIMARY KEY, v {target_type}")
    ) as name:
        _fill(source, name, values)

        _dump(source, target, name, tmp_path)

        assert [Decimal(value) for value in _rows(target, name)] == [Decimal(value) for value in values]


def test_a_wide_key_only_touches_its_row_in_mariadb() -> None:
    engine = _mariadb()
    with _table((engine, "id DECIMAL(38,0) PRIMARY KEY, v INT")) as name:
        with engine.begin() as conn:
            conn.exec_driver_sql(
                f"INSERT INTO {name} VALUES (-1, 0), (5, 0), ({2**64 - 1}, 0), ({WIDE}, 0), ({WIDE + 1}, 0)"
            )
        crud = BulkCrud(engine)

        crud.bulk_update_from_df(pd.DataFrame({"id": pd.Series([WIDE, -1], dtype=object), "v": [7, 8]}), name)
        crud.bulk_delete_from_df(pd.DataFrame({"id": pd.Series([WIDE + 1, 5], dtype=object)}), name)

        assert list(zip(_rows(engine, name, "id"), _rows(engine, name), strict=True)) == [
            (-1, 8),
            (2**64 - 1, 0),
            (WIDE, 7),
        ]


@pytest.mark.parametrize("driver", ["pymssql", "mssqlpython"])
@pytest.mark.parametrize("operation", ["dump", "insert", "update"])
def test_floats_keep_their_digits_in_a_sql_server_text(driver: str, operation: str, tmp_path: Path) -> None:
    pytest.importorskip("mssql_python" if driver == "mssqlpython" else driver)
    values = [1234567.891, 1e-10, 1.2345678e-12, 3.0, 1.2345678901234568e16]
    query = {"TrustServerCertificate": "yes"} if driver == "mssqlpython" else {}
    source = _engine("UTIL_BBDD_TEST_POSTGRESQL_URL")
    target = _engine("UTIL_BBDD_TEST_MSSQL_URL", drivername=f"mssql+{driver}", query=query)
    with _table((source, "id INT PRIMARY KEY, v FLOAT8"), (target, "id INT PRIMARY KEY, v NVARCHAR(60)")) as name:
        if operation == "dump":
            _fill(source, name, [repr(value) for value in values])
            _dump(source, target, name, tmp_path)
        else:
            df = pd.DataFrame({"id": range(len(values)), "v": values})
            if operation == "update":
                _fill(target, name, ["'x'"] * len(values))
                BulkCrud(target).bulk_update_from_df(df, name)
            else:
                BulkCrud(target).bulk_insert_from_df(df, name)

        assert [float(text) for text in _rows(target, name)] == values


@pytest.mark.parametrize("target_type", ["VARCHAR(60)", "TEXT"])
def test_dump_of_decimals_to_a_sqlite_text(target_type: str, tmp_path: Path) -> None:
    source, target = _engine("UTIL_BBDD_TEST_POSTGRESQL_URL"), create_engine(f"sqlite:///{tmp_path / 'd.db'}")
    values = ["1.5", "3", "12345678901234567.123456789012345678"]
    with _table((source, "id INT PRIMARY KEY, v NUMERIC"), (target, f"id INT PRIMARY KEY, v {target_type}")) as name:
        _fill(source, name, values)

        _dump(source, target, name, tmp_path)

        assert _rows(target, name) == values


@pytest.mark.parametrize(
    ("target_type", "expected"),
    [
        ("INTEGER", [1.5, 3, None, 1e20]),
        ("BIGINT", [1.5, 3, None, 1e20]),
        ("JSON", [1.5, 3, None, 1e20]),
        ("", [1.5, 3, None, 1e20]),
        ("BLOB", [b"1.50", b"3.00", None, b"100000000000000000000.00"]),
    ],
)
def test_dump_of_decimals_to_other_sqlite_columns(target_type: str, expected: list[Any], tmp_path: Path) -> None:
    source, target = _engine("UTIL_BBDD_TEST_POSTGRESQL_URL"), create_engine(f"sqlite:///{tmp_path / 'target.db'}")
    with _table(
        (source, "id INT PRIMARY KEY, v NUMERIC(30,2)"), (target, f"id INT PRIMARY KEY, v {target_type}")
    ) as name:
        _fill(source, name, ["1.5", "3", "NULL", str(WIDE)])

        _dump(source, target, name, tmp_path)

        assert _rows(target, name) == expected
