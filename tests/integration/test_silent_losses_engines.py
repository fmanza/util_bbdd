"""Fallos que perdían datos o el estado del destino sin aviso, en motores reales (11.1.0).

Requiere ``UTIL_BBDD_TEST_{POSTGRESQL,MSSQL,ORACLE}_URL`` con un usuario que pueda crear bases de datos y usuarios; el motor
sin variable se salta. Crea y borra sus propios objetos (``zz_sl_*``).
"""

from __future__ import annotations

import logging
import os
import re
import secrets
import uuid

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pandas as pd
import pytest

from sqlalchemy import Engine, create_engine
from sqlalchemy.exc import SQLAlchemyError

from util_bbdd import SyncDatabaseManager
from util_bbdd.bulk import BulkCrud
from util_bbdd.dump import ConstraintManager, DumpConfig, DumpOrchestrator, restore_constraints
from util_bbdd.exceptions import InvalidArgumentError
from util_bbdd.metadata import CatalogSource, Kind, TableFilter, facts
from util_bbdd.migrate import MigrationPlanner
from util_bbdd.migrate.emitters.oracle import _time_of_day
from util_bbdd.migrate.ir.models import CanonicalColumn

pytestmark = pytest.mark.integration

S = f"zz_sl_{uuid.uuid4().hex[:8]}"


def _run(engine: Engine, *statements: str, ignore: bool = False) -> None:
    with engine.connect() as conn:
        for statement in statements:
            try:
                conn.exec_driver_sql(statement)
            except SQLAlchemyError:
                if not ignore:
                    raise


@contextmanager
def _engine(name: str, **url: str) -> Iterator[Engine]:
    raw = os.environ.get(f"UTIL_BBDD_TEST_{name}_URL")
    if not raw:
        pytest.skip(f"UTIL_BBDD_TEST_{name}_URL no definida")
    engine = create_engine(raw, isolation_level="AUTOCOMMIT")
    if url:
        engine = create_engine(engine.url.set(**url), isolation_level="AUTOCOMMIT")
    try:
        yield engine
    finally:
        engine.dispose()


# ── diario de constraints de otra base ─────────────────────────────────────────


@pytest.mark.parametrize(
    ("name", "schema", "disabled"),
    [
        ("POSTGRESQL", "public", "SELECT COUNT(*) FROM pg_trigger WHERE tgenabled = 'D'"),
        ("MSSQL", "dbo", "SELECT COUNT(*) FROM sys.foreign_keys WHERE is_disabled = 1"),
    ],
)
def test_journal_of_another_database_is_rejected(name: str, schema: str, disabled: str, tmp_path: Path) -> None:
    """Restaurar en otra base con las mismas tablas borraba el diario y dejaba la primera desactivada."""
    journal = tmp_path / "constraints_journal.json"

    def pending(engine: Engine) -> bool:
        with engine.connect() as conn:
            return bool(conn.exec_driver_sql(disabled).scalar_one())

    with _engine(name) as admin:
        try:
            _run(admin, f"CREATE DATABASE {S}_a", f"CREATE DATABASE {S}_b")
            with _engine(name, database=f"{S}_a") as first, _engine(name, database=f"{S}_b") as second:
                for engine in (first, second):
                    _run(
                        engine,
                        "CREATE TABLE p (id INT PRIMARY KEY)",
                        "CREATE TABLE h (id INT CONSTRAINT fk_h REFERENCES p (id))",
                    )
                ConstraintManager(create_engine(first.url), schema, journal_path=journal).disable_all(["p", "h"])
                assert pending(first)

                with pytest.raises(InvalidArgumentError) as caught:
                    restore_constraints(create_engine(second.url), journal)
                assert caught.value.code == "DUMP_JOURNAL_DATABASE_MISMATCH"
                assert caught.value.params["journal_server"] == caught.value.params["engine_server"] is not None
                assert journal.exists() and pending(first)

                assert {r.status for r in restore_constraints(create_engine(first.url), journal)} == {"enabled"}
                assert not journal.exists() and not pending(first)
        finally:
            _run(admin, f"DROP DATABASE {S}_a", f"DROP DATABASE {S}_b", ignore=True)


def test_postgresql_identity_without_permission_is_only_the_database() -> None:
    password = f"Aa1{secrets.token_hex(10)}"
    function = "pg_catalog.pg_control_system()"
    with _engine("POSTGRESQL") as admin:
        try:
            _run(admin, f"CREATE ROLE {S} LOGIN PASSWORD '{password}'")
            with _engine("POSTGRESQL", username=S, password=password) as reader, admin.connect() as own:
                with reader.connect() as conn:
                    assert facts.server_identity(conn) == facts.server_identity(own)
                _run(admin, f"REVOKE EXECUTE ON FUNCTION {function} FROM PUBLIC")
                with reader.connect() as conn:
                    assert facts.server_identity(conn) == (None, reader.url.database)
        finally:
            _run(admin, f"GRANT EXECUTE ON FUNCTION {function} TO PUBLIC", f"DROP ROLE {S}", ignore=True)


