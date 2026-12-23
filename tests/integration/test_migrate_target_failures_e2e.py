"""Fallos al aplicar un ``MigrationPlan`` en los cinco motores reales (10.0.0).

El plan imita el caso que originó el trabajo: dos claves foráneas a una tabla de **otro esquema** del origen, que el
plan no crea. El origen es un catálogo en memoria, así que cada prueba solo escribe en el destino.

Se salta el motor cuya URL falte (``UTIL_BBDD_TEST_{POSTGRESQL,MYSQL,MARIADB,MSSQL,ORACLE}_URL``). Crea y borra las
bases o schemas ``zz_util_bbdd_migd*`` y, en Oracle, objetos ``ZZMIGD_*`` en el schema del usuario.
"""

from __future__ import annotations

import os

from collections.abc import Iterator
from typing import Any

import pytest

from sqlalchemy import create_engine
from sqlalchemy.engine import URL, Engine, make_url

from util_bbdd import SyncDatabaseManager
from util_bbdd.exceptions import MigrationStatementError
from util_bbdd.metadata.model import (
    ColumnMeta,
    ForeignKeyMeta,
    IndexMeta,
    Kind,
    PrimaryKeyMeta,
    SchemaSnapshot,
    TableMeta,
)
from util_bbdd.migrate import MigrationPlan, MigrationPlanner

URL_ENV = {
    "mysql": "UTIL_BBDD_TEST_MYSQL_URL",
    "mariadb": "UTIL_BBDD_TEST_MARIADB_URL",
    "postgresql": "UTIL_BBDD_TEST_POSTGRESQL_URL",
    "sqlserver": "UTIL_BBDD_TEST_MSSQL_URL",
    "oracle": "UTIL_BBDD_TEST_ORACLE_URL",
}
ENGINES = list(URL_ENV)
DST = "zz_util_bbdd_migd"
EXTERNAL = "ZZMIGD_CORE_APLICACION"

pytestmark = pytest.mark.integration


class MemorySource:
    """``MetadataSource`` de un origen que no existe: los objetos dados, para cualquier schema."""

    def __init__(self, engine: str, objects: list[Any]) -> None:
        kinds = {
            TableMeta: Kind.TABLES,
            ColumnMeta: Kind.COLUMNS,
            PrimaryKeyMeta: Kind.PRIMARY_KEYS,
            ForeignKeyMeta: Kind.FOREIGN_KEYS,
            IndexMeta: Kind.INDEXES,
        }
        self.engine = engine
        self.data: dict[Kind, list[Any]] = {}
        for item in objects:
            self.data.setdefault(kinds[type(item)], []).append(item)

    def snapshot(self, schema: str | None = None, *, kinds: Any = (), tables: Any = None) -> SchemaSnapshot:
        return SchemaSnapshot(self.engine, schema or "", {kind: tuple(self.data.get(kind, ())) for kind in kinds})

    def invalidate(self, schema: str | None = None, *, kinds: Any = None) -> None:
        """Sin caché: no hay nada que descartar."""


def source_objects(source: str) -> list[Any]:
    """Dos tablas con una clave a otro esquema cada una, un ciclo entre ellas, un índice y una tabla suelta."""
    integer = ("NUMBER(9)", "NUMBER") if source == "oracle" else ("int(11)", "int")
    string = ("VARCHAR2(30)", "VARCHAR2") if source == "oracle" else ("varchar(30)", "varchar")
    survey, publication, other = "ZZMIGD_SURVEY", "ZZMIGD_PUBLI", "ZZMIGD_OTHER"
    objects: list[Any] = []
    for name in (survey, publication):
        objects += [
            TableMeta(name),
            ColumnMeta(name, "ID", 1, *integer, nullable=False, precision=9, scale=0),
            ColumnMeta(name, "APP_ID", 2, *integer, nullable=True, precision=9, scale=0),
            ColumnMeta(name, "PEER_ID", 3, *integer, nullable=True, precision=9, scale=0),
            ColumnMeta(name, "NAME", 4, *string, nullable=True, length=30),
            PrimaryKeyMeta(name, f"PK_{name}", ("ID",)),
            ForeignKeyMeta(name, f"{name}_CORE_FK", ("APP_ID",), "CORE", EXTERNAL, ("ID",)),
            IndexMeta(name, f"{name}_NAME_IX", ("NAME",), unique=False),
        ]
    objects += [
        ForeignKeyMeta(survey, f"{survey}_PEER_FK", ("PEER_ID",), "APP", publication, ("ID",)),
        ForeignKeyMeta(publication, f"{publication}_PEER_FK", ("PEER_ID",), "APP", survey, ("ID",)),
        TableMeta(other),
        ColumnMeta(other, "ID", 1, *integer, nullable=False, precision=9, scale=0),
        PrimaryKeyMeta(other, f"PK_{other}", ("ID",)),
    ]
    return objects


