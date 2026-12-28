"""Reactivación de constraints y nombres poco comunes del volcado, en motores reales (11.2.0).

Requiere ``UTIL_BBDD_TEST_<MOTOR>_URL``; cada motor se salta sin la suya.
"""

from __future__ import annotations

import os

from collections.abc import Iterator
from pathlib import Path

import pandas as pd
import pytest

from sqlalchemy import Engine, create_engine

from util_bbdd.bulk import BulkCrud
from util_bbdd.dump import ConstraintManager, DumpConfig, DumpOrchestrator, restore_constraints

pytestmark = pytest.mark.integration

MOTORS = ("POSTGRESQL", "MYSQL", "MARIADB", "MSSQL", "ORACLE")


def _engine(motor: str) -> Engine:
    url = os.environ.get(f"UTIL_BBDD_TEST_{motor}_URL")
    if not url:
        pytest.skip(f"sin UTIL_BBDD_TEST_{motor}_URL")
    return create_engine(url)


def _run(engine: Engine, *statements: str) -> None:
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        for statement in statements:
            conn.exec_driver_sql(statement)


@pytest.fixture
def oracle() -> Iterator[Engine]:
    engine = _engine("ORACLE")
    _run(
        engine,
        "CREATE TABLE zz_co_p (id NUMBER PRIMARY KEY, k NUMBER CONSTRAINT zz_co_u UNIQUE)",
        "CREATE TABLE zz_co_h (id NUMBER CONSTRAINT zz_co_f REFERENCES zz_co_p (k))",
    )
    yield engine
    _run(engine, "DROP TABLE zz_co_h PURGE", "DROP TABLE zz_co_p PURGE")
    engine.dispose()


@pytest.mark.parametrize("order", [["zz_co_h", "zz_co_p"], ["zz_co_p", "zz_co_h"]], ids=["hija-antes", "padre-antes"])
@pytest.mark.parametrize("restored", [False, True], ids=["volcado", "diario"])
def test_oracle_foreign_key_is_enabled_after_the_unique_it_uses(
    oracle: Engine, tmp_path: Path, order: list[str], restored: bool
) -> None:
    journal = tmp_path / "constraints_journal.json"
    manager = ConstraintManager(oracle, None, journal_path=journal)
    manager.disable_all(order)

    results = restore_constraints(oracle, journal) if restored else manager.enable_all()

    assert {r.status for r in results} == {"enabled"}
    assert not journal.exists()
    with oracle.connect() as conn:
        states = conn.exec_driver_sql(
            "SELECT status, validated FROM user_constraints WHERE constraint_name IN ('ZZ_CO_F', 'ZZ_CO_U')"
        ).all()
    assert [tuple(s) for s in states] == [("ENABLED", "VALIDATED")] * 2


def test_sqlserver_one_broken_foreign_key_does_not_leave_the_rest_disabled(tmp_path: Path) -> None:
    engine = _engine("MSSQL")
    _run(
        engine,
        "CREATE TABLE zz_co_p (id INT PRIMARY KEY)",
        "CREATE TABLE zz_co_h (id INT CONSTRAINT zz_co_f1 REFERENCES zz_co_p(id), "
        "b INT CONSTRAINT zz_co_f2 REFERENCES zz_co_p(id), n INT CONSTRAINT zz_co_ck CHECK (n > 0))",
        "INSERT zz_co_p VALUES (1)",
    )
    journal = tmp_path / "constraints_journal.json"
    try:
        manager = ConstraintManager(engine, "dbo", journal_path=journal)
        manager.disable_all(["zz_co_p", "zz_co_h"])
        _run(engine, "INSERT zz_co_h VALUES (99, 1, 1)")

        status = {(r.table_name, r.constraint_name): r.status for r in manager.enable_all()}

        assert status == {
            ("zz_co_p", "ALL"): "enabled",
            ("zz_co_h", "zz_co_f1"): "failed",
            ("zz_co_h", "zz_co_f2"): "enabled",
            ("zz_co_h", "zz_co_ck"): "enabled",
        }
        with engine.connect() as conn:
            disabled = conn.exec_driver_sql(
                "SELECT name FROM sys.foreign_keys WHERE is_disabled = 1 AND name LIKE 'zz_co_%' "
                "UNION ALL SELECT name FROM sys.check_constraints WHERE is_disabled = 1 AND name = 'zz_co_ck'"
            ).scalars()
            assert list(disabled) == ["zz_co_f1"]
        # Con los datos corregidos, el diario acaba el trabajo
        assert journal.exists()
        _run(engine, "UPDATE zz_co_h SET id = 1")
        assert {r.status for r in restore_constraints(engine, journal)} == {"enabled"}
        assert not journal.exists()
    finally:
        _run(engine, "DROP TABLE zz_co_h", "DROP TABLE zz_co_p")
        engine.dispose()


