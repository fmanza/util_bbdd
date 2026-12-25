"""META-1: lo que lee en SQL Server un usuario que solo tiene ``SELECT`` (sin ``VIEW DEFINITION``).

SQL Server dice que hay un DEFAULT, una columna calculada, un CHECK o un índice filtrado, pero no su texto. Antes se
perdían sin aviso o salían como ``None``. Requiere ``UTIL_BBDD_TEST_MSSQL_URL`` con un usuario que pueda crear logins;
crea y borra un schema y un login propios.
"""

from __future__ import annotations

import os
import secrets
import uuid

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from util_bbdd import AsyncDatabaseManager, BulkCrud, MigrationPlanner, SchemaComparator, SyncDatabaseManager
from util_bbdd.comparar import SchemaDiff
from util_bbdd.comparar.reporters import SqlDiffReporter
from util_bbdd.metadata.model import UNKNOWN_EXPRESSION, Kind, SchemaSnapshot
from util_bbdd.metadata.reflection import inspector_for, prefetch_table_metadata

ENV = "UTIL_BBDD_TEST_MSSQL_URL"
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.environ.get(ENV), reason=f"{ENV} no definida"),
]

KINDS = frozenset({Kind.TABLES, Kind.COLUMNS, Kind.CHECKS, Kind.INDEXES, Kind.TABLE_DDL})
SUFFIX = uuid.uuid4().hex[:8]
SCHEMA = f"zz_vd_{SUFFIX}"
LOGIN = f"zz_reader_{SUFFIX}"

SETUP = (
    f"CREATE SCHEMA {SCHEMA}",
    f"CREATE DEFAULT {SCHEMA}.d_bound AS 7",
    f"""CREATE TABLE {SCHEMA}.orders (
        id INT IDENTITY(5,5) CONSTRAINT pk_{SUFFIX} PRIMARY KEY,
        qty INT NOT NULL,
        price DECIMAL(10,2) NOT NULL CONSTRAINT df_{SUFFIX} DEFAULT 1.5,
        total AS (qty * price),
        fixed AS (qty * 2) PERSISTED NOT NULL,
        created DATETIME2 DEFAULT SYSDATETIME(),
        bound INT NOT NULL,
        plain INT,
        CONSTRAINT ck_{SUFFIX} CHECK (price > 0))""",
    f"""CREATE TABLE {SCHEMA}.places (
        id INT NOT NULL DEFAULT 3, place GEOGRAPHY, node HIERARCHYID, twice AS (id * 2))""",
    f"EXEC sp_bindefault '{SCHEMA}.d_bound', '{SCHEMA}.orders.bound'",
    f"CREATE INDEX ix_{SUFFIX} ON {SCHEMA}.orders (qty) WHERE qty > 10",
)
#: Copia sin DEFAULT, CHECK ni índice en ``orders``, y sin ``places``; con lo mismo pero de otro valor en ``same``
OTHER = f"zz_vo_{SUFFIX}"
SETUP += (
    f"CREATE TABLE {SCHEMA}.same (a INT DEFAULT 1 CHECK (a > 0), v AS (a + 1))",
    f"CREATE VIEW {SCHEMA}.v_orders AS SELECT id FROM {SCHEMA}.orders",
    f"CREATE TABLE {SCHEMA}.fresh (a INT DEFAULT 1)",
    f"CREATE TABLE {SCHEMA}.plain (a INT, place GEOGRAPHY)",
    f"CREATE SCHEMA {OTHER}",
    f"CREATE TABLE {OTHER}.orders (id INT IDENTITY(5,5) PRIMARY KEY, qty INT NOT NULL, price DECIMAL(10,2) NOT NULL)",
    f"CREATE TABLE {OTHER}.same (a INT DEFAULT 2 CHECK (a > 9), v AS (a + 1))",
)
TEARDOWN = (
    f"DROP VIEW IF EXISTS {SCHEMA}.v_orders",
    f"DROP TABLE IF EXISTS {SCHEMA}.same, {SCHEMA}.fresh, {SCHEMA}.plain, {OTHER}.orders, {OTHER}.same",
    f"DROP SCHEMA IF EXISTS {OTHER}",
    f"DROP TABLE IF EXISTS {SCHEMA}.orders, {SCHEMA}.places",
    f"DROP DEFAULT IF EXISTS {SCHEMA}.d_bound",
    f"DROP SCHEMA IF EXISTS {SCHEMA}",
    f"DROP USER IF EXISTS {LOGIN}",
    f"IF SUSER_ID('{LOGIN}') IS NOT NULL DROP LOGIN {LOGIN}",
)