@pytest.mark.parametrize("name", ["ORACLE", "ORACLE11"])
def test_oracle_identity(name: str) -> None:
    with _engine(name) as engine, engine.connect() as conn:
        server, database = facts.server_identity(conn)
        assert server
        assert (database is None) is (name == "ORACLE11")


# ── clave foránea hacia una tabla que no se ve ──────────────────────────────────


def test_sqlserver_foreign_key_to_a_hidden_table_is_reported(caplog: pytest.LogCaptureFixture) -> None:
    password = f"Aa1!{secrets.token_hex(10)}"
    with _engine("MSSQL") as admin:
        try:
            _run(admin, f"CREATE SCHEMA {S}")
            _run(
                admin,
                f"CREATE TABLE {S}.p (id INT PRIMARY KEY)",
                f"CREATE TABLE {S}.q (id INT PRIMARY KEY)",
                f"CREATE TABLE {S}.h (a INT CONSTRAINT fk_a_{S} REFERENCES {S}.p (id), "
                f"b INT CONSTRAINT fk_b_{S} REFERENCES {S}.q (id))",
                f"CREATE LOGIN {S} WITH PASSWORD = '{password}'",
                f"CREATE USER {S} FOR LOGIN {S}",
                f"GRANT SELECT ON {S}.h TO {S}",
                f"GRANT SELECT ON {S}.p TO {S}",
            )
            with _engine("MSSQL", username=S, password=password) as reader, caplog.at_level(logging.WARNING):
                found = CatalogSource.from_engine(reader).snapshot(S, kinds={Kind.FOREIGN_KEYS}).all_foreign_keys()
                assert [fk.name for fk in found] == [f"fk_a_{S}"]
                assert f"h.fk_b_{S}" in caplog.text
                caplog.clear()
                ddl = CatalogSource.from_engine(reader).snapshot(S, kinds={Kind.TABLE_DDL}).table_ddl("h")
            assert ddl is not None and f"fk_a_{S}" in ddl.text and f"fk_b_{S}" not in ddl.text
            assert f"h.fk_b_{S}" in caplog.text
            assert len(CatalogSource.from_engine(admin).snapshot(S, kinds={Kind.FOREIGN_KEYS}).all_foreign_keys()) == 2
        finally:
            _run(admin, *(f"DROP TABLE {S}.{t}" for t in "hpq"), f"DROP SCHEMA {S}", ignore=True)
            _run(admin, f"DROP USER {S}", f"DROP LOGIN {S}", ignore=True)


# ── tablas hijas que no se ven al vaciar la referenciada ─────────────────────────


@pytest.mark.parametrize("name", ["MYSQL", "MARIADB"])
def test_the_plan_says_when_it_cannot_see_every_child(name: str, tmp_path: Path) -> None:
    """Con las FK desactivadas, el servidor deja vaciar ``p`` y las filas de ``h`` quedan huérfanas."""
    password = f"Aa1{secrets.token_hex(10)}"
    source = create_engine(f"sqlite:///{tmp_path / 'origen.db'}")
    _run(source, "CREATE TABLE p (id INTEGER PRIMARY KEY)")

    def codes(target: Engine) -> set[str]:
        config = DumpConfig(
            source_engine=source,
            target_engine=target,
            target_schema=S,
            tables=["p"],
            truncate_target=True,
            output_dir=tmp_path / "salida",
        )
        found = {w.code for w in DumpOrchestrator(config).plan().warnings}
        return {code for code in found if code.startswith("TRUNCATE_")}

    with _engine(name) as admin:
        try:
            _run(
                admin,
                f"CREATE DATABASE {S}",
                f"CREATE TABLE {S}.p (id INT PRIMARY KEY)",
                f"CREATE TABLE {S}.h (id INT, FOREIGN KEY (id) REFERENCES {S}.p (id))",
                f"CREATE USER {S}_all IDENTIFIED BY '{password}'",
                f"GRANT ALL ON {S}.* TO {S}_all",
                f"CREATE USER {S}_one IDENTIFIED BY '{password}'",
                f"GRANT SELECT, INSERT, DELETE, DROP ON {S}.p TO {S}_one",
                f"CREATE USER {S}_read IDENTIFIED BY '{password}'",
                f"GRANT SELECT ON {S}.* TO {S}_read",
                f"GRANT INSERT, DELETE, DROP ON {S}.p TO {S}_read",
            )
            for user, expected in (
                ("all", "TRUNCATE_OUTSIDE_CHILDREN"),
                ("read", "TRUNCATE_OUTSIDE_CHILDREN"),
                ("one", "TRUNCATE_CHILDREN_UNKNOWN"),
            ):
                with _engine(name, username=f"{S}_{user}", password=password, database=S) as target:
                    assert codes(target) == {expected}
        finally:
            _run(
                admin,
                f"DROP DATABASE {S}",
                f"DROP USER {S}_all",
                f"DROP USER {S}_one",
                f"DROP USER {S}_read",
                ignore=True,
            )


