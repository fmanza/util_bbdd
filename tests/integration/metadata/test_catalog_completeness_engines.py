"""El catálogo lee lo que hay en cada motor, también lo que oculta o repite (10.8.0).

Requiere ``UTIL_BBDD_TEST_{POSTGRESQL,MARIADB,MYSQL,ORACLE,MSSQL}_URL`` con un usuario que pueda crear otros; el motor sin
variable se salta. Crea y borra sus propios objetos.
"""

from __future__ import annotations

import os
import secrets
import uuid

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pandas as pd
import pytest

from sqlalchemy import Engine, create_engine, inspect
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from util_bbdd import BulkCrud, DumpOrchestrator, MigrationPlanner
from util_bbdd.dump import DumpConfig
from util_bbdd.metadata import CatalogSource, Kind
from util_bbdd.metadata.reflection import prefetch_table_metadata
from util_bbdd.metadata.visibility import schema_visibility

pytestmark = pytest.mark.integration

S = f"zz_cat_{uuid.uuid4().hex[:8]}"


@contextmanager
def _engine(name: str) -> Iterator[tuple[Engine, Callable[..., None]]]:
    url = os.environ.get(f"UTIL_BBDD_TEST_{name}_URL")
    if not url:
        pytest.skip(f"UTIL_BBDD_TEST_{name}_URL no definida")
    engine = create_engine(url, isolation_level="AUTOCOMMIT")

    def run(*statements: str, ignore: bool = False) -> None:
        with engine.connect() as conn:
            for statement in statements:
                try:
                    conn.exec_driver_sql(statement)
                except SQLAlchemyError:
                    if not ignore:
                        raise

    try:
        yield engine, run
    finally:
        engine.dispose()


def test_postgresql_foreign_key_to_a_partitioned_table_is_one() -> None:
    with _engine("POSTGRESQL") as (engine, run):
        try:
            run(
                f"CREATE SCHEMA {S}",
                f"CREATE TABLE {S}.p (id int PRIMARY KEY) PARTITION BY RANGE (id)",
                f"CREATE TABLE {S}.p1 PARTITION OF {S}.p FOR VALUES FROM (0) TO (10)",
                f"CREATE TABLE {S}.p2 PARTITION OF {S}.p FOR VALUES FROM (10) TO (20)",
                f"CREATE TABLE {S}.h (id int, p int CONSTRAINT fk_h REFERENCES {S}.p (id)) PARTITION BY RANGE (id)",
                f"CREATE TABLE {S}.h1 PARTITION OF {S}.h FOR VALUES FROM (0) TO (10)",
            )
            snapshot = CatalogSource.from_engine(engine).snapshot(S, kinds={Kind.FOREIGN_KEYS})
            assert {(fk.table, fk.ref_table) for fk in snapshot.all_foreign_keys()} == {("h", "p"), ("h1", "p")}
            assert len(snapshot.all_foreign_keys()) == 2
            reflected = prefetch_table_metadata(inspect(engine), S, ["h", "h1"], kinds=["fks"])
            assert [fk["referred_table"] for t in ("h", "h1") for fk in reflected.get("fks", t)] == ["p", "p"]
        finally:
            run(f"DROP SCHEMA {S} CASCADE", ignore=True)


@pytest.mark.parametrize("name", ["MARIADB", "MYSQL"])
def test_a_reader_gets_the_actions_and_does_not_invent_counts(name: str) -> None:
    password = f"Aa1{secrets.token_hex(10)}"
    with _engine(name) as (admin, run):
        readers = {
            "read": f"SELECT ON {S}.*",
            "tbl": f"SELECT ON {S}.h",
            "col": f"SELECT (id) ON {S}.h",
            "all": f"SELECT, TRIGGER, EVENT ON {S}.*",
        }
        try:
            run(
                f"CREATE DATABASE {S}",
                f"CREATE TABLE {S}.p (id INT PRIMARY KEY)",
                f"CREATE TABLE {S}.h (id INT PRIMARY KEY, a INT, b INT, c INT, "
                f"CONSTRAINT fk_a FOREIGN KEY (a) REFERENCES {S}.p (id) ON DELETE CASCADE ON UPDATE SET NULL, "
                f"CONSTRAINT fk_b FOREIGN KEY (b) REFERENCES {S}.p (id), "
                f"CONSTRAINT fk_c FOREIGN KEY (c) REFERENCES {S}.p (id) ON DELETE NO ACTION ON UPDATE RESTRICT)",
                f"CREATE TRIGGER {S}.tr BEFORE INSERT ON {S}.p FOR EACH ROW SET NEW.id = NEW.id",
            )
            for user, grant in readers.items():
                run(
                    f"CREATE USER zz_{user}_{S[-8:]} IDENTIFIED BY '{password}'",
                    f"GRANT {grant} TO zz_{user}_{S[-8:]}",
                )

            def read(
                engine: Engine,
            ) -> tuple[dict[str, tuple[str, str]], dict[str, dict[str, str]], dict[str, int | None]]:
                data = CatalogSource.from_engine(engine).snapshot(S, kinds={Kind.FOREIGN_KEYS, Kind.OBJECT_COUNTS})
                reflected = prefetch_table_metadata(inspect(engine), S, ["h"], kinds=["fks"]).get("fks", "h")
                return (
                    {fk.name: (fk.on_delete, fk.on_update) for fk in data.all_foreign_keys()},
                    {str(fk["name"]): dict(fk["options"]) for fk in reflected},
                    {c.code: c.count for c in data.data[Kind.OBJECT_COUNTS] if c.code in ("TRIGGERS", "EVENTS")},
                )

            expected = read(admin)
            assert expected[0]["fk_a"] == ("CASCADE", "SET NULL")
            assert expected[2] == {"TRIGGERS": 1, "EVENTS": 0}
            for user in readers:
                url = make_url(os.environ[f"UTIL_BBDD_TEST_{name}_URL"])
                reader = create_engine(url.set(username=f"zz_{user}_{S[-8:]}", password=password, database=S))
                try:
                    actions, reflected, counts = read(reader)
                    hidden = schema_visibility(inspect(reader), S).hidden_fks
                finally:
                    reader.dispose()
                assert counts == (expected[2] if user == "all" else {"TRIGGERS": None, "EVENTS": None}), user
                if user != "col":
                    assert (actions, reflected, hidden) == (*expected[:2], ()), user
                for name_, found in actions.items():  # con solo unas columnas: o bien leídas, o bien anotadas
                    assert found == expected[0][name_] or ("h", name_) in hidden
        finally:
            run(f"DROP DATABASE {S}", *(f"DROP USER zz_{user}_{S[-8:]}" for user in readers), ignore=True)


