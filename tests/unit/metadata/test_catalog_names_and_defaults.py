"""Nombres que solo difieren en mayúsculas, copias de FK y valores por defecto del catálogo (11.2.0)."""

from __future__ import annotations

import asyncio
import logging

from collections.abc import Mapping
from typing import Any

import pytest

from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from util_bbdd.managers._catalog_facade import AsyncCatalogFacade, SyncCatalogFacade
from util_bbdd.metadata import CatalogSource, Kind, SchemaSnapshot, get_catalog_dialect
from util_bbdd.metadata._adaptive_executor import AdaptiveCatalogExecutor
from util_bbdd.metadata._table_ddl import POSTGRESQL_SQL
from util_bbdd.metadata.ddl import mysql_table_ddl, view_ddl
from util_bbdd.metadata.mariadb._show_create import SchemaRows, build_show_create
from util_bbdd.metadata.mariadb.catalog import MariaDBCatalog, MySQLCatalog
from util_bbdd.metadata.mariadb.common import format_mariadb_default, show_create_table_sql
from util_bbdd.metadata.model import ColumnMeta, IndexMeta, RoutineMeta, TableDdlMeta, ViewMeta
from util_bbdd.metadata.name_resolution import current_database
from util_bbdd.metadata.postgresql.catalog import PostgreSQLCatalog
from util_bbdd.metadata.postgresql.tables import fetch_unique_indexes_sql
from util_bbdd.metadata.reflection import schema_details
from util_bbdd.metadata.source import AsyncCatalogSource


# ── Oracle 11: sin contenedores ──────────────────────────────────────────────
class _Oracle:
    def __init__(self, version: str) -> None:
        self.version = version
        self.calls: list[str] = []

    def fetch_all(self, sql: str, params: Mapping[str, Any]) -> list[tuple[Any, ...]]:
        self.calls.append(sql)
        if "CON_NAME" in sql:
            if self.version.startswith("11"):
                raise RuntimeError("ORA-02003: invalid USERENV parameter")
            return [("FREEPDB1",)]
        return [(self.version,)]


@pytest.mark.parametrize(("version", "expected"), [("11.2.0.2.0", None), ("12.1.0.2.0", "FREEPDB1")])
def test_current_database_asks_for_the_container_only_from_oracle_12(version: str, expected: str | None) -> None:
    source = CatalogSource(get_catalog_dialect("oracle"), _Oracle(version), source_id="o")
    assert current_database(source, "oracle") == expected


# ── vistas y routines homónimas ──────────────────────────────────────────────
def _snapshot(kinds: Any) -> SchemaSnapshot:
    data: dict[Kind, tuple[Any, ...]] = {
        Kind.VIEWS: (ViewMeta("V", "SELECT 2"), ViewMeta("v", "SELECT 1"), ViewMeta("order", "SELECT 3")),
        Kind.ROUTINES: (
            RoutineMeta("F", "FUNCTION", definition="CREATE F"),
            RoutineMeta("f", "FUNCTION", definition="CREATE f"),
        ),
    }
    return SchemaSnapshot("postgresql", "s", {kind: data[kind] for kind in kinds})


class _Sync(SyncCatalogFacade):
    db_type = "postgresql"

    def get_schema_metadata(self, schema: str | None = None, *, kinds: Any) -> SchemaSnapshot:  # type: ignore[override]
        return _snapshot(kinds)


class _Async(AsyncCatalogFacade):
    db_type = "postgresql"

    async def get_schema_metadata(self, schema: str | None = None, *, kinds: Any) -> SchemaSnapshot:  # type: ignore[override]
        return _snapshot(kinds)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("v", "CREATE VIEW v AS\nSELECT 1"),
        ("V", 'CREATE VIEW "V" AS\nSELECT 2'),
        ("ORDER", 'CREATE VIEW "order" AS\nSELECT 3'),
        ("no", ""),
    ],
)
def test_view_ddl_prefers_the_exact_name_and_quotes_it(name: str, expected: str) -> None:
    assert _Sync().get_view_ddl(name) == expected
    assert asyncio.run(_Async().get_view_ddl(name)) == expected