def build_plan(target: str, objects: list[Any] | None = None, **options: Any) -> MigrationPlan:
    """Plan hacia ``target`` desde Oracle (o desde MariaDB si el destino es Oracle)."""
    source = "mariadb" if target == "oracle" else "oracle"
    planner = MigrationPlanner(source_engine=source, target_engine=target, **options)
    return planner.plan(MemorySource(source, objects if objects is not None else source_objects(source)), "APP")


def base_url(engine_name: str) -> URL:
    return make_url(os.environ[URL_ENV[engine_name]])


def raw_engine(engine_name: str, namespace: str | None) -> Engine:
    """Engine en autocommit: en ``namespace`` o, con ``None``, en la base de la URL (``master`` en SQL Server)."""
    url = base_url(engine_name)
    kwargs: dict[str, Any] = {"isolation_level": "AUTOCOMMIT"}
    if engine_name == "postgresql" and namespace:
        kwargs["connect_args"] = {"options": f"-c search_path={namespace}"}
    elif engine_name in ("mysql", "mariadb", "sqlserver"):
        url = url.set(database=namespace or ("master" if engine_name == "sqlserver" else url.database))
    return create_engine(url, **kwargs)


def run_sql(engine_name: str, namespace: str | None, *statements: str) -> list[tuple[Any, ...]]:
    """Ejecuta ``statements`` y devuelve las filas de la última, si las tiene."""
    engine = raw_engine(engine_name, namespace)
    rows: list[tuple[Any, ...]] = []
    try:
        with engine.connect() as connection:
            for statement in statements:
                result = connection.exec_driver_sql(statement)
                rows = [tuple(row) for row in result.fetchall()] if result.returns_rows else []
    finally:
        engine.dispose()
    return rows


def drop_namespace(engine_name: str, namespace: str = DST) -> None:
    if engine_name in ("mysql", "mariadb"):
        run_sql(engine_name, None, f"DROP DATABASE IF EXISTS `{namespace}`")
    elif engine_name == "postgresql":
        run_sql(engine_name, None, f'DROP SCHEMA IF EXISTS "{namespace}" CASCADE')
    elif engine_name == "sqlserver":
        run_sql(
            engine_name,
            None,
            f"IF DB_ID('{namespace}') IS NOT NULL BEGIN ALTER DATABASE [{namespace}] SET SINGLE_USER WITH ROLLBACK "
            f"IMMEDIATE; DROP DATABASE [{namespace}]; END",
        )
    else:
        run_sql(
            engine_name,
            None,
            "BEGIN FOR o IN (SELECT object_name, object_type FROM user_objects WHERE object_name LIKE 'ZZMIGD%' "
            "AND object_type IN ('VIEW', 'TABLE', 'SEQUENCE', 'SYNONYM') ORDER BY DECODE(object_type, 'VIEW', 0, 1)) "
            "LOOP EXECUTE IMMEDIATE 'DROP ' || o.object_type || ' \"' || o.object_name || '\"' || "
            "CASE o.object_type WHEN 'TABLE' THEN ' CASCADE CONSTRAINTS PURGE' END; END LOOP; END;",
        )