@pytest.fixture(scope="module")
def params() -> Iterator[dict[str, dict[str, Any]]]:
    """Parámetros del administrador y del usuario que solo lee."""
    url = make_url(os.environ[ENV])
    password = f"Aa1!{secrets.token_hex(12)}"
    admin = {
        "host": url.host,
        "port": url.port,
        "user": url.username,
        "password": url.password,
        "database": url.database,
        "schema": SCHEMA,
    }
    engine = create_engine(url, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as conn:
            for statement in (
                *SETUP,
                f"CREATE LOGIN {LOGIN} WITH PASSWORD = '{password}'",
                f"CREATE USER {LOGIN} FOR LOGIN {LOGIN}",
                f"GRANT SELECT ON SCHEMA::{SCHEMA} TO {LOGIN}",
                f"GRANT SELECT ON SCHEMA::{OTHER} TO {LOGIN}",
                f"GRANT INSERT ON SCHEMA::{SCHEMA} TO {LOGIN}",
            ):
                conn.exec_driver_sql(statement)
        yield {"admin": admin, "reader": {**admin, "user": LOGIN, "password": password}}
    finally:
        with engine.connect() as conn:
            # Un login con una sesión que aún se está cerrando no se puede borrar
            sessions = conn.exec_driver_sql(f"SELECT session_id FROM sys.dm_exec_sessions WHERE login_name = '{LOGIN}'")
            for statement in (*(f"KILL {row[0]}" for row in sessions.all()), *TEARDOWN):
                conn.exec_driver_sql(statement)
        engine.dispose()


def _expressions(snapshot: SchemaSnapshot) -> dict[str, str | None]:
    """``{objeto: expresión}`` de lo que tiene una."""
    found: dict[str, str | None] = {}
    for column in snapshot.columns("orders"):
        found |= {f"{column.name}.{k}": v for k in ("default", "generated") if (v := getattr(column, k))}
    (check,) = snapshot.checks("orders")
    (predicate,) = [index.predicate for index in snapshot.indexes("orders") if index.predicate]
    return {**found, "check": check.expression, "filter": predicate}


UNREAD = dict.fromkeys(
    ("price.default", "total.generated", "fixed.generated", "created.default", "bound.default", "check", "filter"),
    UNKNOWN_EXPRESSION,
)


def test_admin_reads_every_expression_but_the_bound_default(params: dict[str, dict[str, Any]]) -> None:
    with SyncDatabaseManager("sqlserver", params["admin"], use_pool=False) as manager:
        snapshot = manager.get_schema_metadata(kinds=KINDS)
        ddl = manager.get_ddl("orders")

    assert _expressions(snapshot) == {
        "price.default": "((1.5))",
        "total.generated": "([qty]*[price])",
        "fixed.generated": "([qty]*(2))",
        "created.default": "(sysdatetime())",
        "bound.default": UNKNOWN_EXPRESSION,  # no está en sys.default_constraints: antes se perdía sin aviso
        "check": "([price]>(0))",
        "filter": "([qty]>(10))",
    }
    assert ddl.count(UNKNOWN_EXPRESSION) == 1
    assert f"CONSTRAINT [df_{SUFFIX}] DEFAULT ((1.5)) NOT NULL" in ddl
    assert "[fixed] AS ([qty]*(2)) PERSISTED NOT NULL" in ddl
    assert [c.base_type for c in snapshot.columns("places")] == ["int", "geography", "hierarchyid", "int"]


def test_reader_sees_that_there_is_an_expression(params: dict[str, dict[str, Any]]) -> None:
    with SyncDatabaseManager("sqlserver", params["reader"], use_pool=False) as manager:
        snapshot = manager.get_schema_metadata(kinds=KINDS)
        ddl = manager.get_ddl("orders")

    assert _expressions(snapshot) == UNREAD
    assert "None" not in ddl
    assert f"[total] AS {UNKNOWN_EXPRESSION}" in ddl
    assert f"CONSTRAINT [ck_{SUFFIX}] CHECK {UNKNOWN_EXPRESSION}" in ddl
    assert f"([qty]) WHERE {UNKNOWN_EXPRESSION};" in ddl


@pytest.mark.asyncio
async def test_async_reader_sees_the_same(params: dict[str, dict[str, Any]]) -> None:
    async with AsyncDatabaseManager("sqlserver", params["reader"]) as manager:
        assert _expressions(await manager.get_schema_metadata(kinds=KINDS)) == UNREAD


def test_reflection_for_comparar_has_the_same_marks(params: dict[str, dict[str, Any]]) -> None:
    with SyncDatabaseManager("sqlserver", params["reader"], use_pool=False) as manager:
        inspector = inspector_for(manager.get_sqlalchemy_engine())
        table = prefetch_table_metadata(inspector, SCHEMA, ["orders"], kinds=("columns", "indexes"))

    columns: dict[str, Any] = {column["name"]: column for column in table.get("columns", "orders")}
    assert {name for name, c in columns.items() if c["default"] == UNKNOWN_EXPRESSION} == {"price", "created", "bound"}
    assert {name: c["computed"] for name, c in columns.items() if "computed" in c} == {
        "total": {"sqltext": UNKNOWN_EXPRESSION, "persisted": False},
        "fixed": {"sqltext": UNKNOWN_EXPRESSION, "persisted": True},
    }
    (index,) = table.get("indexes", "orders")
    assert index["dialect_options"]["mssql_where"] == UNKNOWN_EXPRESSION


def _compare(
    source: dict[str, Any], target: dict[str, Any], schemas: tuple[str, str], script: Path | None = None
) -> SchemaDiff:
    with (
        SyncDatabaseManager("sqlserver", source, use_pool=False) as left,
        SyncDatabaseManager("sqlserver", target, use_pool=False) as right,
    ):
        inspectors = [inspector_for(manager.get_sqlalchemy_engine()) for manager in (left, right)]
        diff = SchemaComparator().compare(*inspectors, source_schema=schemas[0], target_schema=schemas[1])
        if script is not None:
            SqlDiffReporter("sqlserver", inspectors[0], schemas[0]).render(diff, script)
    return diff


@pytest.mark.parametrize("roles", [("reader", "admin"), ("admin", "reader"), ("reader", "reader")])
def test_same_schema_read_with_and_without_permission_has_no_differences(
    params: dict[str, dict[str, Any]], roles: tuple[str, str]
) -> None:
    diff = _compare(params[roles[0]], params[roles[1]], (SCHEMA, SCHEMA))

    assert not diff.has_differences
    assert {n.code for n in diff.not_compared} == {"DEFINITION_UNAVAILABLE"}
    noted = {n.object_name for n in diff.not_compared if not n.object_name.startswith("same.CK__")}
    orders = {
        f"orders.{name}" for name in ("price", "total", "fixed", "created", "bound", f"ck_{SUFFIX}", f"ix_{SUFFIX}")
    }
    assert noted == orders | {"same.a", "same.v", "fresh.a", "v_orders", "places.id", "places.twice"}
    assert len(diff.not_compared) == len(noted) + 1  # y el CHECK sin nombre


def test_script_never_runs_what_the_reader_could_not_read(params: dict[str, dict[str, Any]], tmp_path: Path) -> None:
    script = tmp_path / "diff.sql"
    diff = _compare(params["reader"], params["reader"], (SCHEMA, OTHER), script)

    text = script.read_text(encoding="utf-8")
    executable = [line for line in text.splitlines() if line and not line.startswith("--")]
    assert not any(UNKNOWN_EXPRESSION in line for line in executable)
    assert "-- CREATE TABLE fresh (" in text
    assert "-- CREATE TABLE places (" in text  # con ``geography`` tampoco se pierden sus DEFAULT
    assert "CREATE TABLE plain (" in executable
    assert [t.table_name for t in diff.table_diffs if t.table_name == "same"] == []  # no se sabe si cambia


def test_migration_read_by_the_reader_warns(params: dict[str, dict[str, Any]]) -> None:
    with SyncDatabaseManager("sqlserver", params["reader"], use_pool=False) as manager:
        plan = MigrationPlanner("sqlserver", "postgresql").plan(manager, SCHEMA)

    assert {
        "CHECK_SKIPPED",
        "DEFAULT_EXPRESSION_SKIPPED",
        "GENERATED_COLUMN_FLATTENED",
        "INDEX_PREDICATE_LOST",
    } <= {w.code for w in plan.warnings}
    executable = [line for line in plan.emit_ddl().splitlines() if not line.lstrip().startswith("--")]
    assert UNKNOWN_EXPRESSION not in "\n".join(executable)


@pytest.mark.parametrize("user", ["admin", "reader"])
def test_bulk_knows_which_columns_the_database_fills(params: dict[str, dict[str, Any]], user: str) -> None:
    """10.5.0: ``preview`` pedía las columnas con DEFAULT, y el INSERT enviaba las calculadas (error 271)."""
    url = make_url(os.environ[ENV]).set(username=params[user]["user"], password=params[user]["password"])
    engine = create_engine(url)
    crud = BulkCrud(engine)
    try:
        columns = crud.reflect_table(f"{SCHEMA}.orders").columns
        assert {c.name for c in columns if c.computed is not None} == {"total", "fixed"}
        assert {c.name for c in columns if c.server_default is not None and c.computed is None and not c.identity} == {
            "price",
            "created",
            "bound",
        }
        assert columns["fixed"].computed is not None
        assert columns["fixed"].computed.persisted

        assert crud.preview(pd.DataFrame({"qty": [1]}), f"{SCHEMA}.orders", operation="insert").ok
        crud.bulk_insert_from_df(pd.DataFrame({"qty": [4], "total": [0], "fixed": [0]}), f"{SCHEMA}.orders")
        with engine.begin() as conn:
            row = conn.execute(text(f"SELECT price, total, fixed, bound FROM {SCHEMA}.orders WHERE qty = 4")).one()
        assert tuple(map(float, row)) == (1.5, 6.0, 8.0, 7.0)
    finally:
        engine.dispose()
        with create_engine(os.environ[ENV]).begin() as conn:  # el lector no puede borrar
            conn.execute(text(f"DELETE FROM {SCHEMA}.orders"))