def test_sqlserver_partition_column_is_not_a_key_column() -> None:
    with _engine("MSSQL") as (engine, run):
        try:
            run(
                f"CREATE PARTITION FUNCTION {S}_f (INT) AS RANGE LEFT FOR VALUES (10)",
                f"CREATE PARTITION SCHEME {S}_s AS PARTITION {S}_f ALL TO ([PRIMARY])",
                f"CREATE TABLE dbo.{S} (id INT NOT NULL, a INT, b INT) ON {S}_s (id)",
                f"CREATE INDEX ix_a ON dbo.{S} (a) INCLUDE (b) ON {S}_s (id)",
            )
            (index,) = CatalogSource.from_engine(engine).snapshot("dbo", kinds={Kind.INDEXES}, tables=[S]).indexes(S)
            assert (index.columns, index.include) == (("a",), ("b",))
            (reflected,) = prefetch_table_metadata(inspect(engine), "dbo", [S], kinds=["indexes"]).get("indexes", S)
            assert reflected["column_names"] == ["a"]
            assert reflected["dialect_options"]["mssql_include"] == ["b"]
        finally:
            run(
                f"DROP TABLE dbo.{S}", f"DROP PARTITION SCHEME {S}_s", f"DROP PARTITION FUNCTION {S}_f", ignore=True
            )  # fmt: skip


def test_oracle_invisible_columns_are_read_and_copied(tmp_path: Path) -> None:
    password = f"Aa1{secrets.token_hex(10)}"
    with _engine("ORACLE") as (admin, run):
        users = [f"{S}_{side}".upper() for side in "ab"]
        engines: list[Engine] = []
        try:
            for user in users:
                run(
                    f'CREATE USER {user} IDENTIFIED BY "{password}" QUOTA UNLIMITED ON USERS DEFAULT TABLESPACE USERS',
                    f"GRANT CREATE SESSION, CREATE TABLE, CREATE TYPE TO {user}",
                )
                run(
                    f"CREATE TYPE {user}.punto AS OBJECT (x NUMBER, y NUMBER)",
                    f"CREATE TABLE {user}.t (id NUMBER(9) PRIMARY KEY, oculta VARCHAR2(9) INVISIBLE, n NUMBER(9), "
                    "doble NUMBER INVISIBLE GENERATED ALWAYS AS (n * 2) VIRTUAL)",
                    f"CREATE INDEX {user}.ix_f ON {user}.t (UPPER(oculta))",  # crea una columna oculta interna
                    f"CREATE TABLE {user}.o (id NUMBER(9), p {user}.punto, x XMLTYPE)",  # y estas, sus atributos
                )
                url = make_url(os.environ["UTIL_BBDD_TEST_ORACLE_URL"]).set(username=user, password=password)
                engines.append(create_engine(url))
            source, target = engines
            snapshot = CatalogSource.from_engine(source).snapshot(users[0], kinds={Kind.COLUMNS})
            assert [(c.name, c.ordinal, c.extra) for c in snapshot.columns("T")] == [
                ("ID", 1, None),
                ("N", 2, None),
                ("OCULTA", 3, "INVISIBLE"),
                ("DOBLE", 4, "INVISIBLE"),
            ]
            assert [c.name for c in snapshot.columns("O")] == ["ID", "P", "X"]
            meta = prefetch_table_metadata(inspect(source), None, ["t"], kinds=["columns"])
            assert [c["name"] for c in meta.get("columns", "t")] == ["id", "n", "oculta", "doble"]

            plan = MigrationPlanner("oracle", "postgresql").plan(CatalogSource.from_engine(source), users[0])
            ddl = plan.emit_ddl().lower()
            assert "oculta varchar" in ddl.replace('"', "") and "invisible" not in ddl  # migrate la crea visible

            crud = BulkCrud(source)
            crud.bulk_insert_from_df(pd.DataFrame({"id": [1], "n": [2]}), "t")  # sin exigir la oculta
            crud.bulk_insert_from_df(pd.DataFrame({"id": [2], "n": [3], "oculta": ["x"]}), "t")
            config = DumpConfig(source_engine=source, target_engine=target, tables=["t"], output_dir=tmp_path)
            result = DumpOrchestrator(config).run()
            assert [(table.status, table.error_msg) for table in result.table_results] == [("success", "")]
            with target.connect() as conn:
                rows = conn.exec_driver_sql("SELECT id, n, oculta, doble FROM t ORDER BY id").all()
            assert [tuple(row) for row in rows] == [(1, 2, None, 4), (2, 3, "x", 6)]
        finally:
            for engine in engines:
                engine.dispose()
            run(*(f"DROP USER {user} CASCADE" for user in users), ignore=True)