def create_namespace(engine_name: str, namespace: str = DST, options: str = "") -> None:
    drop_namespace(engine_name, namespace)
    if engine_name in ("mysql", "mariadb"):
        run_sql(engine_name, None, f"CREATE DATABASE `{namespace}` {options}")
    elif engine_name == "postgresql":
        run_sql(engine_name, None, f'CREATE SCHEMA "{namespace}"')
    elif engine_name == "sqlserver":
        run_sql(engine_name, None, f"CREATE DATABASE [{namespace}] {options}")


def manager_for(engine_name: str, namespace: str = DST) -> SyncDatabaseManager:
    url = base_url(engine_name)
    params: dict[str, Any] = {"host": url.host, "port": url.port, "user": url.username, "password": url.password}
    if engine_name == "oracle":
        params["service_name"] = url.query.get("service_name")
    else:
        params["database"] = url.database if engine_name == "postgresql" else namespace
    return SyncDatabaseManager(engine_name, params, use_pool=False)


def quoted(engine_name: str, name: str) -> str:
    """``name`` como lo escribe el plan en ``engine_name``."""
    if engine_name in ("mysql", "mariadb"):
        return f"`{name}`"
    return f"[{name}]" if engine_name == "sqlserver" else f'"{name}"'


def external_table(engine_name: str, column_type: str | None = None, column: str = "ID", table: str = EXTERNAL) -> str:
    """``CREATE TABLE`` de la tabla del otro esquema, con el tipo que el plan da a la columna que la referencia."""
    kind = column_type or {"oracle": "NUMBER(10)", "sqlserver": "INT", "postgresql": "INTEGER"}.get(engine_name, "INT")
    return f"CREATE TABLE {quoted(engine_name, table)} ({quoted(engine_name, column)} {kind} NOT NULL PRIMARY KEY)"


@pytest.fixture(params=ENGINES)
def target(request: pytest.FixtureRequest) -> Iterator[str]:
    """Motor destino con un espacio de nombres vacío propio."""
    engine_name: str = request.param
    if not os.environ.get(URL_ENV[engine_name]):
        pytest.skip(f"{URL_ENV[engine_name]} no definida")
    create_namespace(engine_name)
    try:
        yield engine_name
    finally:
        drop_namespace(engine_name)


@pytest.fixture
def plan(target: str) -> MigrationPlan:
    return build_plan(target, **({"pg_schema": DST} if target == "postgresql" else {}))


@pytest.fixture
def manager(target: str) -> Iterator[SyncDatabaseManager]:
    opened = manager_for(target)
    try:
        yield opened
    finally:
        opened.close()


# ─── F0: el caso de partida ──────────────────────────────────────────────────


def test_check_target_names_the_tables_the_plan_does_not_create(
    target: str, plan: MigrationPlan, manager: SyncDatabaseManager
) -> None:
    check = plan.check_target(manager, validate_objects=True)

    assert not check.ok
    assert [(m.table, m.ref_schema, m.ref_table, m.reason) for m in check.missing_references] == [
        ("ZZMIGD_SURVEY", "CORE", EXTERNAL, "table"),
        ("ZZMIGD_PUBLI", "CORE", EXTERNAL, "table"),
    ]
    assert check.objects == ()  # ya no salen además como objeto rechazado


def test_the_plan_applies_without_the_missing_keys(
    target: str, plan: MigrationPlan, manager: SyncDatabaseManager
) -> None:
    result = plan.execute(manager, skip_missing_references=True)

    assert result.ok
    assert len(result.skipped) == 2
    assert result.applied == result.total - 2


def test_execute_stops_at_the_first_external_key(
    target: str, plan: MigrationPlan, manager: SyncDatabaseManager
) -> None:
    with pytest.raises(MigrationStatementError) as raised:
        plan.execute(manager)

    error = raised.value
    assert "ZZMIGD_SURVEY_CORE_FK" in error.statement
    assert error.position == error.total - 1  # la otra clave externa queda sin enviar
    assert error.result.applied == error.position - 1


# ─── F1 y F2: causa, omisión y continuación ──────────────────────────────────


