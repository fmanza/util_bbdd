"""Oracle: columnas que solo difieren en mayúsculas en ``bulk`` y ``dump`` (10.7.0).

    UTIL_BBDD_TEST_ORACLE_URL="oracle+oracledb://usuario:clave@servidor:1521/?service_name=FREEPDB1" \\
        pytest tests/integration/test_oracle_exact_column_names.py -m integration

Antes, el UPDATE (y el INSERT en tablas con LOB) escribía en una columna el valor de la otra, y ``dump`` vaciaba el destino
antes de fallar. El usuario debe poder crear usuarios (el destino del ``dump`` es uno temporal).
"""

from __future__ import annotations

import os
import uuid

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url

from util_bbdd.bulk import BulkCrud
from util_bbdd.bulk.options import ExecutionOptions, ParallelOptions, RejectOptions
from util_bbdd.dump import DumpConfig, DumpOrchestrator
from util_bbdd.exceptions import DumpError

pytestmark = [pytest.mark.integration, pytest.mark.cross_db]

URL_ENV = "UTIL_BBDD_TEST_ORACLE_URL"


@pytest.fixture
def engine() -> Iterator[Engine]:
    if not os.environ.get(URL_ENV):
        pytest.skip(f"sin {URL_ENV}")
    eng = create_engine(make_url(os.environ[URL_ENV]).set(drivername="oracle+oracledb"))
    yield eng
    eng.dispose()


@pytest.fixture
def create(engine: Engine) -> Iterator[Callable[[str], str]]:
    """Crea una tabla con esas columnas y devuelve su nombre; las borra al final."""
    names: list[str] = []

    def _create(columns: str) -> str:
        name = f"zz_case_{uuid.uuid4().hex[:8]}"
        with engine.begin() as conn:
            conn.exec_driver_sql(f"CREATE TABLE {name} ({columns})")
        names.append(name)
        return name

    yield _create
    with engine.begin() as conn:
        for name in names:
            conn.exec_driver_sql(f"DROP TABLE {name} PURGE")


def _rows(engine: Engine, sql: str) -> list[tuple[Any, ...]]:
    with engine.connect() as conn:
        return [tuple(row) for row in conn.execute(text(sql))]


@pytest.mark.parametrize("workers", [1, 2])
@pytest.mark.parametrize(("first", "second"), [('"Foo"', "FOO"), ('"Foo"', '"fOo"')])
@pytest.mark.parametrize("extra", ["", ", doc CLOB"])
def test_insert_and_update(
    engine: Engine, create: Callable[[str], str], first: str, second: str, extra: str, workers: int
) -> None:
    table = create(f"id NUMBER(9) PRIMARY KEY, {first} NUMBER(9), {second} NUMBER(9){extra}")
    crud = BulkCrud(engine, parallel=ParallelOptions(max_workers=workers))
    a, b = first.strip('"'), second.strip('"')
    doc = {"doc": ["x" * 5000, "y"]} if extra else {}

    crud.bulk_insert_from_df(pd.DataFrame({"id": [1, 2], a: [10, 11], b: [20, 21], **doc}), table, generar_sql=False)
    assert _rows(engine, f"SELECT id, {first}, {second} FROM {table} ORDER BY id") == [(1, 10, 20), (2, 11, 21)]

    crud.bulk_update_from_df(pd.DataFrame({"id": [1, 2], a: [5, 6], b: [7, 8], **doc}), table, generar_sql=False)
    assert _rows(engine, f"SELECT id, {first}, {second} FROM {table} ORDER BY id") == [(1, 5, 7), (2, 6, 8)]


@pytest.mark.parametrize("operation", ["insert", "update"])
def test_isolated_rows(engine: Engine, create: Callable[[str], str], tmp_path: Path, operation: str) -> None:
    table = create('id NUMBER(9) PRIMARY KEY, "Foo" NUMBER(3), FOO NUMBER(3)')
    rejects = RejectOptions(on_error="isolate", csv_path=tmp_path / "rejects.csv")
    crud = BulkCrud(engine, rejects=rejects, execution=ExecutionOptions(insert_via_tuples_oracle=False))
    if operation == "update":
        with engine.begin() as conn:
            conn.exec_driver_sql(f"INSERT INTO {table} SELECT level, 0, 0 FROM dual CONNECT BY level <= 3")
    frame = pd.DataFrame({"id": [1, 2, 3], "Foo": [1, 99999, 3], "FOO": [4, 5, 6]})

    getattr(crud, f"bulk_{operation}_from_df")(frame, table, generar_sql=False)

    good = [(1, 1, 4), (3, 3, 6)]
    expected = good if operation == "insert" else [good[0], (2, 0, 0), good[1]]
    assert _rows(engine, f'SELECT id, "Foo", FOO FROM {table} ORDER BY id') == expected