def test_routine_ddl_prefers_the_exact_name() -> None:
    assert [_Sync().get_routine_ddl(n, "FUNCTION") for n in ("f", "F")] == ["CREATE f", "CREATE F"]


@pytest.mark.parametrize(
    ("engine", "name", "written"),
    [
        ("oracle", "EMP", "EMP"),
        ("oracle", "emp", '"emp"'),
        ("oracle", "Emp", '"Emp"'),
        ("oracle", "ORDER", '"ORDER"'),
        ("hsqldb", "EMP", "EMP"),
        ("postgresql", "a b", '"a b"'),
        ("mysql", "Ventas", "Ventas"),
        ("mariadb", "a b", "`a b`"),
        (None, "a b", "a b"),
    ],
)
def test_view_name_is_quoted_only_when_needed(engine: str | None, name: str, written: str) -> None:
    assert view_ddl(ViewMeta(name, "SELECT 1"), engine=engine) == f"CREATE VIEW {written} AS\nSELECT 1"


# ── ``tables=`` con la caché del schema completo ─────────────────────────────
class _SqlServer:
    """``COLUMNS`` de ``zz_h`` (y ``ZZ_H``) con la regla de mayúsculas de la base."""

    def __init__(self, *names: str, case_sensitive: bool) -> None:
        self.names, self.case_sensitive, self.calls = names, case_sensitive, 0

    def fetch_all(self, sql: str, params: Mapping[str, Any]) -> list[tuple[Any, ...]]:
        self.calls += 1
        key = str if self.case_sensitive else str.casefold
        wanted = {key(t) for t in params.get("tables", self.names)}
        return [
            (n, "a", 1, "int", "int", 4, 10, 0, True, None, None, None, False, None)
            for n in self.names
            if key(n) in wanted
        ]


class _AsyncSqlServer(_SqlServer):
    async def fetch_all(self, sql: str, params: Mapping[str, Any]) -> list[tuple[Any, ...]]:  # type: ignore[override]
        return super().fetch_all(sql, params)


@pytest.mark.parametrize(
    ("names", "case_sensitive", "found"),
    [(("zz_h",), False, ["zz_h"]), (("zz_h",), True, []), (("zz_h", "ZZ_H"), True, ["ZZ_H"])],
)
def test_filtered_read_does_not_depend_on_the_cache(
    names: tuple[str, ...], case_sensitive: bool, found: list[str]
) -> None:
    def read(*, cached: bool) -> list[str]:
        executor = _SqlServer(*names, case_sensitive=case_sensitive)
        source = CatalogSource(get_catalog_dialect("sqlserver"), executor, source_id="m")
        if cached:
            source.snapshot("dbo", kinds={Kind.COLUMNS})
        return [c.table for c in source.snapshot("dbo", kinds={Kind.COLUMNS}, tables=["ZZ_H"]).data[Kind.COLUMNS]]

    async def aread() -> list[str]:
        executor = _AsyncSqlServer(*names, case_sensitive=case_sensitive)
        source = AsyncCatalogSource(get_catalog_dialect("sqlserver"), executor, source_id="m")
        await source.snapshot("dbo", kinds={Kind.COLUMNS})
        snapshot = await source.snapshot("dbo", kinds={Kind.COLUMNS}, tables=["ZZ_H"])
        return [c.table for c in snapshot.data[Kind.COLUMNS]]

    assert read(cached=False) == read(cached=True) == asyncio.run(aread()) == found


def test_an_exact_or_unknown_name_is_served_from_the_cache() -> None:
    executor = _SqlServer("zz_h", case_sensitive=False)
    source = CatalogSource(get_catalog_dialect("sqlserver"), executor, source_id="m")
    source.snapshot("dbo", kinds={Kind.COLUMNS})
    source.snapshot("dbo", kinds={Kind.COLUMNS}, tables=["zz_h", "otra"])
    assert executor.calls == 1


# ── PostgreSQL ───────────────────────────────────────────────────────────────
def test_postgresql_table_ddl_skips_the_copies_of_a_foreign_key() -> None:
    assert "pc.oid = con.conparentid AND pc.conrelid = con.conrelid" in POSTGRESQL_SQL