def tables_of(engine_name: str, namespace: str = DST) -> set[str]:
    """Tablas y vistas de la prueba que hay en el destino."""
    catalog = {
        "postgresql": f"SELECT table_name FROM information_schema.tables WHERE table_schema = '{namespace}'",
        "oracle": "SELECT object_name FROM user_objects WHERE object_type IN ('TABLE', 'VIEW', 'SEQUENCE') "
        "AND object_name LIKE 'ZZMIGD%'",
        "sqlserver": "SELECT table_name FROM information_schema.tables",
    }.get(engine_name, f"SELECT table_name FROM information_schema.tables WHERE table_schema = '{namespace}'")
    return {str(row[0]) for row in run_sql(engine_name, namespace, catalog)}


def test_the_pending_script_runs_once_the_table_exists(
    target: str, plan: MigrationPlan, manager: SyncDatabaseManager
) -> None:
    result = plan.execute(manager, skip_missing_references=True)
    run_sql(target, DST, external_table(target))
    assert plan.check_target(manager).missing_references == ()  # ya están las dos: tabla y columna
    statements = [s for s in result.pending_sql.split(";\n") if s.strip()]

    run_sql(target, None if target == "postgresql" else DST, *statements)

    again = plan.execute(manager, stop_on_error=False)
    # todo existía ya, también las claves pendientes; en PostgreSQL la primera sentencia es SET search_path
    assert again.applied_positions == ((1,) if target == "postgresql" else ())


def test_the_error_says_what_is_missing(target: str, plan: MigrationPlan, manager: SyncDatabaseManager) -> None:
    result = plan.execute(manager, stop_on_error=False)

    first, second = result.failures
    assert (first.caused_by, second.caused_by) == (None, None)  # cada clave falla por la misma tabla de fuera
    if target == "mariadb":
        assert "errno: 150" in first.message
        assert first.detail is not None
        assert "not found" in first.detail
        assert EXTERNAL in first.detail
    else:
        assert first.detail is None
    if target == "mysql":
        assert "Failed to open the referenced table" in first.message
    assert result.applied == result.total - 2


def test_a_wrong_column_is_named_in_every_engine(
    target: str, plan: MigrationPlan, manager: SyncDatabaseManager
) -> None:
    run_sql(target, DST, external_table(target, column="CODIGO"))
    check = plan.check_target(manager, validate_objects=True)
    assert [m.reason for m in check.missing_references] == ["column", "column"]
    assert check.objects == ()


def test_the_type_is_compared_where_the_engine_demands_it(
    target: str, plan: MigrationPlan, manager: SyncDatabaseManager
) -> None:
    wider = {"oracle": "NUMBER(18)"}.get(target, "BIGINT")
    run_sql(target, DST, external_table(target, wider))
    reasons = [m.reason for m in plan.check_target(manager).missing_references]
    result = plan.execute(manager, stop_on_error=False)
    if target in ("mysql", "mariadb"):
        assert reasons == ["type", "type"]
        assert len(result.failures) == 2  # el servidor opina lo mismo
    else:
        assert reasons == []
        assert len(result.failures) == (2 if target == "sqlserver" else 0)  # lo dice ya la validación en transacción


def test_a_failed_table_marks_what_depends_on_it(
    target: str, plan: MigrationPlan, manager: SyncDatabaseManager
) -> None:
    survey = next(t for t in plan.tables if t.name == "ZZMIGD_SURVEY")
    next(c for c in survey.columns if c.name == "NAME").target_type = "TIPO_QUE_NO_EXISTE"
    result = plan.execute(manager, stop_on_error=False)

    root = next(f for f in result.failures if "CREATE TABLE" in f.statement)
    derived = [f for f in result.failures if f.caused_by == root.position]
    assert root.caused_by is None
    # su índice, su clave externa y las dos del ciclo; queda sola la clave externa de la otra tabla
    assert len(derived) == 4
    assert [f.caused_by for f in result.failures if f not in derived] == [None, None]
    assert len(result.applied_positions) == result.applied == result.total - len(result.failures)
