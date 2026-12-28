"""Nombres homónimos, copias de FK y valores por defecto del catálogo contra los motores reales (11.2.0).

Requiere ``UTIL_BBDD_TEST_{POSTGRESQL,MYSQL,MARIADB,MSSQL,ORACLE}_URL``; el motor sin variable se salta. Crea y borra sus propios
objetos con el prefijo ``zz_cat_``.
"""

from __future__ import annotations

import os
import runpy
import uuid

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest

from sqlalchemy import Engine, create_engine, text

from util_bbdd import BulkCrud, SyncDatabaseManager
from util_bbdd.metadata import CatalogSource, Kind
from util_bbdd.metadata.ddl import mysql_table_ddl, table_ddl
from util_bbdd.migrate import MigrationPlanner

pytestmark = pytest.mark.integration

S = f"zz_cat_{uuid.uuid4().hex[:8]}"


@contextmanager
def _engine(name: str) -> Iterator[Engine]:
    url = os.environ.get(f"UTIL_BBDD_TEST_{name}_URL")
    if not url:
        pytest.skip(f"UTIL_BBDD_TEST_{name}_URL no definida")
    engine = create_engine(url)
    try:
        yield engine
    finally:
        engine.dispose()


def _run(engine: Engine, *statements: str) -> None:
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        for statement in statements:
            conn.exec_driver_sql(statement)


def _manager(engine: Engine, db_type: str, **extra: Any) -> SyncDatabaseManager:
    url = engine.url
    params = {"host": url.host, "port": url.port, "user": url.username, "password": url.password}
    return SyncDatabaseManager(db_type, {**params, "database": url.database, **extra}, use_pool=False)


@pytest.fixture
def pg() -> Iterator[Engine]:
    with _engine("POSTGRESQL") as engine:
        _run(engine, f"CREATE SCHEMA {S}")
        try:
            yield engine
        finally:
            _run(engine, f"DROP SCHEMA {S} CASCADE")


def test_postgresql_ddl_of_a_child_of_a_partitioned_table_can_be_run(pg: Engine) -> None:
    _run(
        pg,
        f"CREATE TABLE {S}.p (id int PRIMARY KEY) PARTITION BY RANGE (id)",
        f"CREATE TABLE {S}.p1 PARTITION OF {S}.p FOR VALUES FROM (0) TO (10)",
        f"CREATE TABLE {S}.p2 PARTITION OF {S}.p FOR VALUES FROM (10) TO (20)",
        f"CREATE TABLE {S}.h (id int, p int CONSTRAINT fk_h REFERENCES {S}.p (id)) PARTITION BY RANGE (id)",
        f"CREATE TABLE {S}.h1 PARTITION OF {S}.h FOR VALUES FROM (0) TO (10)",
        f"CREATE TABLE {S}.s (id int, p int CONSTRAINT fk_s REFERENCES {S}.p (id))",
    )
    source = CatalogSource.from_engine(pg)
    ddl = {name: table_ddl(source, name, S).text for name in ("h", "h1", "s")}
    assert [text_.count("FOREIGN KEY") for text_ in ddl.values()] == [1, 0, 1]  # la partición la hereda de ``h``
    _run(pg, f"DROP TABLE {S}.s", ddl["s"])
    assert table_ddl(CatalogSource.from_engine(pg), "s", S).text == ddl["s"]


def test_postgresql_view_ddl_gives_the_requested_view(pg: Engine) -> None:
    _run(pg, *(f'CREATE VIEW {S}."{name}" AS SELECT {n} AS n' for n, name in enumerate(("v", "V", "order"))))
    with _manager(pg, "postgresql", schema=S) as manager:
        for n, name in enumerate(("v", "V", "order")):
            ddl = manager.get_view_ddl(name)
            assert f"SELECT {n} AS n" in ddl
            _run(pg, f'DROP VIEW {S}."{name}"', ddl.replace("CREATE VIEW ", f"CREATE VIEW {S}.", 1))
    with pg.connect() as conn:
        views = conn.execute(text("SELECT viewname FROM pg_views WHERE schemaname = :s"), {"s": S}).scalars()
        assert set(views) == {"v", "V", "order"}


def test_postgresql_unique_indexes_of_a_self_referenced_table_are_disabled_and_restored(pg: Engine) -> None:
    _run(
        pg,
        f"CREATE TABLE {S}.t (id int PRIMARY KEY, p int REFERENCES {S}.t (id), u int, pu int)",
        f"CREATE UNIQUE INDEX ux_t ON {S}.t (u)",
        f"ALTER TABLE {S}.t ADD CONSTRAINT fk_u FOREIGN KEY (pu) REFERENCES {S}.t (u)",
    )
    before = table_ddl(CatalogSource.from_engine(pg), "t", S).text
    assert "CREATE UNIQUE INDEX ux_t" in before
    engine = create_engine(pg.url, connect_args={"options": f"-csearch_path={S}"})
    crud = BulkCrud(engine)
    with crud.bulk_session(), crud.maintenance_scope("t", disable_indexes="all") as scope:
        frame = pd.DataFrame({"id": range(1, 101), "p": 1, "u": range(1, 101), "pu": 1})
        crud.bulk_insert_from_df(frame, "t", generar_sql=False)
    engine.dispose()
    assert {(r.index_name, r.action) for r in scope.index_results} >= {("t_pkey", "recreated"), ("ux_t", "recreated")}
    assert table_ddl(CatalogSource.from_engine(pg), "t", S).text == before


