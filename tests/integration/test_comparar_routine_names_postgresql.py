"""PostgreSQL: el script de nivelación elimina solo las funciones que sobran, se llamen como se llamen (11.0.2)."""

from __future__ import annotations

import os

from collections.abc import Iterator
from pathlib import Path

import pytest

from sqlalchemy import Engine, create_engine, inspect, text

from util_bbdd.comparar import SchemaComparator
from util_bbdd.comparar.reporters import SqlDiffReporter

pytestmark = pytest.mark.integration

_SOURCE, _TARGET = "zz_names_a", "zz_names_b"
_HOSTILE = '"f(); DROP TABLE clientes; --"'
_KEPT = ("k(a integer)", '"k(a integer)"(b text)')
_EXTRA = (
    f"{_HOSTILE}()",
    f"{_HOSTILE}(a integer)",
    '"una(sola"(a integer)',
    '"con""comillas("(a integer)',
    '"con""comillas("(a text)',
    "k(a text)",
    '"k(a text)"(b "Tipo (raro)")',
    '"k(a text)"()',
)


@pytest.fixture
def engine() -> Iterator[Engine]:
    raw = os.environ.get("UTIL_BBDD_TEST_POSTGRESQL_URL")
    if not raw:
        pytest.skip("sin UTIL_BBDD_TEST_POSTGRESQL_URL")
    eng = create_engine(raw, isolation_level="AUTOCOMMIT")
    clean = [f"DROP SCHEMA IF EXISTS {s} CASCADE" for s in (_SOURCE, _TARGET)]
    with eng.connect() as conn:
        for statement in clean:
            conn.exec_driver_sql(statement)
        for schema, functions in ((_SOURCE, _KEPT), (_TARGET, _KEPT + _EXTRA)):
            conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
            conn.exec_driver_sql(f"SET search_path = {schema}")
            conn.exec_driver_sql("CREATE TABLE clientes (id integer)")
            conn.exec_driver_sql('CREATE DOMAIN "Tipo (raro)" AS integer')
            for function in functions:
                conn.exec_driver_sql(f"CREATE FUNCTION {function} RETURNS integer LANGUAGE sql AS 'SELECT 1'")
        conn.exec_driver_sql("RESET search_path")
    yield eng
    with eng.connect() as conn:
        for statement in clean:
            conn.exec_driver_sql(statement)
    eng.dispose()


def _functions(engine: Engine, schema: str) -> set[tuple[str, str]]:
    query = text(
        "SELECT proname, pg_get_function_identity_arguments(oid) FROM pg_proc WHERE pronamespace = to_regnamespace(:s)"
    )
    with engine.connect() as conn:
        return {(row[0], row[1]) for row in conn.execute(query, {"s": schema})}


def test_the_script_drops_only_the_extra_functions(engine: Engine, tmp_path: Path) -> None:
    source, target = inspect(engine), inspect(engine)
    diff = SchemaComparator().compare(
        source, target, source_schema=_SOURCE, target_schema=_TARGET, include_routines=True
    )
    assert len(diff.routine_diffs) == len(_EXTRA)
    script = SqlDiffReporter("postgresql").render(diff, tmp_path / "diff.sql").read_text(encoding="utf-8")
    with engine.connect() as conn:
        conn.exec_driver_sql(f"SET search_path = {_TARGET}")
        conn.exec_driver_sql(script)
        conn.exec_driver_sql("RESET search_path")
    assert _functions(engine, _TARGET) == _functions(engine, _SOURCE)
    assert inspect(engine).has_table("clientes", schema=_TARGET)
