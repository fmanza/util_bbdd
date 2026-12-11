"""Estrategia del UPDATE en la vista previa (U-13.2, util_bbdd_web G72)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from sqlalchemy import Column, Engine, Integer, MetaData, String, Table, create_engine, event
from sqlalchemy.dialects import mysql, postgresql, sqlite
from sqlalchemy.exc import OperationalError

from util_bbdd.bulk import BulkCrud, BulkPreview, BulkUpdateStrategy
from util_bbdd.bulk._execution import staging_update
from util_bbdd.bulk._execution.staging_update import resolve_update_strategy
from util_bbdd.bulk.options import ExecutionOptions
from util_bbdd.metadata import facts


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    eng = create_engine(f"sqlite:///{tmp_path / 's.db'}")
    Table(
        "clientes",
        MetaData(),
        Column("id", Integer, primary_key=True, autoincrement=False),
        Column("nombre", String(20)),
    ).create(eng)
    yield eng
    eng.dispose()


def test_sqlite_update_is_executemany_and_other_operations_have_none(engine: Engine) -> None:
    df = pd.DataFrame({"id": [1], "nombre": ["a"]})
    crud = BulkCrud(engine)

    update = crud.preview(df, "clientes", operation="update", count_matches=False)

    assert update.update_strategy == BulkUpdateStrategy("executemany", "BULK_UPDATE_DIALECT_WITHOUT_STAGING")
    assert crud.preview(df, "clientes", operation="insert").update_strategy is None
    assert crud.preview(df, "clientes", operation="delete").update_strategy is None


def test_fingerprint_does_not_include_the_strategy(engine: Engine) -> None:
    preview = BulkCrud(engine).preview(pd.DataFrame({"id": [1], "nombre": ["a"]}), "clientes", operation="update")
    fields = {name: getattr(preview, name) for name in BulkPreview.__dataclass_fields__ if name != "update_strategy"}

    assert BulkPreview(**fields).fingerprint() == preview.fingerprint()


def test_preview_only_reads(engine: Engine) -> None:
    statements: list[str] = []
    event.listen(engine, "before_cursor_execute", lambda *args: statements.append(args[2].lstrip().upper()))

    BulkCrud(engine).preview(pd.DataFrame({"id": [1], "nombre": ["a"]}), "clientes", operation="update")

    assert statements
    assert all(sql.startswith(("SELECT", "PRAGMA")) for sql in statements), statements


class _Conn:
    def __init__(self, dialect: Any, row: tuple[Any, ...] | Exception | None = None) -> None:
        self.dialect = dialect
        self._row = row

    def execute(self, *_: Any, **__: Any) -> Any:
        if isinstance(self._row, Exception):
            raise self._row
        return self

    def one(self) -> tuple[Any, ...]:
        assert isinstance(self._row, tuple)
        return self._row


@pytest.mark.parametrize(
    ("allowed", "expected"),
    [
        (True, BulkUpdateStrategy("staging", "BULK_UPDATE_STAGING_AVAILABLE", privilege="TEMP")),
        (False, BulkUpdateStrategy("row_by_row", "BULK_UPDATE_TEMP_PRIVILEGE_MISSING", privilege="TEMP")),
        (
            None,
            BulkUpdateStrategy("staging", "BULK_UPDATE_PRIVILEGE_UNVERIFIED", verified=False, privilege="TEMP"),
        ),
    ],
)
def test_resolve_postgresql_by_privilege(
    monkeypatch: pytest.MonkeyPatch, allowed: bool | None, expected: BulkUpdateStrategy
) -> None:
    monkeypatch.setattr(staging_update.facts, "temp_tables_privilege", lambda conn, schema: allowed)

    assert resolve_update_strategy(_Conn(postgresql.dialect()), enabled=True, schema=None) == expected


def test_resolve_disabled_and_catalog_error(monkeypatch: pytest.MonkeyPatch) -> None:
    disabled = resolve_update_strategy(_Conn(mysql.dialect()), enabled=False, schema=None)
    assert (disabled.kind, disabled.reason) == ("executemany", "BULK_UPDATE_STAGING_DISABLED")

    def boom(conn: Any, schema: Any) -> bool:
        raise OperationalError("SELECT", {}, Exception("sin acceso"))

    monkeypatch.setattr(staging_update.facts, "temp_tables_privilege", boom)
    unverified = resolve_update_strategy(_Conn(mysql.dialect()), enabled=True, schema="db")
    assert (unverified.kind, unverified.verified) == ("staging", False)
    assert unverified.privilege == "CREATE TEMPORARY TABLES"


@pytest.mark.parametrize(
    ("row", "expected"),
    [
        ((1, 0, None), True),  # global
        ((0, 1, "NONE"), True),  # en el esquema (MySQL sin rol)
        ((0, 0, None), False),  # MariaDB sin rol
        ((0, 0, "NONE"), False),  # MySQL sin rol
        ((0, 0, "`app`@`%`"), None),  # un rol activo puede tenerlo
        (OperationalError("SELECT", {}, Exception("1305")), None),  # MySQL 5.7: sin CURRENT_ROLE()
    ],
)
def test_temp_tables_privilege_mysql(row: Any, expected: bool | None) -> None:
    assert facts.temp_tables_privilege(_Conn(mysql.dialect(), row), "db") is expected


def test_temp_tables_privilege_other_dialects() -> None:
    assert facts.temp_tables_privilege(_Conn(sqlite.dialect())) is None


def test_instance_with_staging_disabled(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    crud = BulkCrud(engine, execution=ExecutionOptions(update_via_staging=False))
    preview = crud.preview(pd.DataFrame({"id": [1], "nombre": ["a"]}), "clientes", operation="update")

    assert preview.update_strategy is not None and preview.update_strategy.kind == "executemany"
