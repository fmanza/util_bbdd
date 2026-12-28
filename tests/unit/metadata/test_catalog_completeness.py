"""El catálogo no pierde, repite ni inventa objetos (10.8.0)."""

from __future__ import annotations

import asyncio
import logging

from collections.abc import Sequence
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest

from sqlalchemy.dialects.oracle.base import OracleDialect

from util_bbdd.metadata.mariadb._show_create import SchemaRows, fk_rules_from_ddl
from util_bbdd.metadata.mariadb.catalog import MariaDBCatalog, MySQLCatalog
from util_bbdd.metadata.model import ColumnMeta, ForeignKeyMeta, Kind, ObjectCountMeta, SchemaSnapshot, TableMeta
from util_bbdd.metadata.oracle.catalog import Oracle11Catalog, OracleCatalog
from util_bbdd.metadata.postgresql.catalog import PostgreSQLCatalog
from util_bbdd.metadata.reflection import _read_hidden_rules, _with_invisible
from util_bbdd.metadata.source import AsyncCatalogSource, CatalogSource
from util_bbdd.metadata.sqlserver.catalog import SQLServerCatalog
from util_bbdd.metadata.sqlserver.tables import fetch_index_columns_for_schema_sql

# ── PostgreSQL ───────────────────────────────────────────────────────────────


def test_postgresql_skips_the_copies_of_a_foreign_key_to_a_partitioned_table() -> None:
    query = PostgreSQLCatalog().query(Kind.FOREIGN_KEYS)
    assert query is not None
    # Solo la copia de la misma tabla: las particiones conservan la FK que heredan
    assert "pc.oid = con.conparentid AND pc.conrelid = con.conrelid" in query.sql


@pytest.mark.parametrize("generated", ["s", "v", b"v"])
def test_postgresql_virtual_column_is_generated(generated: Any) -> None:
    row = ("t", "c", 1, "integer", "integer", True, -1, None, "(a * 2)", None, None, "", generated)
    (column,) = PostgreSQLCatalog().parse(Kind.COLUMNS, [row], "public")
    assert (column.generated, column.default) == ("(a * 2)", None)


# ── SQL Server ───────────────────────────────────────────────────────────────


def test_sqlserver_partition_column_is_not_part_of_the_index() -> None:
    head = ("t", "ix", False, False, "NONCLUSTERED", None)
    rows = [(*head, "fecha", 0, False, False), (*head, "a", 1, False, False), (*head, "b", 0, False, True)]
    (index,) = SQLServerCatalog().parse(Kind.INDEXES, rows, "dbo")
    assert (index.columns, index.include) == (("a",), ("b",))
    assert (
        "(ic.key_ordinal > 0 OR ic.is_included_column = 1 OR ind.type IN (3, 4))"
        in fetch_index_columns_for_schema_sql()
    )


# ── Oracle ───────────────────────────────────────────────────────────────────


def _oracle_column(name: str, position: int | None, hidden: str) -> tuple[Any, ...]:
    return ("T", name, position, "NUMBER", 22, None, None, 9, 0, "Y", None, None, "NO", None, hidden)


def test_oracle_invisible_columns_are_read_last_and_marked() -> None:
    rows = [_oracle_column("A", 1, "NO"), _oracle_column("B", 2, "NO"), _oracle_column("X", None, "YES")]
    rows += [("T2", *_oracle_column("Y", None, "YES")[1:])]
    columns: tuple[ColumnMeta, ...] = OracleCatalog().parse(Kind.COLUMNS, rows, "S")
    assert [(c.name, c.ordinal, c.extra) for c in columns] == [
        ("A", 1, None),
        ("B", 2, None),
        ("X", 3, "INVISIBLE"),
        ("Y", 1, "INVISIBLE"),
    ]


def test_oracle_11_has_no_invisible_columns() -> None:
    query = Oracle11Catalog().query(Kind.COLUMNS)
    assert query is not None
    assert "user_generated" not in query.sql.lower()


def test_oracle_reflection_filter_includes_invisible_columns() -> None:
    """Si SQLAlchemy cambia el texto de su consulta, esta prueba avisa: la reflexión volvería a omitirlas."""
    dialect = OracleDialect()
    dialect.server_version_info = (19,)
    sql = str(dialect._column_query("S").compile(dialect=dialect))
    changed, parameters = _with_invisible(None, None, sql, {"a": 1}, None, False)
    assert "(a_tab_cols.hidden_column = :hidden_column_1 OR a_tab_cols.user_generated = 'YES')" in changed
    assert changed.endswith("a_tab_cols.column_id, a_tab_cols.internal_column_id")  # orden fijo entre las ocultas
    assert parameters == {"a": 1}


def test_oracle_foreign_key_to_a_table_out_of_sight_is_reported(caplog: pytest.LogCaptureFixture) -> None:
    rows = [
        ("H", "FK1", "P_ID", "S", "P", "ID", "CASCADE", 1, "ENABLED", "VALIDATED"),
        ("H", "FK2", "Z_ID", None, None, None, None, 1, "ENABLED", "VALIDATED"),
    ]
    with caplog.at_level(logging.WARNING):
        (fk,) = OracleCatalog().parse(Kind.FOREIGN_KEYS, rows, "S")
    assert fk.name == "FK1"
    assert "H.FK2" in caplog.text