def test_keys_that_only_differ_in_case(engine: Engine, create: Callable[[str], str]) -> None:
    table = create('"Id" NUMBER(9), ID NUMBER(9), "Pk_Id" NUMBER(9), PRIMARY KEY ("Id", ID)')
    crud = BulkCrud(engine)
    keys = {"Id": [1, 2], "ID": [2, 1]}
    crud.bulk_insert_from_df(pd.DataFrame({**keys, "Pk_Id": [0, 0]}), table, generar_sql=False)

    crud.bulk_update_from_df(pd.DataFrame({**keys, "Pk_Id": [7, 8]}), table, generar_sql=False)
    assert _rows(engine, f'SELECT "Id", ID, "Pk_Id" FROM {table} ORDER BY "Id"') == [(1, 2, 7), (2, 1, 8)]


def test_delete_and_preview_with_keys_that_only_differ_in_case(engine: Engine, create: Callable[[str], str]) -> None:
    table = create('"Id" NUMBER(9), ID NUMBER(9), PRIMARY KEY ("Id", ID)')
    with engine.begin() as conn:
        for key in ("(1, 2)", "(2, 1)", "(2, 2)"):
            conn.exec_driver_sql(f"INSERT INTO {table} VALUES {key}")
    crud = BulkCrud(engine)
    frame = pd.DataFrame({"Id": [1, 3], "ID": [2, 2]})

    assert crud.preview(frame, table, operation="delete").matches == 1
    crud.bulk_delete_from_df(frame, table, generar_sql=False)

    assert _rows(engine, f'SELECT "Id", ID FROM {table} ORDER BY "Id", ID') == [(2, 1), (2, 2)]


@pytest.mark.parametrize("call", ["plan", "run"])
@pytest.mark.parametrize("server_side_copy", ["off", "auto"])
def test_dump_stops_before_emptying_the_target(
    engine: Engine, create: Callable[[str], str], tmp_path: Path, call: str, server_side_copy: Any
) -> None:
    """``"nombre"`` y ``NOMBRE``: SQLAlchemy da a las dos el nombre ``nombre``."""
    columns = 'id NUMBER(9) PRIMARY KEY, "nombre" NUMBER(9), NOMBRE NUMBER(9)'
    table = create(columns)
    owner = f"zz_case_{uuid.uuid4().hex[:8]}"
    with engine.begin() as conn:
        source = conn.exec_driver_sql("SELECT LOWER(USER) FROM dual").scalar_one()
        conn.exec_driver_sql(f'CREATE USER {owner} IDENTIFIED BY "Zz{uuid.uuid4().hex}" QUOTA UNLIMITED ON users')
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql(f"CREATE TABLE {owner}.{table} ({columns}) TABLESPACE users")
            conn.exec_driver_sql(f"INSERT INTO {table} VALUES (1, 10, 20)")
            conn.exec_driver_sql(f"INSERT INTO {owner}.{table} VALUES (9, 1, 2)")
        config = DumpConfig(
            source_engine=engine,
            target_engine=engine,
            source_schema=source,
            target_schema=owner,
            tables=[table],
            truncate_target=True,
            server_side_copy=server_side_copy,
            output_dir=tmp_path,
        )

        with pytest.raises(DumpError) as info:
            getattr(DumpOrchestrator(config), call)()

        assert info.value.code == "DUMP_COLUMN_COLLISION"
        assert _rows(engine, f'SELECT id, "nombre", NOMBRE FROM {owner}.{table}') == [(9, 1, 2)]
    finally:
        with engine.begin() as conn:
            conn.exec_driver_sql(f"DROP USER {owner} CASCADE")