# ── hora actual por defecto en Oracle ───────────────────────────────────────────


@pytest.mark.parametrize(
    ("source_type", "digits", "target_type", "pattern"),
    [
        ("TIME", 0, "VARCHAR2(15)", r"\d\d:\d\d:\d\d"),
        ("TIME", 3, "VARCHAR2(15)", r"\d\d:\d\d:\d\d\.\d{3}"),
        ("TIME", 7, "VARCHAR2(15)", r"\d\d:\d\d:\d\d\.\d{6}"),
        ("TIME WITH TIME ZONE", 6, "VARCHAR2(21)", r"\d\d:\d\d:\d\d\.\d{6}[+-]\d\d:\d\d"),
        ("TIME", 7, "INTERVAL DAY TO SECOND", r"0 days, .*|0:\d\d:\d\d.*|\d+:\d\d:\d\d.*"),
    ],
)
@pytest.mark.parametrize("now", ["SYSDATE", "SYSTIMESTAMP", "SYS_EXTRACT_UTC(SYSTIMESTAMP)"])
def test_oracle_current_time_default_is_the_time(
    source_type: str, digits: int, target_type: str, pattern: str, now: str
) -> None:
    if now.startswith("SYS_EXTRACT") and "ZONE" in source_type:
        pytest.skip("la hora UTC no lleva zona")
    column = CanonicalColumn("C", "C", source_type, target_type, True, None, "", 1, fractional_precision=digits)
    with _engine("ORACLE") as engine:
        try:
            _run(engine, f"CREATE TABLE {S} (id NUMBER, c {target_type} DEFAULT {_time_of_day(column, now)})")
            _run(engine, f"INSERT INTO {S} (id) VALUES (1)")
            with engine.connect() as conn:
                value = conn.exec_driver_sql(f"SELECT c FROM {S}").scalar_one()
            assert re.fullmatch(pattern, str(value)), value
        finally:
            _run(engine, f"DROP TABLE {S} PURGE", ignore=True)


# ── precisión escrita en el tipo elegido ────────────────────────────────────────


def test_mysql_gets_the_written_precision() -> None:
    """``DATETIME(6)`` para ``TIMESTAMP WITH LOCAL TIME ZONE`` salía como ``DATETIME``, sin fracciones."""
    with _engine("ORACLE") as source, _engine("MYSQL") as target:
        try:
            _run(source, f"CREATE TABLE {S} (c TIMESTAMP(6) WITH LOCAL TIME ZONE)")
            planner = MigrationPlanner(
                source_engine="oracle",
                target_engine="mysql",
                type_overrides={"TIMESTAMP WITH LOCAL TIME ZONE": "DATETIME(6)"},
            )
            params = {
                "host": source.url.host,
                "port": source.url.port,
                "user": source.url.username,
                "password": source.url.password,
                "service_name": source.url.query["service_name"],
            }
            with SyncDatabaseManager("oracle", params, use_pool=False) as manager:
                only = TableFilter.from_patterns(include=[S.upper()])
                plan = planner.plan(manager, str(source.url.username).upper(), table_filter=only)
            [column] = [c for t in plan.tables for c in t.columns]
            _run(
                target,
                f"CREATE TABLE {S} (c {column.target_type})",
                f"INSERT INTO {S} VALUES ('2024-01-01 10:00:00.123456')",
            )
            with target.connect() as conn:
                assert conn.exec_driver_sql(f"SELECT c FROM {S}").scalar_one().microsecond == 123456
        finally:
            _run(source, f"DROP TABLE {S} PURGE", ignore=True)
            _run(target, f"DROP TABLE {S}", ignore=True)


# ── booleanos en CHAR(1) ────────────────────────────────────────────────────────


def test_postgresql_booleans_in_a_char_are_the_same_with_and_without_nulls() -> None:
    with _engine("POSTGRESQL") as engine:
        try:
            _run(engine, f"CREATE TABLE {S} (id INT PRIMARY KEY, v CHAR(1))")
            crud = BulkCrud(create_engine(engine.url))
            crud.bulk_insert_from_df(pd.DataFrame({"id": [1, 2], "v": [True, False]}), S, dry_run=False)
            crud.bulk_insert_from_df(pd.DataFrame({"id": [3, 4], "v": [True, None]}), S, dry_run=False)
            with engine.connect() as conn:
                rows = conn.exec_driver_sql(f"SELECT v FROM {S} ORDER BY id").scalars().all()
            assert rows == ["1", "0", "1", None]
        finally:
            _run(engine, f"DROP TABLE {S}", ignore=True)
