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
from typing import Any

import pytest

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from util_bbdd import AsyncDatabaseManager, MigrationPlanner, SyncDatabaseManager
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
    f"CREATE TABLE {SCHEMA}.places (id INT NOT NULL, place GEOGRAPHY, node HIERARCHYID)",
    f"EXEC sp_bindefault '{SCHEMA}.d_bound', '{SCHEMA}.orders.bound'",
    f"CREATE INDEX ix_{SUFFIX} ON {SCHEMA}.orders (qty) WHERE qty > 10",
)
TEARDOWN = (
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
    assert [c.base_type for c in snapshot.columns("places")] == ["int", "geography", "hierarchyid"]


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
