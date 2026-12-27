"""Cargas que fallan a medias, en motores reales (10.8.0).

Requiere ``UTIL_BBDD_TEST_<MOTOR>_URL`` de cada motor, con un usuario que pueda crear usuarios (PostgreSQL y Oracle).
"""

from __future__ import annotations

import os
import secrets
import uuid

from collections.abc import Iterator
from pathlib import Path

import pandas as pd
import pytest

from sqlalchemy import Engine, create_engine, text

from util_bbdd.bulk import BulkCrud, ParallelBulkLoader
from util_bbdd.bulk.options import ParallelOptions
from util_bbdd.dump import DumpConfig, DumpOrchestrator, restore_constraints
from util_bbdd.exceptions import ParallelLoadError

pytestmark = [pytest.mark.integration]

ENVS = {"mssql": "UTIL_BBDD_TEST_MSSQL_URL", "oracle": "UTIL_BBDD_TEST_ORACLE_URL"}


def _url(env: str) -> str:
    raw = os.environ.get(env)
    if not raw:
        pytest.skip(f"sin {env}")
    return raw


def _run(engine: Engine, *statements: str) -> None:
    with engine.begin() as conn:
        for statement in statements:
            conn.execute(text(statement))


def _count(engine: Engine, table: str) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one())


@pytest.fixture
def pg() -> Iterator[tuple[Engine, str]]:
    engine = create_engine(_url("UTIL_BBDD_TEST_POSTGRESQL_URL"))
    name = f"zz_lf_{uuid.uuid4().hex[:8]}"
    _run(engine, f"CREATE SCHEMA {name}_s", f"CREATE SCHEMA {name}_d")
    yield engine, name
    _run(engine, f"DROP SCHEMA {name}_s CASCADE", f"DROP SCHEMA {name}_d CASCADE")
    engine.dispose()


@pytest.mark.parametrize("parallel", [False, True], ids=["maintenance_scope", "ParallelBulkLoader"])
def test_postgresql_owner_without_superuser_can_load_a_table_with_foreign_keys(
    pg: tuple[Engine, str], caplog: pytest.LogCaptureFixture, parallel: bool
) -> None:
    """``DISABLE TRIGGER ALL`` exige superusuario si hay claves foráneas: se avisa y se carga con ellas activas."""
    admin, name = pg
    password = secrets.token_hex(12)
    schema = f"{name}_d"
    _run(admin, f"CREATE ROLE {name} LOGIN PASSWORD '{password}'", f"GRANT CREATE, USAGE ON SCHEMA {schema} TO {name}")
    owner = create_engine(admin.url.set(username=name, password=password))
    try:
        _run(
            owner,
            f"CREATE TABLE {schema}.padre (id INT PRIMARY KEY)",
            f"CREATE TABLE {schema}.hija (id INT PRIMARY KEY, p INT REFERENCES {schema}.padre)",
            f"INSERT INTO {schema}.padre VALUES (1)",
        )
        for table, column, notices in (("hija", "p", 1), ("suelta", "v", 0)):
            if table == "suelta":
                _run(owner, f"CREATE TABLE {schema}.suelta (id INT PRIMARY KEY, v INT)")
            caplog.clear()
            df = pd.DataFrame({"id": [1, 2], column: [1, 1]})
            if parallel:
                options = ParallelOptions(max_workers=1, disable_constraints=True)
                ParallelBulkLoader(owner, parallel=options).load(f"{schema}.{table}", [lambda df=df: iter([df])])
            else:
                crud = BulkCrud(owner)
                with crud.bulk_session(), crud.maintenance_scope(f"{schema}.{table}"):
                    crud.bulk_insert_from_df(df, f"{schema}.{table}", generar_sql=False)
            assert _count(owner, f"{schema}.{table}") == 2
            assert bool([m for m in caplog.messages if "privilegios" in m]) is bool(notices)
    finally:
        owner.dispose()
        _run(admin, f"DROP OWNED BY {name} CASCADE", f"DROP ROLE {name}")


