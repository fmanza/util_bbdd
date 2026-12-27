"""Documentación: claves a otro schema, vistas que solo cambian en mayúsculas, DDL largos y varias FK por columna (10.8.0)."""

from __future__ import annotations

import logging
import sqlite3

from pathlib import Path
from typing import Any

import pytest

from openpyxl import load_workbook

from util_bbdd._core.i18n import Translator
from util_bbdd.doc.application.use_cases.catalog_rows import CatalogRows
from util_bbdd.doc.database_documentation import DatabaseDocumentation
from util_bbdd.doc.infrastructure.renderers.excel_generator import ExcelGenerator
from util_bbdd.doc.infrastructure.renderers.markdown._front_matter import RECORD_KINDS, ObjectRecords
from util_bbdd.doc.infrastructure.renderers.shared.generator_shared import GeneratorTabularRuntime
from util_bbdd.managers import SyncDatabaseManager
from util_bbdd.metadata.model import ColumnMeta, ForeignKeyMeta, Kind, SchemaSnapshot, TableMeta, ViewMeta

pytestmark = pytest.mark.unit


def _snapshot(**data: tuple[Any, ...]) -> SchemaSnapshot:
    kinds = {kind: data.get(kind.name, ()) for kind in (*RECORD_KINDS, Kind.TABLES)}
    return SchemaSnapshot("oracle", "ventas", kinds)


OTHER_SCHEMA = _snapshot(
    TABLES=(TableMeta("clientes"), TableMeta("pedidos")),
    COLUMNS=tuple(ColumnMeta(t, "id", 1, "NUMBER", "NUMBER", False) for t in ("clientes", "pedidos")),
    FOREIGN_KEYS=(ForeignKeyMeta("pedidos", "fk", ("c",), "archivo", "clientes", ("id",)),),
)


def test_a_foreign_key_to_another_schema_is_not_an_incoming_one() -> None:
    records = ObjectRecords(OTHER_SCHEMA)

    assert records.table("clientes", "")["fk_in"] == []
    assert records.referencing_tables("clientes") == []
    assert records.table("pedidos", "")["fk_out"][0]["ref"] == "table:archivo.clientes"


def test_a_foreign_key_to_another_schema_shows_it() -> None:
    rows = CatalogRows(lambda kinds: OTHER_SCHEMA)

    assert rows.foreign_keys("pedidos")[0][2] == "archivo.clientes"
    assert rows.foreign_key_edges() == [("pedidos", "archivo.clientes")]


VIEWS = _snapshot(
    VIEWS=(ViewMeta("Ventas", "SELECT 1"), ViewMeta("ventas", "SELECT 2"), ViewMeta("Unica", "SELECT 3")),
    TABLES=(TableMeta("T"), TableMeta("t")),
    COLUMNS=tuple(ColumnMeta(t, "id", 1, "NUMBER", "NUMBER", False) for t in ("T", "t", "h")),
    FOREIGN_KEYS=(ForeignKeyMeta("h", "fk", ("c",), "ventas", "T", ("id",)),),
)


def test_each_view_has_its_own_definition() -> None:
    rows, records = CatalogRows(lambda kinds: VIEWS), ObjectRecords(VIEWS)

    assert rows.view_ddl("Ventas").endswith("SELECT 1") and rows.view_ddl("ventas").endswith("SELECT 2")
    assert rows.view_ddl("UNICA").endswith("SELECT 3")
    assert records.view("Ventas", "")["definition_hash"] != records.view("ventas", "")["definition_hash"]


def test_each_table_has_its_own_incoming_keys() -> None:
    records = ObjectRecords(VIEWS)

    assert records.table("T", "")["fk_in"] == ["table:ventas.h"]
    assert records.table("t", "")["fk_in"] == []


@pytest.mark.parametrize("comment", ["resumen", None])
def test_a_materialized_view_is_the_same_in_both_languages(comment: str | None) -> None:
    snapshot = _snapshot(VIEWS=(ViewMeta("mv", "SELECT 1", comment, materialized=True), ViewMeta("v", "SELECT 1")))
    rows, records = CatalogRows(lambda kinds: snapshot), ObjectRecords(snapshot)

    es, en = (records.view(*rows.views(Translator(locale))[0]) for locale in ("es", "en"))

    assert es == en
    assert (es["comment"], es["materialized"]) == (comment or "", True)
    assert "materialized" not in records.view("v", "")


def test_a_column_in_two_foreign_keys_shows_both() -> None:
    fks = [("fk1", "c", "a", "id"), ("fk2", "c", "b", "id"), ("fk3", "d", "a", "id")]

    assert GeneratorTabularRuntime.map_foreign_keys_by_column(foreign_keys=fks, arrow="→") == {
        "c": "fk1 → a(id); fk2 → b(id)",
        "d": "fk3 → a(id)",
    }


def test_a_ddl_that_does_not_fit_in_a_cell_says_so(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    db = tmp_path / "v.db"
    with sqlite3.connect(db) as connection:
        connection.execute("CREATE TABLE corta (id INTEGER)")
        connection.execute(f"CREATE VIEW larga AS SELECT '{'x' * 40_000}' AS c FROM corta")
    config = {"tablas": {"imprimir_tablas": True, "ddl": True}, "vistas": {"imprimir_vistas": True, "ddl": True}}

    with caplog.at_level(logging.WARNING), SyncDatabaseManager("sqlite", {"database": str(db)}) as manager:
        result = DatabaseDocumentation(manager, tmp_path, Path("d"), imprimir=config, formatos=["excel"]).generate()

    cells = [
        str(cell)
        for sheet in load_workbook(result.outputs["excel"]).worksheets
        for row in sheet.iter_rows(values_only=True)
        for cell in row
        if cell
    ]
    cut = [cell for cell in cells if "x" * 100 in cell]
    assert cut and all(cell.startswith("⚠️ DDL recortado: tiene 40.0") or "DDL recortado" in cell[:20] for cell in cut)
    assert all(len(cell) <= 32_767 for cell in cells)
    assert not any("recortado" in cell for cell in cells if "CREATE TABLE corta" in cell)
    assert any("larga" in record.getMessage() for record in caplog.records)


def test_a_ddl_that_fits_exactly_is_not_touched() -> None:
    generator = object.__new__(ExcelGenerator)

    assert generator._cell_ddl("v", "x" * 32_767) == "x" * 32_767


def test_a_view_that_becomes_materialized_is_a_change() -> None:
    from util_bbdd.doc.infrastructure.renderers.markdown._changes import _statuses

    plain, materialized = {"v": {"hash": "x"}}, {"v": {"hash": "x", "materialized": True}}
    assert _statuses(plain, materialized) == _statuses(materialized, plain) == [("v", "modified")]
    assert _statuses(plain, {"v": {"hash": "x", "materialized": False}}) == []