def test_postgresql_index_referenced_by_its_own_table_is_not_owned_by_the_foreign_key() -> None:
    assert "x.contype IN ('p', 'u', 'x')" in POSTGRESQL_SQL
    assert "x.contype = 'x'" in fetch_unique_indexes_sql()


@pytest.mark.parametrize(("precision", "scale"), [(5, -2), (5, 2), (1000, 1000), (3, -1000), (10, 0)])
def test_postgresql_numeric_scale_may_be_negative(precision: int, scale: int) -> None:
    typmod = ((precision << 16) | (scale & 0x7FF)) + 4
    row = ("t", "c", 1, "numeric", "numeric", False, 1700, typmod, None, None, None, "", "")
    (column,) = PostgreSQLCatalog().parse(Kind.COLUMNS, [row], "s")
    assert (column.precision, column.scale) == (precision, scale)


# ── MySQL y MariaDB ──────────────────────────────────────────────────────────
def test_unique_index_on_an_expression_is_not_a_constraint_on_columns() -> None:
    rows = [("t", "uf", None, 1), ("t", "um", "a", 1), ("t", "um", None, 2), ("t", "uk", "a", 1)]
    assert [(u.name, u.columns) for u in MySQLCatalog().parse(Kind.UNIQUES, rows, "s")] == [("uk", ("a",))]


def test_on_update_without_the_comma_of_the_next_attribute() -> None:
    extra = "on update current_timestamp(), INVISIBLE"  # así lo da MariaDB 11.4
    row = (
        "t",
        "h",
        1,
        "timestamp",
        "timestamp",
        "YES",
        None,
        None,
        None,
        "current_timestamp()",
        None,
        None,
        extra,
        None,
    )
    (column,) = MariaDBCatalog().parse(Kind.COLUMNS, [row], "s")
    assert (column.on_update, column.extra) == ("current_timestamp()", "INVISIBLE")
    shown = ("t", "h", "timestamp", "YES", "current_timestamp()", extra, "", None, None, None)
    rows = SchemaRows.from_results([("t", "InnoDB", None, "")], [shown], (), (), ())
    text = build_show_create("mariadb", "db", "t", rows, lambda name: f"`{name}`")
    assert "ON UPDATE current_timestamp()\n" in text


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("CURRENT_TIMESTAMP(6)", "CURRENT_TIMESTAMP(6)"),
        ("(curdate() + interval 1 day)", "(curdate() + interval 1 day)"),
        ("uuid()", "(uuid())"),
        ("concat(_utf8mb4'a',_utf8mb4'b')", "(concat(_utf8mb4'a',_utf8mb4'b'))"),
        ("_utf8mb4'a'", "(_utf8mb4'a')"),
        ("b'101'", "b'101'"),
        ("'a (b)'", "'a (b)'"),
        ("'''x'''", "'''x'''"),
    ],
)
def test_default_expressions_are_not_quoted_as_text(raw: str, expected: str) -> None:
    assert format_mariadb_default(raw) == expected


class _Mysql(SyncCatalogFacade):
    db_type = "mysql"

    def __init__(self, source: Any) -> None:
        self.metadata_source = source


def test_partial_ddl_is_logged_and_not_cached(caplog: pytest.LogCaptureFixture) -> None:
    class Flaky:
        fails = True

        def fetch_all(self, sql: str, params: Mapping[str, Any]) -> list[tuple[Any, ...]]:
            if not sql.startswith("SHOW CREATE"):
                return []
            if self.fails:
                raise ConnectionError("clave secreta")
            return [("t", "CREATE TABLE `t` (`a` int)")]

    executor = Flaky()
    manager = _Mysql(CatalogSource(get_catalog_dialect("mysql"), executor, source_id="x", default_schema="db"))
    with caplog.at_level(logging.WARNING, "util_bbdd.metadata.ddl"):
        assert manager.get_table_ddl("t").origin == "partial"
    assert "ConnectionError" in caplog.text and "secreta" not in caplog.text
    executor.fails = False
    assert manager.get_table_ddl("t") == TableDdlMeta("t", "CREATE TABLE `t` (`a` int)", "engine")
    executor.fails = True
    assert manager.get_table_ddl("t").origin == "engine"  # el completo sí se guarda