def test_sqlserver_foreign_key_to_a_table_out_of_sight_is_reported(caplog: pytest.LogCaptureFixture) -> None:
    """META-13 (11.1.0): con ``JOIN`` la FK desaparecía del catálogo sin aviso."""
    query = SQLServerCatalog().query(Kind.FOREIGN_KEYS)
    assert query is not None
    assert query.sql.count("LEFT JOIN") == 3
    rows = [
        ("h", "fk1", "p_id", "dbo", "p", "id", "CASCADE", "NO_ACTION", 1, False, False),
        ("h", "fk2", "z_id", None, None, None, "NO_ACTION", "NO_ACTION", 1, False, False),
    ]
    with caplog.at_level(logging.WARNING):
        (fk,) = SQLServerCatalog().parse(Kind.FOREIGN_KEYS, rows, "dbo")
    assert (fk.name, fk.ref_table) == ("fk1", "p")
    assert "h.fk2" in caplog.text


# ── versión del servidor ─────────────────────────────────────────────────────


def test_version_is_read_again_after_a_failure() -> None:
    answers: list[Any] = [RuntimeError("corte"), [("11.2.0.4.0",)], [("APP",)]]
    sync = CatalogSource(OracleCatalog(), Mock(fetch_all=Mock(side_effect=list(answers))), source_id="v1")
    with pytest.raises(RuntimeError):
        sync.current_schema()
    assert sync.current_schema() == "APP"
    assert isinstance(sync.dialect, Oracle11Catalog)

    async def check() -> None:
        source = AsyncCatalogSource(
            OracleCatalog(), Mock(fetch_all=AsyncMock(side_effect=list(answers))), source_id="v2"
        )
        with pytest.raises(RuntimeError):
            await source.current_schema()
        assert await source.current_schema() == "APP"
        assert isinstance(source.dialect, Oracle11Catalog)

    asyncio.run(check())


# ── MariaDB y MySQL sin todos los permisos ───────────────────────────────────

DDL = """CREATE TABLE `h` (
  `id` int(11) NOT NULL COMMENT 'CONSTRAINT `fk1` FOREIGN KEY (`a`) REFERENCES `p` (`id`) ON DELETE SET NULL',
  KEY `a` (`a`,`b`),
  CONSTRAINT `fk1` FOREIGN KEY (`a`, `b(`) REFERENCES `p` (`id`, `b`) ON DELETE CASCADE ON UPDATE NO ACTION,
  CONSTRAINT `f``k2` FOREIGN KEY (`b`) REFERENCES `otra`.`p` (`id`) ON UPDATE SET NULL,
  CONSTRAINT `fk3` FOREIGN KEY (`c`) REFERENCES `p` (`id`),
  CONSTRAINT `ck` CHECK (`a` > 0)
) ENGINE=InnoDB"""


def test_actions_from_show_create_table() -> None:
    expected = {"fk1": ("CASCADE", "NO ACTION"), "f`k2": ("RESTRICT", "SET NULL"), "fk3": ("RESTRICT", "RESTRICT")}
    assert fk_rules_from_ddl(DDL) == expected
    assert fk_rules_from_ddl(DDL.encode()) == expected


def _executor(answers: dict[str, Any], asked: list[str]) -> Any:
    def fetch_all(sql: str, _params: Any) -> Sequence[Any]:
        asked.append(sql)
        answer = next((rows for part, rows in answers.items() if part in sql), [])
        if isinstance(answer, Exception):
            raise answer
        return answer  # type: ignore[no-any-return]

    return fetch_all


def _read(dialect: MariaDBCatalog, kind: Kind, answers: dict[str, Any], *, use_async: bool = False) -> Any:
    asked: list[str] = []
    fetch = _executor(answers, asked)
    if use_async:
        source = AsyncCatalogSource(dialect, Mock(fetch_all=AsyncMock(side_effect=fetch)), source_id="m")
        return asyncio.run(source.snapshot("app", kinds={kind})).data[kind], asked
    sync = CatalogSource(dialect, Mock(fetch_all=fetch), source_id="m")
    return sync.snapshot("app", kinds={kind}).data[kind], asked


FKS = [("h", "fk1", "a", "app", "p", "id", 1), ("k", "fk9", "a", "app", "p", "id", 1)]


