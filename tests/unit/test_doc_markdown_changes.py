"""Cambios de esquema respecto de una generación anterior (5.3.0, grupo E de la sesión ``2026-11-05-doc-markdown``).

Se compara el ``catalog.json`` de la generación anterior con la actual, sin conexión a la base de datos.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import subprocess

from pathlib import Path
from typing import Any

import pytest

from util_bbdd.comparar.models import SchemaDiff
from util_bbdd.doc.application.use_cases.catalog_rows import CatalogRows
from util_bbdd.doc.database_documentation import DatabaseDocumentation
from util_bbdd.doc.infrastructure.renderers.markdown._catalog import CatalogEntry
from util_bbdd.doc.infrastructure.renderers.markdown._changes import Changes, PreviousCatalog, build_changes
from util_bbdd.doc.infrastructure.renderers.markdown._front_matter import ObjectRecords, sha256_text
from util_bbdd.exceptions import DocumentationConfigError
from util_bbdd.managers import SyncDatabaseManager
from util_bbdd.metadata.model import UNKNOWN_EXPRESSION, Kind, RoutineMeta, SchemaSnapshot

pytestmark = pytest.mark.unit

IMPRIMIR: dict[str, Any] = {
    "tablas": {"imprimir_tablas": True, "columnas": True},
    "vistas": {"imprimir_vistas": True},
}

BEFORE = """
CREATE TABLE clientes (id INTEGER PRIMARY KEY, nombre TEXT, alta TEXT DEFAULT 'x');
CREATE TABLE pedidos (id INTEGER PRIMARY KEY, cliente_id INTEGER REFERENCES clientes(id));
CREATE TABLE "vieja <b>" (id INTEGER PRIMARY KEY);
CREATE VIEW v_pedidos AS SELECT id FROM pedidos;
"""

AFTER = """
DROP TABLE "vieja <b>";
ALTER TABLE clientes ADD COLUMN email TEXT;
CREATE TABLE nueva (id INTEGER PRIMARY KEY);
CREATE INDEX ix_pedidos_cliente ON pedidos (cliente_id);
DROP VIEW v_pedidos;
CREATE VIEW v_pedidos AS SELECT id, cliente_id FROM pedidos;
"""


@pytest.fixture
def sqlite_db(tmp_path: Path) -> Path:
    db = tmp_path / "ventas.db"
    with sqlite3.connect(db) as connection:
        connection.executescript(BEFORE)
    return db


def _generate(db: Path, out: Path, name: str, markdown: dict[str, Any] | None = None, **imprimir: Any) -> Path:
    config = {**IMPRIMIR, **imprimir, "markdown": markdown or {}}
    with SyncDatabaseManager("sqlite", {"database": str(db)}, use_pool=False) as manager:
        result = DatabaseDocumentation(manager, out, Path(name), imprimir=config, formatos=["markdown"]).generate()
    return result.outputs["markdown"]


def _alter(db: Path, script: str) -> None:
    with sqlite3.connect(db) as connection:
        connection.executescript(script)


def test_changes_between_two_generations(sqlite_db: Path, tmp_path: Path) -> None:
    first = _generate(sqlite_db, tmp_path / "out", "v1")
    _alter(sqlite_db, AFTER)
    second = _generate(sqlite_db, tmp_path / "out", "v2", {"previous": str(first)})

    diff = SchemaDiff.from_dict(json.loads((second / "docs/changes.json").read_text(encoding="utf-8")))
    tables = {t.table_name: t for t in diff.table_diffs}
    assert {name: t.status for name, t in tables.items()} == {
        "clientes": "modified",
        "nueva": "added",
        "pedidos": "modified",
        "vieja <b>": "removed",
    }
    assert [(c.column_name, c.attribute, c.source_value, c.target_value) for c in tables["clientes"].column_diffs] == [
        ("email", "existence", "missing", "exists")
    ]
    assert [(i.index_name, i.status) for i in tables["pedidos"].index_diffs] == [("ix_pedidos_cliente", "added")]
    assert [(v.view_name, v.status) for v in diff.view_diffs] == [("v_pedidos", "modified")]

    page = (second / "docs/changes.md").read_text(encoding="utf-8")
    assert "# Cambios de esquema" in page
    assert "| Tablas | 1 | 1 | 2 |" in page
    assert "## Tabla [nueva](tables/nueva.md): añadida" in page
    assert "## Tabla vieja &lt;b&gt;: eliminada" in page  # eliminada: sin enlace y escapada
    assert "| `email` | existencia | `missing` | `exists` |" in page
    assert "## Vista [v_pedidos](views/v-pedidos.md): modificada" in page

    manifest = json.loads((second / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["previous"]["catalog_sha256"].startswith("sha256:")
    assert manifest["previous"]["generated_at"]
    assert "- [Cambios](changes.md)" in (second / "docs/llms.txt").read_text(encoding="utf-8")
    assert '  { "Cambios" = "changes.md" },' in (second / "zensical.toml").read_text(encoding="utf-8")


def test_foreign_key_actions_and_primary_key_order_are_shown(tmp_path: Path) -> None:
    db = tmp_path / "ventas.db"
    tables = """
    CREATE TABLE p (id INTEGER PRIMARY KEY);
    CREATE TABLE h (id INTEGER PRIMARY KEY, p_id INTEGER, CONSTRAINT fk FOREIGN KEY (p_id) REFERENCES p(id){actions});
    CREATE TABLE k (a INTEGER, b INTEGER, PRIMARY KEY ({order})) WITHOUT ROWID;
    """
    _alter(db, tables.format(actions=" ON DELETE CASCADE", order="a, b"))
    first = _generate(db, tmp_path / "out", "v1")
    _alter(db, "DROP TABLE h; DROP TABLE p; DROP TABLE k;" + tables.format(actions=" ON UPDATE SET NULL", order="b, a"))
    second = _generate(db, tmp_path / "out", "v2", {"previous": str(first)})

    diff = SchemaDiff.from_dict(json.loads((second / "docs/changes.json").read_text(encoding="utf-8")))
    modified = {t.table_name: t for t in diff.table_diffs}
    assert set(modified) == {"h", "k"}
    (fk,) = modified["h"].fk_diffs
    assert (fk.source_on_delete, fk.target_on_delete) == ("CASCADE", "")
    assert (fk.source_on_update, fk.target_on_update) == ("", "SET NULL")
    (key,) = modified["k"].constraint_diffs
    assert (key.constraint_type, key.source_definition, key.target_definition) == ("PRIMARY KEY", "a, b", "b, a")

    page = (second / "docs/changes.md").read_text(encoding="utf-8")
    assert "`(p_id) → p(id) ON DELETE CASCADE` | `(p_id) → p(id) ON UPDATE SET NULL`" in page
    assert "### Orden de la clave primaria" in page and "| `a, b` | `b, a` |" in page


@pytest.mark.parametrize("target", ["root", "docs", "file"])
def test_previous_accepts_folder_docs_or_file(sqlite_db: Path, tmp_path: Path, target: str) -> None:
    first = _generate(sqlite_db, tmp_path / "out", "v1")
    previous = {"root": first, "docs": first / "docs", "file": first / "docs/catalog.json"}[target]

    second = _generate(sqlite_db, tmp_path / "out", "v2", {"previous": str(previous)})

    page = (second / "docs/changes.md").read_text(encoding="utf-8")
    assert "Sin cambios de esquema." in page
    assert (
        SchemaDiff.from_dict(json.loads((second / "docs/changes.json").read_text(encoding="utf-8"))).table_diffs == ()
    )


def test_previous_can_be_the_folder_being_regenerated(sqlite_db: Path, tmp_path: Path) -> None:
    """Uso con ``fichero_salida`` fijo (versionado con git): el catálogo anterior se lee antes de publicar."""
    first = _generate(sqlite_db, tmp_path / "out", "docs_bd")
    _alter(sqlite_db, AFTER)
    second = _generate(sqlite_db, tmp_path / "out", "docs_bd", {"previous": str(first)})

    assert second == first
    diff = SchemaDiff.from_dict(json.loads((second / "docs/changes.json").read_text(encoding="utf-8")))
    assert ("nueva", "added") in [(t.table_name, t.status) for t in diff.table_diffs]


def test_unchanged_schema_and_determinism(sqlite_db: Path, tmp_path: Path) -> None:
    first = _generate(sqlite_db, tmp_path / "out", "v1")
    _alter(sqlite_db, AFTER)
    a = _generate(sqlite_db, tmp_path / "out", "a", {"previous": str(first)})
    b = _generate(sqlite_db, tmp_path / "out", "b", {"previous": str(first)})

    for name in ("docs/changes.md", "docs/changes.json"):
        assert (a / name).read_bytes() == (b / name).read_bytes()


def test_selection_change_does_not_report_removals(sqlite_db: Path, tmp_path: Path) -> None:
    first = _generate(sqlite_db, tmp_path / "out", "v1")
    second = _generate(sqlite_db, tmp_path / "out", "v2", {"previous": str(first)}, vistas={"imprimir_vistas": False})

    page = (second / "docs/changes.md").read_text(encoding="utf-8")
    assert "No se comparan los objetos de tipo «views»: no se documentaron en la generación actual." in page
    assert "## Vista" not in page


def test_other_schema_warns_and_other_engine_fails(sqlite_db: Path, tmp_path: Path) -> None:
    first = _generate(sqlite_db, tmp_path / "out", "v1")
    catalog_file = first / "docs/catalog.json"
    catalog = json.loads(catalog_file.read_text(encoding="utf-8"))

    catalog["schema"] = "produccion"
    catalog_file.write_text(json.dumps(catalog), encoding="utf-8")
    page = (_generate(sqlite_db, tmp_path / "out", "v2", {"previous": str(first)}) / "docs/changes.md").read_text(
        encoding="utf-8"
    )
    assert "Los schemas son distintos (produccion → main)" in page

    catalog["engine"] = "oracle"
    catalog_file.write_text(json.dumps(catalog), encoding="utf-8")
    with pytest.raises(DocumentationConfigError, match="otro motor"):
        _generate(sqlite_db, tmp_path / "out", "v3", {"previous": str(first)})


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (None, "no hay catalog.json"),
        ("no es json", "no se puede leer"),
        ('{"format": "otro"}', "no es un catálogo de util_bbdd"),
        ('{"format": "util_bbdd.doc.catalog", "format_version": 9, "objects": []}', "versión 9"),
    ],
)
def test_invalid_previous_fails_when_building(
    sqlite_db: Path, tmp_path: Path, content: str | None, message: str
) -> None:
    folder = tmp_path / "anterior"
    folder.mkdir()
    if content is not None:
        (folder / "catalog.json").write_text(content, encoding="utf-8")

    with (
        SyncDatabaseManager("sqlite", {"database": str(sqlite_db)}, use_pool=False) as manager,
        pytest.raises(DocumentationConfigError, match=message),
    ):
        DatabaseDocumentation(
            manager,
            tmp_path / "out",
            imprimir={**IMPRIMIR, "markdown": {"previous": str(folder)}},
            formatos=["markdown"],
        )
    assert not (tmp_path / "out").exists()


def _routine_records(*routines: tuple[str, str, str]) -> list[dict[str, Any]]:
    """Registros de ``catalog.json`` de unas funciones ``(nombre, firma, definición)`` de PostgreSQL."""
    metas = tuple(RoutineMeta(name, "FUNCTION", signature, definition=text) for name, signature, text in routines)
    snapshot = SchemaSnapshot("postgresql", "public", {Kind.ROUTINES: metas, Kind.FOREIGN_KEYS: (), Kind.VIEWS: ()})
    records = ObjectRecords(snapshot)
    return [records.routine(*row) for row in CatalogRows(lambda kinds: snapshot).routines()]


def _routine_changes(before: list[dict[str, Any]], after: list[dict[str, Any]]) -> Changes:
    selection = {"functions": True}
    catalog = {"engine": "postgresql", "schema": "public", "selection": selection, "objects": before}
    return build_changes(
        PreviousCatalog(catalog, "sha256:0"),
        [CatalogEntry(record, "routines/f.md") for record in after],
        engine="postgresql",
        schema="public",
        database="db",
        selection=selection,
    )


OVERLOADS = (("f", "a integer", "SELECT 1"), ("f", "a text", "SELECT 2"))


def test_each_overload_has_its_own_record() -> None:
    """DC-2: la página se llama ``f(a integer)``, pero el registro se buscaba por ``f`` y salía vacío."""
    records = _routine_records(*OVERLOADS, ("sola", "a integer", "SELECT 3"))

    assert [(r["name"], r["signatures"]) for r in records] == [
        ("f(a integer)", ["a integer"]),
        ("f(a text)", ["a text"]),
        ("sola", ["a integer"]),
    ]
    assert all(r["definition_hash"] for r in records)


def test_a_changed_overload_is_the_only_one_reported() -> None:
    changes = _routine_changes(
        _routine_records(*OVERLOADS), _routine_records(("f", "a integer", "SELECT 9"), OVERLOADS[1])
    )

    assert [(r.routine_name, r.status) for r in changes.diff.routine_diffs] == [("f(a integer)", "modified")]
    assert changes.notices == []


def test_routines_that_differ_in_case_are_not_mixed() -> None:
    """``"F"`` y ``f`` son funciones distintas en PostgreSQL: el cambio de una no es de la otra."""
    before = _routine_records(("F", "a integer", "SELECT 1"), ("f", "a integer", "SELECT 2"))
    after = _routine_records(("F", "a integer", "SELECT 1"), ("f", "a integer", "SELECT 9"))

    assert [r["signatures"] for r in before] == [["a integer"], ["a integer"]]
    assert [r.routine_name for r in _routine_changes(before, after).diff.routine_diffs] == ["f"]


@pytest.mark.parametrize("signatures", [[], ["a integer", "a text"]], ids=["sobrecarga", "mayúsculas"])
def test_routines_of_an_old_catalog_without_their_own_data_are_not_compared(signatures: list[str]) -> None:
    """Hasta la 10.3.0, esos registros iban vacíos o mezclados: su hash distinto no significa que hayan cambiado."""
    after = _routine_records(*OVERLOADS)
    old = {**after[0], "signatures": signatures, "definition_hash": None, "hash": "sha256:viejo"}

    changes = _routine_changes([old, {**after[1], "hash": "sha256:otro"}], after)

    assert [r.routine_name for r in changes.diff.routine_diffs] == ["f(a text)"]
    assert [(n.code, n.object_name) for n in changes.diff.not_compared] == [("DEFINITION_UNAVAILABLE", "f(a integer)")]
    assert len(changes.notices) == 1
    assert "f(a integer)" in changes.notices[0]


@pytest.mark.parametrize(
    ("before", "after", "changed", "unread"),
    [
        (None, UNKNOWN_EXPRESSION, [], ["t.c"]),  # hasta la 10.3.0, sin permiso se guardaba como si no hubiera
        ("((1))", UNKNOWN_EXPRESSION, [], ["t.c"]),
        (UNKNOWN_EXPRESSION, "((1))", [], ["t.c"]),
        (UNKNOWN_EXPRESSION, UNKNOWN_EXPRESSION, [], []),
        (None, "((1))", ["default"], []),
    ],
)
def test_defaults_that_could_not_be_read_are_not_changes(
    before: str | None, after: str, changed: list[str], unread: list[str]
) -> None:
    """META-1: SQL Server sin ``VIEW DEFINITION`` en una de las dos generaciones."""

    def record(default: str | None) -> dict[str, Any]:
        column = {"name": "c", "ordinal": 1, "type": "int", "nullable": True, "default": default}
        return {"kind": "table", "name": "t", "columns": [column], "hash": f"sha256:{default}"}

    selection = {"tables": True}
    old = {"engine": "sqlserver", "schema": "dbo", "selection": selection, "objects": [record(before)]}
    changes = build_changes(
        PreviousCatalog(old, "sha256:x"),
        [CatalogEntry(record(after), "tables/t.md")],
        engine="sqlserver",
        schema="dbo",
        database="db",
        selection=selection,
    )

    assert [c.attribute for table in changes.diff.table_diffs for c in table.column_diffs] == changed
    assert [n.object_name for n in changes.diff.not_compared] == unread
    assert len(changes.notices) == len(unread)


@pytest.mark.parametrize(
    ("before", "after", "column", "modified"),
    [(None, "h", "c", False), ("h", None, "c", False), ("h", "g", "c", True), (None, "h", "d", True)],
)
def test_definitions_that_could_not_be_read_are_not_changes(
    before: str | None, after: str | None, column: str, modified: bool
) -> None:
    """Conceder ``VIEW DEFINITION`` entre dos generaciones no modifica las vistas ni las rutinas."""

    def records(definition: str | None, column: str) -> list[dict[str, Any]]:
        fields = {"columns": [{"name": column}], "definition_hash": definition, "hash": f"{definition}{column}"}
        # La rutina sin definición guarda el hash de un texto vacío
        routine = {**fields, "definition_hash": definition or sha256_text(""), "signatures": ["()"]}
        return [
            {"kind": "view", "name": "v", **fields},
            {"kind": "procedure", "name": "p", **routine},
            {"kind": "package", "name": "k", **routine},
        ]

    selection = {"views": True, "procedures": True}
    old = {"engine": "sqlserver", "schema": "dbo", "selection": selection, "objects": records(before, "c")}
    changes = build_changes(
        PreviousCatalog(old, "sha256:x"),
        [CatalogEntry(record, "x.md") for record in records(after, column)],
        engine="sqlserver",
        schema="dbo",
        database="db",
        selection=selection,
    )

    found = [d.view_name for d in changes.diff.view_diffs] + [d.routine_name for d in changes.diff.routine_diffs]
    assert found + [name for name, *_ in changes.other_routines] == (["v", "p", "k"] if modified else [])
    assert sorted(n.object_name for n in changes.diff.not_compared) == ([] if modified else ["k", "p", "v"])
    assert len(changes.notices) == (0 if modified else 1)


def test_without_previous_there_are_no_changes_files(sqlite_db: Path, tmp_path: Path) -> None:
    root = _generate(sqlite_db, tmp_path / "out", "v1")

    assert not (root / "docs/changes.md").exists()
    assert "previous" not in json.loads((root / "manifest.json").read_text(encoding="utf-8"))


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("zensical") is None, reason="zensical no está instalado")
def test_zensical_strict_build_with_changes(sqlite_db: Path, tmp_path: Path) -> None:
    first = _generate(sqlite_db, tmp_path / "out", "v1")
    _alter(sqlite_db, AFTER)
    second = _generate(sqlite_db, tmp_path / "out", "v2", {"previous": str(first)})

    result = subprocess.run(
        ["zensical", "build", "--strict"], cwd=second, capture_output=True, text=True, timeout=300, check=False
    )
    assert result.returncode == 0, result.stdout + result.stderr
