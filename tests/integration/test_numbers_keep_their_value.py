"""Números que se guardaban con otro valor, sin error, según el driver del destino (11.2.5).

* Conector ``mariadb``: un entero que no cabe en 64 bits se guardaba como otro y, como clave, borraba otra fila.
* ``pymssql`` y ``mssql-python``: un ``float`` hacia una columna de texto se quedaba en seis cifras.
* SQLite: ``dump`` no cargaba un ``Decimal`` en una columna de texto (este, con error).
* SQLite: tampoco en una entera, ``JSON``, ``BLOB`` o sin tipo (11.2.6; también con error).
* Modo seco: el script quitaba los decimales de los números hacia una columna entera (11.2.6).
* ``psycopg``: COPY rechazaba ``1.0`` en una columna entera (11.2.6; con error).
* ``pyodbc``: varios ``Decimal`` hacia una columna entera, ``FLOAT``, ``DECIMAL`` o ``MONEY`` (11.2.6; con error).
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
from util_bbdd.bulk.options import ExecutionOptions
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


@pytest.mark.parametrize("operation", ["insert", "update"])
@pytest.mark.parametrize("kind", [float, Decimal])
@pytest.mark.parametrize(
    ("variable", "driver"),
    [
        ("POSTGRESQL", "postgresql+psycopg2"),
        ("MYSQL", "mysql+pymysql"),
        ("MARIADB", "mariadb+pymysql"),
        ("MSSQL", "mssql+pymssql"),
        ("ORACLE", "oracle+oracledb"),
    ],
)
def test_the_dry_run_script_rounds_like_the_load(
    variable: str, driver: str, kind: Any, operation: str, tmp_path: Path
) -> None:
    pytest.importorskip(driver.partition("+")[2])
    # Las opciones de la URL de SQL Server son de su driver; la de Oracle lleva el servicio.
    other_driver: dict[str, Any] = {"query": {}} if variable == "MSSQL" else {}
    engine = _engine(f"UTIL_BBDD_TEST_{variable}_URL", drivername=driver, **other_driver)
    columns = "id INT PRIMARY KEY, v INTEGER"
    df = pd.DataFrame({"id": range(5), "v": pd.Series([kind(v) for v in ("0.5", "2.5", "-1.5", "1.49", "3")])})
    with _table((engine, columns)) as loaded:
        script = f"{loaded}_s"
        with engine.begin() as conn:
            conn.exec_driver_sql(f"CREATE TABLE {script} ({columns})")
        try:
            for name, dry_run in ((loaded, False), (script, True)):
                if operation == "update":
                    _fill(engine, name, ["9"] * 5)
                getattr(BulkCrud(engine), f"bulk_{operation}_from_df")(df, name, dry_run=dry_run, path_sql=tmp_path)
            lines = [
                line.rstrip(";")
                for file in tmp_path.rglob(f"*{script}*.sql")
                for line in file.read_text(encoding="utf-8").splitlines()
                if line.startswith(("INSERT", "UPDATE"))
            ]
            with engine.begin() as conn:
                for line in lines:
                    conn.exec_driver_sql(line)

            assert len(lines) == 5
            assert _rows(engine, script) == _rows(engine, loaded)
        finally:
            with engine.begin() as conn:
                conn.exec_driver_sql(f"DROP TABLE {script}")


@pytest.mark.parametrize("copy_format", ["auto", "text"])
@pytest.mark.parametrize("operation", ["insert", "update", "dump"])
@pytest.mark.parametrize("target_type", ["SMALLINT", "INTEGER", "BIGINT"])
def test_whole_floats_to_a_postgresql_integer(
    target_type: str, operation: str, copy_format: Any, tmp_path: Path
) -> None:
    pytest.importorskip("psycopg")
    target = _engine("UTIL_BBDD_TEST_POSTGRESQL_URL", drivername="postgresql+psycopg")
    df = pd.DataFrame({"id": [0, 1, 2], "v": [1, None, -3]})
    assert df["v"].dtype == float
    with _table((target, f"id INT PRIMARY KEY, v {target_type}")) as name:
        if operation == "dump":
            sqlite = create_engine(f"sqlite:///{tmp_path / 's.db'}")
            with sqlite.begin() as conn:
                conn.exec_driver_sql(f"CREATE TABLE {name} (id INTEGER PRIMARY KEY, v REAL)")
            _fill(sqlite, name, ["1", "NULL", "-3"])
            _dump(sqlite, target, name, tmp_path)
            sqlite.dispose()
        else:
            crud = BulkCrud(target, execution=ExecutionOptions(pg_copy_format=copy_format))
            if operation == "update":
                _fill(target, name, ["9"] * 3)
                crud.bulk_update_from_df(df, name)
            else:
                crud.bulk_insert_from_df(df, name)

        assert _rows(target, name) == [1, None, -3]


def test_a_fraction_to_a_postgresql_integer_is_still_rejected() -> None:
    pytest.importorskip("psycopg")
    engine = _engine("UTIL_BBDD_TEST_POSTGRESQL_URL", drivername="postgresql+psycopg")
    with _table((engine, "id INT PRIMARY KEY, v INTEGER")) as name:
        with pytest.raises(Exception, match="invalid input syntax"):
            BulkCrud(engine).bulk_insert_from_df(pd.DataFrame({"id": [0, 1], "v": [1.0, 1.5]}), name)

        assert _rows(engine, name) == []


@pytest.mark.parametrize("driver", ["pyodbc", "pymssql", "mssqlpython"])
@pytest.mark.parametrize("operation", ["insert", "update", "dump"])
@pytest.mark.parametrize(
    ("target_type", "expected"),
    [
        ("INT", ["1", "-2", None, "3", "0"]),
        ("BIGINT", ["1", "-2", None, "3", "0"]),
        ("DECIMAL(10,2)", ["1.56", "-2.50", None, "3.00", "0.00"]),
        ("DECIMAL(5,0)", ["2", "-3", None, "3", "0"]),
        ("MONEY", ["1.5550", "-2.5000", None, "3.0000", "0.0050"]),
        ("FLOAT", ["1.555", "-2.5", None, "3.0", "0.00499999"]),
    ],
)
def test_decimals_to_a_sql_server_number(
    target_type: str, expected: list[Any], operation: str, driver: str, tmp_path: Path
) -> None:
    pytest.importorskip("mssql_python" if driver == "mssqlpython" else driver)
    query = {
        "pyodbc": {"driver": "ODBC Driver 18 for SQL Server", "TrustServerCertificate": "yes"},
        "mssqlpython": {"TrustServerCertificate": "yes"},
    }.get(driver, {})
    target = _engine("UTIL_BBDD_TEST_MSSQL_URL", drivername=f"mssql+{driver}", query=query)
    values = ["1.555", "-2.50", "NULL", "3.00", "0.00499999"]
    with _table((target, f"id INT PRIMARY KEY, v {target_type}")) as name:
        if operation == "dump":
            source = _engine("UTIL_BBDD_TEST_POSTGRESQL_URL")
            with source.begin() as conn:
                conn.exec_driver_sql(f"CREATE TABLE {name} (id INT PRIMARY KEY, v NUMERIC)")
            try:
                _fill(source, name, values)
                _dump(source, target, name, tmp_path)
            finally:
                with source.begin() as conn:
                    conn.exec_driver_sql(f"DROP TABLE {name}")
                source.dispose()
        else:
            cells = [None if value == "NULL" else Decimal(value) for value in values]
            df = pd.DataFrame({"id": range(5), "v": pd.Series(cells, dtype=object)})
            if operation == "update":
                _fill(target, name, ["9"] * 5)
                BulkCrud(target).bulk_update_from_df(df, name)
            else:
                BulkCrud(target).bulk_insert_from_df(df, name)

        assert [None if value is None else str(value) for value in _rows(target, name)] == expected


@pytest.mark.parametrize("operation", ["update", "delete"])
@pytest.mark.parametrize(
    ("key_type", "fraction"), [("INT", "1.5"), ("DECIMAL(10,2)", "1.001"), ("MONEY", "1.00001"), ("FLOAT", "1.001")]
)
def test_a_fractional_key_does_not_touch_another_row_with_pyodbc(key_type: str, fraction: str, operation: str) -> None:
    pytest.importorskip("pyodbc")
    query = {"driver": "ODBC Driver 18 for SQL Server", "TrustServerCertificate": "yes"}
    engine = _engine("UTIL_BBDD_TEST_MSSQL_URL", drivername="mssql+pyodbc", query=query)
    keys = pd.Series([Decimal(fraction), Decimal("2.00")], dtype=object)
    with _table((engine, f"id {key_type} PRIMARY KEY, v INT")) as name:
        _fill(engine, name, ["0", "10", "20"])
        if operation == "update":
            BulkCrud(engine).bulk_update_from_df(pd.DataFrame({"id": keys, "v": [7, 8]}), name)
        else:
            BulkCrud(engine).bulk_delete_from_df(pd.DataFrame({"id": keys}), name)

        assert _rows(engine, name) == ([0, 10, 8] if operation == "update" else [0, 10])