@pytest.mark.parametrize("collation", ["Latin1_General_CI_AS", "Latin1_General_CS_AS"])
def test_sqlserver_filter_follows_the_collation_with_and_without_cache(collation: str) -> None:
    with _engine("MSSQL") as admin:
        _run(admin, f"CREATE DATABASE {S} COLLATE {collation}")
        engine = create_engine(admin.url.set(database=S))
        try:
            _run(engine, "CREATE TABLE zz_h (a int, b int, c int)")
            expected = 3 if "_CI_" in collation else 0
            for cached in (False, True):
                source = CatalogSource.from_engine(engine)
                if cached:
                    source.snapshot(kinds={Kind.COLUMNS})
                found = source.snapshot(kinds={Kind.COLUMNS}, tables=["ZZ_H"])
                assert len(found.data[Kind.COLUMNS]) == expected
        finally:
            engine.dispose()
            _run(admin, f"DROP DATABASE {S}")


@pytest.mark.parametrize("name", ["MYSQL", "MARIADB"])
def test_mysql_colon_in_the_name_and_partial_ddl_with_the_same_defaults(name: str) -> None:
    table, copy = f"{S} :anual", f"{S}_copia"
    with _engine(name) as engine:
        _run(
            engine,
            f"CREATE TABLE `{table}` (id int PRIMARY KEY, "
            "a datetime(6) DEFAULT current_timestamp(6) ON UPDATE current_timestamp(6), "
            "b date DEFAULT (curdate() + interval 1 day), c char(36) DEFAULT (uuid()), "
            "d varchar(9) DEFAULT '''x''', e bit(3) DEFAULT b'101', f varchar(9) DEFAULT 'a (b)', h varchar(9) DEFAULT 'a\\\\b', "
            "g timestamp NULL DEFAULT current_timestamp ON UPDATE current_timestamp INVISIBLE)",
        )
        try:
            source = CatalogSource.from_engine(engine)
            assert table_ddl(source, table).origin == "engine"
            with _manager(engine, name.lower()) as manager:
                assert manager.get_table_ddl(table).origin == "engine"
            snapshot = source.snapshot(kinds={Kind.COLUMNS, Kind.PRIMARY_KEYS})
            _run(
                engine, mysql_table_ddl(copy, snapshot.columns(table), snapshot.primary_key(table), engine=name.lower())
            )
            again = CatalogSource.from_engine(engine).snapshot(kinds={Kind.COLUMNS})
            assert [(c.name, c.default, c.on_update) for c in again.columns(copy)] == [
                (c.name, c.default, c.on_update) for c in snapshot.columns(table)
            ]
        finally:
            _run(engine, f"DROP TABLE IF EXISTS `{table}`, `{copy}`")


def test_mysql_unique_index_on_an_expression_is_only_an_index() -> None:
    with _engine("MYSQL") as engine:
        _run(engine, f"CREATE TABLE {S} (a varchar(9), UNIQUE KEY uf ((lower(a))), UNIQUE KEY uk (a))")
        try:
            snapshot = CatalogSource.from_engine(engine).snapshot(kinds={Kind.UNIQUES, Kind.INDEXES}, tables=[S])
            assert [(u.name, u.columns) for u in snapshot.uniques(S)] == [("uk", ("a",))]
            assert {(i.name, i.unique) for i in snapshot.indexes(S)} == {("uf", True), ("uk", True)}
        finally:
            _run(engine, f"DROP TABLE {S}")


def test_oracle_target_can_be_checked_in_any_version() -> None:
    """Antes de la 12c no hay contenedor: pedir su nombre daba ORA-02003 y ``check_target`` fallaba."""
    with _engine("ORACLE") as engine:
        with engine.connect() as conn:
            user = str(conn.exec_driver_sql("SELECT USER FROM dual").scalar_one())
            version = conn.dialect.server_version_info or ()
        path = Path(__file__).parents[2] / "unit" / "migrate" / "_snapshot_source.py"
        fake = SimpleNamespace(**runpy.run_path(str(path)))
        columns = fake.col(S, "id", 1, "int(11)", nullable=False), fake.pk(S, "id")
        source = fake.fake_manager("mariadb", fake.table(S), *columns)
        plan = MigrationPlanner(source_engine="mariadb", target_engine="oracle").plan(source, "s")
        url = engine.url
        params = {"host": url.host, "port": url.port, "user": url.username, "password": url.password}
        params["service_name"] = url.query["service_name"]
        with SyncDatabaseManager("oracle", params, use_pool=False) as manager:
            check = plan.check_target(manager, schema=user, validate_objects=True)
    assert (check.database is None) == (version < (12,))
    assert check.objects == ()


@pytest.mark.parametrize("name", ["POSTGRESQL", "MSSQL"])
def test_the_ddl_of_a_key_to_a_unique_index_of_its_table_can_be_run(name: str) -> None:
    table = f"{S}_propia"
    with _engine(name) as engine:
        _run(
            engine,
            f"CREATE TABLE {table} (id int NOT NULL PRIMARY KEY, k int NOT NULL, r int)",
            f"CREATE UNIQUE INDEX {table}_k ON {table} (k)",
            f"ALTER TABLE {table} ADD CONSTRAINT {table}_r FOREIGN KEY (r) REFERENCES {table} (k)",
            f"ALTER TABLE {table} ADD CONSTRAINT {table}_i FOREIGN KEY (r) REFERENCES {table} (id)",
        )
        try:
            ddl = table_ddl(CatalogSource.from_engine(engine), table)
            _run(engine, f"DROP TABLE {table}", ddl.text)
            assert table_ddl(CatalogSource.from_engine(engine), table) == ddl
            keys = CatalogSource.from_engine(engine).snapshot(kinds={Kind.FOREIGN_KEYS}).foreign_keys(table)
            assert {fk.name for fk in keys} == {f"{table}_r", f"{table}_i"}
        finally:
            _run(engine, f"DROP TABLE IF EXISTS {table}")