@pytest.mark.parametrize("motor", MOTORS)
def test_a_key_name_with_a_colon_is_updated_counted_and_deleted(motor: str) -> None:
    engine = _engine(motor)
    left, right = ("`", "`") if motor in ("MYSQL", "MARIADB") else ("[", "]") if motor == "MSSQL" else ('"', '"')
    a, b, v = (f"{left}{name}{right}" for name in ("a :x", "b :y", "v :z"))
    _run(engine, f"CREATE TABLE zz_co_uno ({a} INT PRIMARY KEY, {v} INT)")
    _run(engine, f"CREATE TABLE zz_co_dos ({a} INT, {b} INT, {v} INT, PRIMARY KEY ({a}, {b}))")
    one = pd.DataFrame({"a :x": range(1, 6), "v :z": range(5)})
    two = pd.DataFrame({"a :x": range(1, 6), "b :y": range(1, 6), "v :z": range(5)})
    try:
        crud = BulkCrud(engine)
        for table, df, keys in (("zz_co_uno", one, ["a :x"]), ("zz_co_dos", two, ["a :x", "b :y"])):
            crud.bulk_insert_from_df(df, table)
            crud.bulk_update_from_df(df.assign(**{"v :z": 7}), table)
            crud.bulk_delete_from_df(df[keys].head(3), table)
            with engine.connect() as conn:
                rows = [tuple(r) for r in conn.exec_driver_sql(f"SELECT * FROM {table} ORDER BY 1")]
            assert rows == [(*[n] * len(keys), 7) for n in (4, 5)]
    finally:
        _run(engine, "DROP TABLE zz_co_uno", "DROP TABLE zz_co_dos")
        engine.dispose()


@pytest.mark.parametrize("motor", MOTORS)
def test_a_column_name_with_a_colon_is_dumped(motor: str, tmp_path: Path) -> None:
    source, target = create_engine(f"sqlite:///{tmp_path / 'o.db'}"), _engine(motor)
    name = "`imp :eur`" if motor in ("MYSQL", "MARIADB") else '"imp :eur"'
    _run(
        source,
        f"CREATE TABLE zz_co_dos (id INTEGER PRIMARY KEY, {name} INTEGER)",
        "INSERT INTO zz_co_dos VALUES (1, 5)",
    )
    _run(target, f"CREATE TABLE zz_co_dos (id INT PRIMARY KEY, {name} INT)", "INSERT INTO zz_co_dos VALUES (9, 9)")
    try:
        out = DumpConfig(source, target, tables=["zz_co_dos"], truncate_target=True, output_dir=tmp_path)
        result = DumpOrchestrator(out).run()
        assert [(r.status, r.error_msg) for r in result.table_results] == [("success", "")]
        _run(source, "DELETE FROM zz_co_dos")
        back = DumpConfig(target, source, tables=["zz_co_dos"], output_dir=tmp_path)
        assert [(r.status, r.error_msg) for r in DumpOrchestrator(back).run().table_results] == [("success", "")]
        with source.connect() as conn:
            assert [tuple(r) for r in conn.exec_driver_sql("SELECT * FROM zz_co_dos")] == [(1, 5)]
    finally:
        _run(target, "DROP TABLE zz_co_dos")
        target.dispose()
        source.dispose()


def test_postgresql_identity_always_with_a_column_name_with_spaces() -> None:
    """Sin COPY (psycopg2), ``OVERRIDING SYSTEM VALUE`` va en un ``INSERT`` con parámetros."""
    pytest.importorskip("psycopg2")
    url = _engine("POSTGRESQL").url.set(drivername="postgresql+psycopg2")
    engine = create_engine(url)
    _run(engine, 'CREATE TABLE zz_co_id (id INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, "mi col" TEXT, "a:b" INT)')
    try:
        df = pd.DataFrame({"id": [7, 8], "mi col": ["x", "y"], "a:b": [1, 2]})
        BulkCrud(engine).bulk_insert_from_df(df, "zz_co_id", override_identity=True)
        with engine.connect() as conn:
            rows = conn.exec_driver_sql("SELECT * FROM zz_co_id ORDER BY 1").all()
        assert [tuple(r) for r in rows] == [(7, "x", 1), (8, "y", 2)]
    finally:
        _run(engine, "DROP TABLE zz_co_id")
        engine.dispose()