@pytest.mark.parametrize("use_async", [False, True])
def test_mariadb_hidden_actions_come_from_the_table(use_async: bool) -> None:
    answers = {
        "KEY_COLUMN_USAGE": FKS,
        "REFERENTIAL_CONSTRAINTS": [("k", "fk9", "SET NULL", "RESTRICT")],
        "SHOW CREATE TABLE": [("h", DDL)],
    }
    fks: tuple[ForeignKeyMeta, ...]
    fks, asked = _read(MariaDBCatalog(), Kind.FOREIGN_KEYS, answers, use_async=use_async)
    assert {fk.name: (fk.on_delete, fk.on_update) for fk in fks} == {
        "fk1": ("CASCADE", "NO ACTION"),
        "fk9": ("SET NULL", "RESTRICT"),
    }
    assert [sql for sql in asked if sql.startswith("SHOW")] == ["SHOW CREATE TABLE `app`.`h`"]


def test_mariadb_reads_no_table_when_every_action_is_known() -> None:
    rules = [("h", "fk1", "CASCADE", "RESTRICT"), ("k", "fk9", "SET NULL", "RESTRICT")]
    _, asked = _read(MariaDBCatalog(), Kind.FOREIGN_KEYS, {"KEY_COLUMN_USAGE": FKS, "REFERENTIAL_CONSTRAINTS": rules})
    assert len(asked) == 2


def test_mariadb_unreadable_actions_are_reported(caplog: pytest.LogCaptureFixture) -> None:
    answers = {"KEY_COLUMN_USAGE": FKS[:1], "SHOW CREATE TABLE": RuntimeError("secreto")}
    (fk,), _ = _read(MariaDBCatalog(), Kind.FOREIGN_KEYS, answers)
    assert (fk.on_delete, fk.on_update) == ("NO ACTION", "NO ACTION")
    assert "(h) fallida: RuntimeError" in caplog.text
    assert "secreto" not in caplog.text


def test_mariadb_reflection_completes_the_actions(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = SchemaRows.from_results([], [], [], [r[:6] for r in FKS], [("k", "fk9", "SET NULL", "RESTRICT")])
    executor = Mock(return_value=Mock(fetch_all=Mock(return_value=[("h", DDL)])))
    monkeypatch.setattr("util_bbdd.metadata.reflection.SqlAlchemyCatalogExecutor", executor)
    _read_hidden_rules(object(), "app", ["h", "k", "sin_fk"], rows)
    executor.return_value.fetch_all.assert_called_once_with("SHOW CREATE TABLE `app`.`h`", {})
    assert rows.rules["h", "fk1"] == ("CASCADE", "NO ACTION")
    assert rows.rules["k", "fk9"] == ("SET NULL", "RESTRICT")


@pytest.mark.parametrize("dialect", [MariaDBCatalog(), MySQLCatalog()])
@pytest.mark.parametrize("use_async", [False, True])
@pytest.mark.parametrize(
    ("grants", "triggers", "events"),
    [
        ([("GRANT ALL PRIVILEGES ON *.* TO `u`@`%`",)], 0, 2),
        ([("GRANT SELECT, TRIGGER ON `app`.* TO `u`@`%`",)], 0, None),
        ([("GRANT SELECT, EVENT ON *.* TO `u`@`%`",)], None, 2),
        ([("GRANT SELECT, TRIGGER ON `app`.`t` TO `u`@`%`",)], None, None),  # solo los de una tabla
        ([("GRANT ALL PRIVILEGES ON `otra`.* TO `u`@`%`",)], None, None),
        (RuntimeError("sin SHOW GRANTS"), None, None),
    ],
)
def test_counts_that_the_user_cannot_know(
    dialect: MariaDBCatalog, use_async: bool, grants: Any, triggers: int | None, events: int | None
) -> None:
    answers = {"information_schema": [("TRIGGERS", 0), ("EVENTS", 2), ("PARTITIONED", 1)], "SHOW GRANTS": grants}
    counts: tuple[ObjectCountMeta, ...]
    counts, _ = _read(dialect, Kind.OBJECT_COUNTS, answers, use_async=use_async)
    assert {c.code: c.count for c in counts} == {"TRIGGERS": triggers, "EVENTS": events, "PARTITIONED": 1}


# ── nombres que solo cambian en mayúsculas ───────────────────────────────────


def _fk(table: str) -> ForeignKeyMeta:
    return ForeignKeyMeta(table, f"fk_{table}", ("a",), "s", "p", ("id",))


def test_a_table_without_objects_does_not_get_those_of_its_homonym() -> None:
    data = {Kind.TABLES: (TableMeta("Ventas"), TableMeta("ventas")), Kind.FOREIGN_KEYS: (_fk("Ventas"),)}
    snapshot = SchemaSnapshot("postgresql", "s", data)
    assert snapshot.foreign_keys("ventas") == ()
    assert len(snapshot.foreign_keys("Ventas")) == 1
    assert len(snapshot.foreign_keys("VENTAS")) == 1  # no es ninguna de las dos: vale la única que tiene FK


def test_the_same_table_with_another_case_in_each_view_is_still_found() -> None:
    """MySQL con ``lower_case_table_names=2`` puede dar el nombre de dos formas."""
    data = {Kind.TABLES: (TableMeta("Ventas"),), Kind.FOREIGN_KEYS: (_fk("ventas"),)}
    assert len(SchemaSnapshot("mysql", "s", data).foreign_keys("Ventas")) == 1