def test_colon_in_a_quoted_name_is_not_a_parameter() -> None:
    from sqlalchemy import text

    from util_bbdd.metadata._paramstyle import escape_quoted_names, to_driver

    sql = show_create_table_sql("db", "ventas :anual")
    assert to_driver(sql, {}, "pyformat") == (sql, None)
    statement = text(escape_quoted_names(f"{sql} :otro"))
    assert list(statement._bindparams) == ["otro"]
    assert str(text(escape_quoted_names(sql))) == sql


def test_convert_mode_reports_the_driver_error() -> None:
    class Cursor:
        def execute(self, *args: Any) -> None:
            raise SystemError("bytes no válidos")

        def close(self) -> None: ...

    class Connection:
        def cursor(self) -> Cursor:
            return Cursor()

    with pytest.raises(SystemError, match="bytes no válidos"):
        AdaptiveCatalogExecutor(Connection(), "qmark", mode="convert").fetch_all("SELECT 1", {})


# ── SQLite ───────────────────────────────────────────────────────────────────
@pytest.fixture
def sqlite_engine() -> Any:
    engine = create_engine("sqlite://", poolclass=StaticPool)
    with engine.begin() as conn:
        for statement in (
            "ATTACH ':memory:' AS otra",
            "CREATE TABLE Clientes (id INTEGER PRIMARY KEY, codigo TEXT CHECK (codigo <> ''))",
            "CREATE INDEX idx_unique_codigo ON Clientes (lower(codigo))",
            "CREATE UNIQUE INDEX ux ON Clientes (upper(codigo))",
            "CREATE TRIGGER tr AFTER INSERT ON Clientes BEGIN SELECT 1; END",
        ):
            conn.exec_driver_sql(statement)
    yield engine
    engine.dispose()


def test_sqlite_attached_database_does_not_show_the_objects_of_main(sqlite_engine: Any) -> None:
    source = CatalogSource.from_engine(sqlite_engine)
    kinds = {Kind.TRIGGERS, Kind.TRIGGER_SOURCES, Kind.OBJECT_COUNTS}
    attached = source.snapshot("otra", kinds=kinds)
    assert (attached.triggers(), attached.trigger_sources()) == ((), ())
    assert [(c.code, c.count) for c in attached.object_counts()] == [("TRIGGERS", None)]  # no se sabe
    main = source.snapshot("main", kinds=kinds)
    assert [t.name for t in main.triggers()] == ["tr"]
    assert [(c.code, c.count) for c in main.object_counts()] == [("TRIGGERS", 1), ("CHECKS", None)]


def test_sqlite_index_is_unique_by_its_sentence_and_not_by_its_name(sqlite_engine: Any) -> None:
    from sqlalchemy import inspect

    details = schema_details(inspect(sqlite_engine), None, ["Clientes"], kinds=[Kind.INDEXES])
    assert details is not None
    found: tuple[IndexMeta, ...] = details.indexes("Clientes")
    assert {i.name: i.unique for i in found} == {"idx_unique_codigo": False, "ux": True}


@pytest.mark.parametrize("cached", [False, True])
def test_sqlite_filter_ignores_case_like_the_engine(sqlite_engine: Any, cached: bool) -> None:
    source = CatalogSource.from_engine(sqlite_engine)
    if cached:
        source.snapshot(kinds={Kind.COLUMNS})
    assert len(source.snapshot(kinds={Kind.COLUMNS}, tables=["CLIENTES"]).columns("CLIENTES")) == 2


@pytest.mark.parametrize(("engine", "default"), [("mysql", r"'a\b'"), ("mariadb", r"'a\\b'")])
def test_partial_ddl_keeps_a_backslash(engine: str, default: str) -> None:
    """MySQL da el texto sin escapar y MariaDB escapado; en la sentencia hace falta escapado."""
    column = ColumnMeta(
        table="t", name="a", ordinal=1, data_type="varchar(9)", base_type="varchar", nullable=True, default=default
    )
    assert r"DEFAULT 'a\\b'" in mysql_table_ddl("t", [column], None, engine=engine)