@pytest.mark.parametrize("option", ["max_parallel_tables", "parallel_pk_ranges"])
def test_postgresql_same_engine_on_both_sides_does_not_run_out_of_connections(
    pg: tuple[Engine, str], tmp_path: Path, option: str
) -> None:
    admin, name = pg
    tables = [f"t{i}" for i in range(4)]
    for table in tables:
        ddl = "(id INT PRIMARY KEY, v TEXT)"
        _run(
            admin,
            f"CREATE TABLE {name}_s.{table} {ddl}",
            f"CREATE TABLE {name}_d.{table} {ddl}",
            f"INSERT INTO {name}_s.{table} SELECT g, repeat('x', 200) FROM generate_series(1, 20000) g",
        )
    engine = create_engine(admin.url, pool_size=4, max_overflow=0, pool_timeout=3)
    try:
        config = DumpConfig(
            engine, engine, source_schema=f"{name}_s", target_schema=f"{name}_d", tables=tables, output_dir=tmp_path
        )
        setattr(config, option, 4)
        result = DumpOrchestrator(config).run()
    finally:
        engine.dispose()

    assert [(t.status, t.target_rows_after, t.error_msg) for t in result.table_results] == [("success", 20000, "")] * 4


def test_postgresql_foreign_key_to_another_schema_is_not_a_cycle(pg: tuple[Engine, str], tmp_path: Path) -> None:
    engine, name = pg
    source, target = f"{name}_s", f"{name}_d"
    _run(
        engine,
        f"CREATE TABLE {target}.b (id INT PRIMARY KEY)",
        f"CREATE TABLE {source}.a (id INT PRIMARY KEY, x INT REFERENCES {target}.b)",
        f"CREATE TABLE {source}.b (id INT PRIMARY KEY, x INT REFERENCES {source}.a)",
    )
    config = DumpConfig(
        engine, engine, source_schema=source, target_schema=target, tables=["a", "b"], output_dir=tmp_path
    )

    plan = DumpOrchestrator(config).plan()

    assert (plan.load_order, plan.cycles) == (["a", "b"], [])
    assert [t.outside_references for t in plan.tables] == [(f"{target}.b",), ()]


@pytest.mark.parametrize("dialect", ["mssql", "oracle"])
def test_one_constraint_that_cannot_be_enabled_does_not_leave_the_others_disabled(dialect: str, tmp_path: Path) -> None:
    engine = create_engine(_url(ENVS[dialect]))
    name = f"zz_lf_{uuid.uuid4().hex[:8]}"
    journal = tmp_path / "constraints.json"
    _run(
        engine,
        f"CREATE TABLE {name}_p (id INT PRIMARY KEY)",
        f"INSERT INTO {name}_p VALUES (1)",
        f"CREATE TABLE {name} (id INT PRIMARY KEY, a INT CONSTRAINT {name}_fa REFERENCES {name}_p, "
        f"b INT CONSTRAINT {name}_fb REFERENCES {name}_p, c INT CONSTRAINT {name}_ck CHECK (c > 0))",
    )
    states = (
        f"SELECT name FROM (SELECT name, is_disabled, parent_object_id FROM sys.foreign_keys UNION ALL SELECT name, "
        f"is_disabled, parent_object_id FROM sys.check_constraints) x WHERE parent_object_id = OBJECT_ID('{name}') "
        "AND is_disabled = 1"
        if dialect == "mssql"
        else f"SELECT constraint_name FROM user_constraints WHERE table_name = '{name.upper()}' AND status = 'DISABLED'"
    )
    try:
        options = ParallelOptions(max_workers=2, disable_constraints=True, constraints_journal=journal)
        loader = ParallelBulkLoader(engine, parallel=options)
        frames = [pd.DataFrame({"id": [i], "a": [1 if i == 1 else 99], "b": [1], "c": [1]}) for i in (1, 2)]

        with pytest.raises(ParallelLoadError) as info:
            loader.load(name, [lambda df=df: iter([df]) for df in frames])

        assert (info.value.result.total_rows, _count(engine, name)) == (2, 2)
        with engine.connect() as conn:
            assert [str(n).lower() for n in conn.execute(text(states)).scalars()] == [f"{name}_fa"]
        assert journal.exists()

        _run(engine, f"DELETE FROM {name} WHERE id = 2")
        results = restore_constraints(engine, journal)
        assert "failed" not in {r.status for r in results}
        with engine.connect() as conn:
            assert conn.execute(text(states)).all() == []
        assert not journal.exists()
    finally:
        _run(engine, f"DROP TABLE {name}", f"DROP TABLE {name}_p")
        engine.dispose()
