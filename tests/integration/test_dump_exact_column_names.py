"""PostgreSQL: columnas que solo difieren en mayúsculas y columnas ``DOMAIN`` (DP-4, DP-10 y BK-11, 10.6.0).

    UTIL_BBDD_TEST_POSTGRESQL_URL="postgresql+psycopg://usuario:clave@servidor:5432/basedatos" \\
        pytest tests/integration/test_dump_exact_column_names.py -m integration

Antes, los tres casos terminaban en ``success`` con un valor perdido o cambiado.
"""

from __future__ import annotations

import os
import uuid

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from sqlalchemy import Engine, create_engine, text

from util_bbdd.bulk import BulkCrud
from util_bbdd.bulk.options import ParallelOptions
from util_bbdd.dump import DumpConfig, DumpOrchestrator
from util_bbdd.exceptions import DumpError

pytestmark = [pytest.mark.integration]


@pytest.fixture
def pg() -> Iterator[tuple[Engine, str, str]]:
    raw = os.environ.get("UTIL_BBDD_TEST_POSTGRESQL_URL")
    if not raw:
        pytest.skip("sin UTIL_BBDD_TEST_POSTGRESQL_URL")
    engine = create_engine(raw)
    suffix = uuid.uuid4().hex[:8]
    schemas = (f"zz_src_{suffix}", f"zz_dst_{suffix}")
    with engine.begin() as conn:
        for schema in schemas:
            conn.execute(text(f"CREATE SCHEMA {schema}"))
    try:
        yield engine, *schemas
    finally:
        with engine.begin() as conn:
            for schema in schemas:
                conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        engine.dispose()


def _run(engine: Engine, sql: str) -> list[tuple[Any, ...]]:
    with engine.begin() as conn:
        result = conn.execute(text(sql))
        return [tuple(row) for row in result] if result.returns_rows else []


def _config(pg: tuple[Engine, str, str], tmp_path: Path, **options: Any) -> DumpConfig:
    engine, source, target = pg
    return DumpConfig(
        source_engine=engine,
        target_engine=create_engine(engine.url),  # otro pool
        source_schema=source,
        target_schema=target,
        tables=["t"],
        output_dir=tmp_path,
        truncate_target=True,
        **options,
    )


@pytest.mark.parametrize("server_side_copy", ["off", "auto"])
def test_each_column_is_dumped_to_its_own(pg: tuple[Engine, str, str], tmp_path: Path, server_side_copy: str) -> None:
    engine, source, target = pg
    for schema in (source, target):
        _run(engine, f'CREATE TABLE {schema}.t (id int PRIMARY KEY, "Nombre" int, nombre int)')
    _run(engine, f"INSERT INTO {source}.t VALUES (1, 10, 20)")
    config = _config(pg, tmp_path, server_side_copy=server_side_copy)

    result = DumpOrchestrator(config).run()

    config.target_engine.dispose()
    assert [r.status for r in result.table_results] == ["success"]
    assert _run(engine, f'SELECT id, "Nombre", nombre FROM {target}.t') == [(1, 10, 20)]


def test_ambiguous_columns_stop_before_emptying_the_target(pg: tuple[Engine, str, str], tmp_path: Path) -> None:
    engine, source, target = pg
    _run(engine, f"CREATE TABLE {source}.t (id int PRIMARY KEY, nombre int)")
    _run(engine, f'CREATE TABLE {target}.t (id int PRIMARY KEY, "Nombre" int, "NOMBRE" int)')
    _run(engine, f"INSERT INTO {target}.t VALUES (9, 1, 2)")
    config = _config(pg, tmp_path)

    with pytest.raises(DumpError) as info:
        DumpOrchestrator(config).run()

    config.target_engine.dispose()
    assert info.value.code == "DUMP_COLUMN_COLLISION"
    assert _run(engine, f"SELECT * FROM {target}.t") == [(9, 1, 2)]


@pytest.mark.parametrize("text_target", [False, True], ids=["mismo tipo", "texto"])
def test_domains_keep_their_exact_value(pg: tuple[Engine, str, str], tmp_path: Path, text_target: bool) -> None:
    """Lo mismo que sus tipos base en la misma tabla."""
    engine, source, target = pg
    bases = {"j": "jsonb", "i": "interval", "m": "money"}
    for schema in (source, target):
        for name, base in bases.items():
            _run(engine, f"CREATE DOMAIN {schema}.d_{name} AS {'text' if text_target and schema == target else base}")
        plain = {n: "text" if text_target and schema == target else b for n, b in bases.items()}
        columns = ", ".join(f"{n} {schema}.d_{n}, {n}_base {base}" for n, base in plain.items())
        _run(engine, f"CREATE TABLE {schema}.t (id int PRIMARY KEY, {columns})")
    values = {"j": '{"n": 1.234567890123456789012}', "i": "1 mon 2 days 03:04:05.6", "m": "12345678901.23"}
    row = ", ".join(f"'{values[n]}', '{values[n]}'" for n in bases)
    _run(engine, f"INSERT INTO {source}.t VALUES (1, {row})")
    config = _config(pg, tmp_path)

    result = DumpOrchestrator(config).run()

    config.target_engine.dispose()
    assert [r.status for r in result.table_results] == ["success"]
    columns = ", ".join(f"{n}::text, {n}_base::text" for n in bases)
    after = _run(engine, f"SELECT {columns} FROM {target}.t")[0]
    assert after[::2] == after[1::2]
    if not text_target:
        assert after == _run(engine, f"SELECT {columns} FROM {source}.t")[0]


@pytest.mark.parametrize("workers", [1, 2])
def test_bulk_writes_each_column_to_its_own(pg: tuple[Engine, str, str], workers: int) -> None:
    engine, schema, _target = pg
    _run(engine, f'CREATE TABLE {schema}.t (id int PRIMARY KEY, "Foo" int, foo int)')
    crud = BulkCrud(engine, parallel=ParallelOptions(mode="manual", max_workers=workers))
    frame = pd.DataFrame({"id": [1, 2], "Foo": [10, 11], "foo": [20, 21]})

    crud.bulk_insert_from_df(frame, f"{schema}.t")
    assert _run(engine, f"SELECT * FROM {schema}.t ORDER BY id") == [(1, 10, 20), (2, 11, 21)]

    crud.bulk_update_from_df(frame.assign(Foo=[1, 1], foo=[2, 2]), f"{schema}.t")
    assert _run(engine, f"SELECT * FROM {schema}.t ORDER BY id") == [(1, 1, 2), (2, 1, 2)]
