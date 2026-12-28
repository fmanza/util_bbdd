"""``table_ddl`` (punto de entrada único del DDL) y los tipos que hay que pedir expresamente (9.9.0)."""

from __future__ import annotations

import asyncio
import sqlite3

from collections.abc import Mapping
from typing import Any

import pytest

from util_bbdd.metadata import (
    ALL_KINDS,
    EXTRA_KINDS,
    CatalogSource,
    ColumnMeta,
    Kind,
    ObjectCountMeta,
    PrimaryKeyMeta,
    SchemaSnapshot,
    TriggerMeta,
    get_catalog_dialect,
)
from util_bbdd.metadata._table_ddl import assemble
from util_bbdd.metadata.ddl import atable_ddl, table_ddl
from util_bbdd.metadata.source import AsyncCatalogSource, DbapiCatalogExecutor

SHOWN = (
    "CREATE TABLE `t` (\n  `a` int NOT NULL AUTO_INCREMENT COMMENT ') ENGINE=X AUTO_INCREMENT=9',\n"
    "  PRIMARY KEY (`a`)\n) ENGINE=InnoDB AUTO_INCREMENT=4212 DEFAULT CHARSET=utf8mb4"
)


class _Show:
    """Ejecutor de MySQL: da ``SHOW CREATE TABLE`` o lo rechaza."""

    def __init__(self, shown: str | bytes | None) -> None:
        self.shown = shown
        self.calls: list[str] = []

    def fetch_all(self, sql: str, params: Mapping[str, Any]) -> list[tuple[Any, ...]]:
        self.calls.append(sql)
        if self.shown is None:
            raise PermissionError("SHOW command denied")
        return [("t", self.shown)]


class _AsyncShow(_Show):
    async def fetch_all(self, sql: str, params: Mapping[str, Any]) -> list[tuple[Any, ...]]:  # type: ignore[override]
        return super().fetch_all(sql, params)


@pytest.mark.parametrize("shown", [SHOWN, SHOWN.encode()])
def test_mysql_uses_show_create_without_the_counter(shown: str | bytes) -> None:
    executor = _Show(shown)
    ddl = table_ddl(CatalogSource(get_catalog_dialect("mysql"), executor, source_id="t"), "ra`ro", "db")
    assert executor.calls == ["SHOW CREATE TABLE `db`.`ra``ro`"]
    assert ddl.origin == "engine"
    assert ddl.text == SHOWN.replace(" AUTO_INCREMENT=4212", "")  # el comentario de la columna no se toca


def test_mysql_without_permission_falls_back_to_columns_and_primary_key(monkeypatch: pytest.MonkeyPatch) -> None:
    source = CatalogSource(get_catalog_dialect("mariadb"), _Show(None), source_id="t")
    data = {
        Kind.COLUMNS: (ColumnMeta("t", "a", 1, "int", "int", False),),
        Kind.PRIMARY_KEYS: (PrimaryKeyMeta("t", None, ("a",)),),
    }
    monkeypatch.setattr(source, "snapshot", lambda schema, kinds: SchemaSnapshot(schema, "mariadb", data))
    ddl = table_ddl(source, "t", "db")
    assert ddl.origin == "partial"
    assert ddl.text.startswith("CREATE TABLE `t` (\n  `a` int NOT NULL")


def test_async_matches_sync() -> None:
    dialect = get_catalog_dialect("mysql")
    expected = table_ddl(CatalogSource(dialect, _Show(SHOWN), source_id="t"), "t", "db")
    assert asyncio.run(atable_ddl(AsyncCatalogSource(dialect, _AsyncShow(SHOWN), source_id="t"), "t", "db")) == expected


def _sqlite(*ddl: str) -> CatalogSource:
    connection = sqlite3.connect(":memory:")
    for sql in ddl:
        connection.execute(sql)
    return CatalogSource(get_catalog_dialect("sqlite"), DbapiCatalogExecutor(connection, "qmark"), source_id="t")


def test_sqlite_returns_the_stored_statement() -> None:
    source = _sqlite("CREATE TABLE t (a INTEGER CHECK (a > 0))")
    ddl = table_ddl(source, "t")
    assert (ddl.origin, ddl.text) == ("engine", "CREATE TABLE t (a INTEGER CHECK (a > 0))")
    assert table_ddl(source, "nada").text == ""


@pytest.mark.parametrize(
    ("header", "timing", "event"),
    [
        ("trg BEFORE INSERT ON t", "BEFORE", "INSERT"),
        ('"after delete on" AFTER UPDATE OF a ON t', "AFTER", "UPDATE"),
        ("IF NOT EXISTS [x y] DELETE ON t", "BEFORE", "DELETE"),
        ("trg INSTEAD OF INSERT ON v", "INSTEAD OF", "INSERT"),
    ],
)
def test_sqlite_triggers_are_read_from_their_statement(header: str, timing: str, event: str) -> None:
    source = _sqlite(
        "CREATE TABLE t (a INTEGER CHECK (a > 0))",
        "CREATE VIEW v AS SELECT a FROM t",
        f"CREATE TRIGGER {header} BEGIN SELECT 1; END",
    )
    snapshot = source.snapshot(kinds={Kind.TRIGGERS, Kind.OBJECT_COUNTS, Kind.SEQUENCES})
    (trigger,) = snapshot.triggers()
    assert (trigger.timing, trigger.events) == (timing, (event,))
    assert snapshot.triggers(trigger.table) == (trigger,)
    # SQLite no expone los CHECK: se sabe que hay, no cuántos. Y no tiene secuencias.
    assert snapshot.object_counts() == (ObjectCountMeta("TRIGGERS", 1), ObjectCountMeta("CHECKS", None))
    assert snapshot.sequences() == ()


def test_oracle_trigger_type_gives_the_timing() -> None:
    rows = [("T", "A", "BEFORE EACH ROW", "INSERT OR UPDATE", 1), ("T", "B", "COMPOUND", "DELETE", 0)]
    assert get_catalog_dialect("oracle").parse(Kind.TRIGGERS, rows, "S") == (
        TriggerMeta("T", "A", "BEFORE", ("INSERT", "UPDATE")),
        TriggerMeta("T", "B", "COMPOUND", ("DELETE",), enabled=False),
    )


def test_full_reading_does_not_ask_for_the_extra_kinds() -> None:
    """Una lectura completa hace las mismas consultas que antes de la 9.9.0."""
    assert EXTRA_KINDS.isdisjoint(ALL_KINDS)
    assert EXTRA_KINDS | ALL_KINDS == frozenset(Kind)


def test_assemble_joins_key_columns_in_order_and_included_ones() -> None:
    empty = (None, None, None, None)
    rows = [
        ("t", 8, "ix", 1001, "CREATE INDEX [ix] ON [t]", None, " INCLUDE", "[c]", ";"),
        ("t", 8, "ix", 1, "CREATE INDEX [ix] ON [t]", "[a] DESC", " INCLUDE", None, ";"),
        ("t", 3, "pk", 2, "CONSTRAINT [pk] PRIMARY KEY", "[a]", None, None, None),
        ("t", 3, "pk", 1, "CONSTRAINT [pk] PRIMARY KEY", "[b]", None, None, None),
        ("t", 2, "", 10, "[b] INT", *empty),
        ("t", 2, "", 2, "[a] INT", *empty),
        ("t", 1, "", 0, "CREATE TABLE [t]", *empty),
    ]
    (ddl,) = assemble(rows)
    assert ddl.text == (
        "CREATE TABLE [t] (\n    [a] INT,\n    [b] INT,\n    CONSTRAINT [pk] PRIMARY KEY ([b], [a])\n);\n"
        "CREATE INDEX [ix] ON [t] ([a] DESC) INCLUDE ([c]);"
    )


def test_assemble_table_without_columns() -> None:
    (ddl,) = assemble([("t", 1, "", 0, "CREATE TABLE t", None, None, None, None)])
    assert ddl.text == "CREATE TABLE t ();"


def test_a_foreign_key_to_a_table_out_of_sight_is_reported(caplog: pytest.LogCaptureFixture) -> None:
    """11.1.0: SQL Server la devuelve sin tabla referenciada; las de PostgreSQL llegan enteras en la cabeza."""
    rows = [
        ("h", 1, "", 0, "CREATE TABLE [h]", None, None, None, None),
        ("h", 2, "", 1, "[a] INT", None, None, None, None),
        ("h", 6, "fk_a", 1, "CONSTRAINT [fk_a] FOREIGN KEY", "[a]", " REFERENCES [dbo].[p]", "[id]", ""),
        ("h", 6, "fk_b", 1, "CONSTRAINT [fk_b] FOREIGN KEY", "[a]", None, None, ""),
        ("h", 6, "fk_c", 0, "CONSTRAINT fk_c FOREIGN KEY (a) REFERENCES q(id)", None, None, None, None),
    ]

    with caplog.at_level("WARNING"):
        [ddl] = assemble(rows)

    assert "[fk_a]" in ddl.text and "fk_c" in ddl.text and "fk_b" not in ddl.text
    assert "1 claves foráneas" in caplog.text and "h.fk_b" in caplog.text


def test_a_key_to_a_unique_index_of_the_same_table_goes_after_the_index() -> None:
    rows = [
        ("t", 9, "fk", 1, "CONSTRAINT fk FOREIGN KEY", "r", " REFERENCES t", "k", ""),
        ("t", 1, "", 0, "CREATE TABLE t", None, None, None, None),
        ("t", 2, "", 1, "k int", None, None, None, None),
        ("t", 8, "uq", 1, "CREATE UNIQUE INDEX uq ON t (k);", None, None, None, None),
    ]
    (ddl,) = assemble(rows)
    assert ddl.text.splitlines()[-2:] == [
        "CREATE UNIQUE INDEX uq ON t (k);",
        "ALTER TABLE t ADD CONSTRAINT fk FOREIGN KEY (r) REFERENCES t (k);",
    ]
