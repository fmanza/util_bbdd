"""``doc``: triggers, secuencias, ``CHECK`` y «Qué no incluye este documento» (9.9.0)."""

from __future__ import annotations

import hashlib
import json
import re

from collections.abc import Collection
from pathlib import Path
from typing import Any

import docx
import openpyxl
import pytest
import sqlalchemy as sa

from util_bbdd import SyncDatabaseManager
from util_bbdd._core.exceptions import DatabaseException
from util_bbdd._core.i18n import Translator
from util_bbdd.doc import DatabaseDocumentation
from util_bbdd.doc.application.use_cases.catalog_rows import CatalogRows
from util_bbdd.doc.application.use_cases.schema_sections import SchemaInventory, SchemaSectionsBuilder
from util_bbdd.doc.infrastructure.renderers.html_generator import HtmlGenerator
from util_bbdd.doc.infrastructure.renderers.shared.print_config_manager import PrintConfigManager
from util_bbdd.metadata._schema_objects import OBJECT_COUNTS_SQL
from util_bbdd.metadata.model import (
    CheckMeta,
    Kind,
    ObjectCountMeta,
    SchemaSnapshot,
    SequenceMeta,
    TriggerMeta,
    TriggerSourceMeta,
)

DATA: dict[Kind, tuple[Any, ...]] = {
    Kind.TRIGGERS: (
        TriggerMeta("t", "trg", "BEFORE", ("INSERT", "UPDATE"), True),
        TriggerMeta("fuera", "otro", "AFTER", ("DELETE",), False),
    ),
    Kind.TRIGGER_SOURCES: (TriggerSourceMeta("t", "trg", "CREATE TRIGGER trg"), TriggerSourceMeta("fuera", "otro", None)),
    Kind.SEQUENCES: (SequenceMeta("s", 1, 2, "bigint", "t.id"), SequenceMeta("x", None, None, "", "")),
    Kind.CHECKS: (CheckMeta("t", "ck", "(a > 0)"),),
    Kind.OBJECT_COUNTS: (
        ObjectCountMeta("TRIGGERS", 2),
        ObjectCountMeta("SEQUENCES", 2),
        ObjectCountMeta("ENUM_TYPES", 3),
        ObjectCountMeta("DOMAINS", 0),
        ObjectCountMeta("CHECKS", None),
    ),
}  # fmt: skip


def _builder(
    imprimir: dict[str, Any], *, db_type: str = "postgresql", fail: Collection[Kind] = (), **inventory: Any
) -> SchemaSectionsBuilder:
    def load(kinds: frozenset[Kind]) -> SchemaSnapshot:
        if kinds & frozenset(fail):
            raise DatabaseException("permiso denegado en postgresql://u:secreta@h/db")
        return SchemaSnapshot(db_type, "s", {k: DATA.get(k, ()) for k in kinds})

    return SchemaSectionsBuilder(
        CatalogRows(load), db_type, PrintConfigManager.normalize(imprimir), SchemaInventory(**inventory), {}
    )


TABLAS = {"tablas": {"imprimir_tablas": True, "unicas": True}}


def test_sections_are_on_with_the_tables_and_can_be_turned_off() -> None:
    assert _builder(TABLAS).keys() == ("triggers", "sequences", "scope")
    assert _builder(TABLAS, db_type="mysql").keys() == ("triggers", "scope")  # MySQL no tiene secuencias
    off = {
        "triggers": {"imprimir_triggers": False},
        "secuencias": {"imprimir_secuencias": False},
        "alcance": {"imprimir_alcance": False},
    }
    assert _builder({**TABLAS, **off}).keys() == ()
    assert _builder({"almacenamiento": {"imprimir_almacenamiento": True}}).keys() == ()
    assert _builder({"vistas": {"imprimir_vistas": True}}).keys() == ("scope",)


def test_checks_follow_uniques_unless_told_otherwise() -> None:
    normalize = PrintConfigManager.normalize
    assert PrintConfigManager.get_table_section_flags(normalize(TABLAS))[6] is True
    assert PrintConfigManager.get_table_section_flags(normalize({"tablas": {"imprimir_tablas": True}}))[6] is False
    without = {"tablas": {"imprimir_tablas": True, "unicas": True, "checks": False}}
    assert PrintConfigManager.get_table_section_flags(normalize(normalize(without)))[6] is False


def test_trigger_code_only_if_requested() -> None:
    section = _builder(TABLAS).build("triggers")
    assert section.rows == (
        ("t", "trg", "BEFORE", "INSERT, UPDATE", "Sí"),
        ("fuera", "otro", "AFTER", "DELETE", "No"),
    )
    assert section.code == ()
    assert "triggers.cuerpo" in section.notices[0]

    code = _builder({**TABLAS, "triggers": {"cuerpo": True}}).build("triggers").code
    assert code[0] == ("t · trg", "CREATE TRIGGER trg")
    assert code[1][1].startswith("-- El motor no da el código")


def test_filter_leaves_out_the_triggers_of_other_tables() -> None:
    section = _builder(TABLAS, tables=("T",), filtered=True).build("triggers")
    assert [row[0] for row in section.rows] == ["t"]


def test_sequences_say_what_is_unknown() -> None:
    rows = _builder(TABLAS).build("sequences").rows
    assert rows == (("s", "1", "2", "bigint", "t.id"), ("x", "no se sabe", "no se sabe", "", ""))


def test_what_cannot_be_read_is_never_none() -> None:
    builder = _builder(TABLAS, fail=(Kind.TRIGGERS, Kind.OBJECT_COUNTS, Kind.CHECKS))
    for section in (builder.build("triggers"), builder.checks(["t"])):
        assert section.rows == ()
        assert section.notices[0].startswith("No se pudo leer")
        assert "secreta" not in section.notices[0]
    assert "No se pudo comprobar" in builder.build("scope").notices[0]


def _with(monkeypatch: pytest.MonkeyPatch, kind: Kind, *items: Any) -> None:
    monkeypatch.setitem(DATA, kind, items)


@pytest.mark.parametrize("db_type", ["mysql", "mariadb"])
def test_triggers_that_the_user_cannot_see_are_not_reported_as_missing(
    monkeypatch: pytest.MonkeyPatch, db_type: str
) -> None:
    _with(monkeypatch, Kind.OBJECT_COUNTS, ObjectCountMeta("TRIGGERS", None), ObjectCountMeta("EVENTS", None))
    builder = _builder(TABLAS, db_type=db_type)
    warning = "Con esta conexión no se pueden ver todos los triggers del esquema"

    some = builder.build("triggers")
    assert len(some.rows) == 2 and some.notices[0].startswith(warning)  # ve los de algunas tablas
    assert [row[2] for row in builder.build("scope").rows if row[0] in ("Triggers", "Eventos programados")] == [
        "Con esta conexión no se pueden ver todos: puede haber alguno"
    ] * 2

    _with(monkeypatch, Kind.TRIGGERS)
    (notice,) = _builder(TABLAS, db_type=db_type).build("triggers").notices
    assert notice.startswith(warning)

    _with(monkeypatch, Kind.OBJECT_COUNTS, ObjectCountMeta("TRIGGERS", 0))
    assert _builder(TABLAS, db_type=db_type).build("triggers").notices == ("No se encontraron triggers.",)


@pytest.mark.parametrize("db_type", ["sqlserver", "oracle", "postgresql"])
def test_empty_sections_only_say_that_there_is_nothing_if_the_engine_shows_everything(
    monkeypatch: pytest.MonkeyPatch, db_type: str
) -> None:
    for kind in (Kind.TRIGGERS, Kind.SEQUENCES):
        _with(monkeypatch, kind)
    _with(monkeypatch, Kind.OBJECT_COUNTS, ObjectCountMeta("TRIGGERS", 0), ObjectCountMeta("SEQUENCES", 0))
    builder = _builder(TABLAS, db_type=db_type)

    for section, name in (("triggers", "triggers"), ("sequences", "secuencias")):
        (notice,) = builder.build(section).notices
        if db_type == "postgresql":
            assert notice == f"No se encontraron {name}."
        else:
            assert notice.startswith(f"No hay {name} visibles para el usuario de la conexión")


def test_sqlite_checks_are_not_reported_as_missing() -> None:
    sqlite = _builder(TABLAS, db_type="sqlite")
    assert sqlite.build("scope").rows[-1][1] == "no se sabe"


def test_scope_lists_everything_left_out() -> None:
    builder = _builder(
        {**TABLAS, "triggers": {"imprimir_triggers": False}},
        tables=("t",),
        views=("v", "w"),
        routines=(("f", "FUNCTION", ""),),
        filtered_tables=4,
        filtered=True,
    )
    builder.note_unread("DDL", "t", DatabaseException("roto"))
    section = builder.build("scope")

    assert section.rows == (
        ("DDL de la tabla t", "1", "No se pudo leer: roto"),
        ("Tablas", "4", "Fuera del filtro de tablas"),
        ("Vistas", "2", "No se ha pedido en la configuración"),
        ("Funciones", "1", "No se ha pedido en la configuración"),
        ("Triggers", "2", "No se ha pedido en la configuración"),
        ("Tipos enumerados", "3", "Existe, pero no se detalla"),
        ("Restricciones CHECK", "no se sabe", "El motor no permite leerlo aparte; aparece en el DDL de la tabla"),
    )
    assert section.notices == ("Nunca se recogen usuarios, permisos ni datos de las tablas.",)


def test_every_count_has_its_text_in_both_languages() -> None:
    codes = {code for sql in OBJECT_COUNTS_SQL.values() for code in re.findall(r"SELECT '([A-Z_]+)'", sql)}
    assert {"ENUM_TYPES", "PARTITIONED_TABLES", "SYNONYMS"} <= codes
    for locale in ("es", "en"):
        for code in codes:
            assert Translator(locale).t(f"doc.schema.object.{code}")  # KeyError si falta


# ── los cuatro formatos, de punta a punta ────────────────────────────────────

HOSTILE = '<img src=x onerror=alert(1)>|`"'
_DDL = f"""
CREATE TABLE padre (id INTEGER PRIMARY KEY, nombre TEXT);
CREATE TABLE hija (
    id INTEGER PRIMARY KEY, padre_id INTEGER REFERENCES padre(id) ON DELETE CASCADE, v INTEGER CHECK (v > 0)
);
CREATE INDEX ix_parcial ON hija (v DESC) WHERE v > 10;
CREATE TRIGGER [{HOSTILE}] AFTER INSERT ON hija BEGIN SELECT 'CUERPO'; END;
"""  # fmt: skip


def _generate(tmp_path: Path, **imprimir: Any) -> Path:
    db = tmp_path / "d.db"
    if not db.exists():
        raw = sa.create_engine(f"sqlite:///{db}").raw_connection()
        raw.executescript(_DDL)  # type: ignore[attr-defined]
        raw.commit()
        raw.close()
    config: dict[str, Any] = {
        "tablas": dict.fromkeys(("imprimir_tablas", "ddl", "columnas", "pk", "fk", "unicas", "indices"), True),
        **imprimir,
    }
    manager = SyncDatabaseManager(db_type="sqlite", conn_params={"database": str(db)}, use_pool=False)
    out = tmp_path / ("out" + str(len(list(tmp_path.glob("out*")))))
    try:
        DatabaseDocumentation(
            manager, out, fichero_salida=Path("doc"), imprimir=config, formatos=["word", "excel", "html", "markdown"]
        ).generate()
    finally:
        manager.close()
    return out


def _texts(out: Path) -> dict[str, str]:
    document = docx.Document(str(next(out.rglob("*.docx"))))
    book = openpyxl.load_workbook(next(out.rglob("*.xlsx")))
    html = next(out.rglob("index.html")).parent
    markdown = next(out.rglob("manifest.json")).parent
    return {
        "word": "\n".join(
            [p.text for p in document.paragraphs]
            + [cell.text for table in document.tables for row in table.rows for cell in row.cells]
        ),
        "excel": "\n".join(
            str(c) for ws in book for row in ws.iter_rows(values_only=True) for c in row if c is not None
        ),
        "html": "\n".join(p.read_text("utf-8") for p in html.rglob("*.html")),
        "markdown": "\n".join(p.read_text("utf-8") for p in markdown.rglob("*.md")),
    }


def test_the_four_formats_have_the_new_sections(tmp_path: Path) -> None:
    texts = _texts(_generate(tmp_path))
    for name, text in texts.items():
        for expected in ("Triggers", "Qué no incluye este documento", "Restricciones CHECK", "AFTER", "parcial ("):
            assert expected in text, (name, expected)
        assert "CUERPO" not in text, name  # el código de los triggers hay que pedirlo
        assert "<img src=x" not in text or name in {"word", "excel"}, name
    assert "ON DELETE CASCADE" in texts["excel"]


def test_the_four_formats_show_the_trigger_code_if_requested(tmp_path: Path) -> None:
    for name, text in _texts(_generate(tmp_path, triggers={"cuerpo": True})).items():
        assert "CUERPO" in text, name


def test_html_collection_carries_every_row_as_data(tmp_path: Path) -> None:
    page = next(_generate(tmp_path).rglob("tables_all.html")).read_text("utf-8")
    line = next(line for line in page.splitlines() if line.strip().startswith("const rows = "))
    rows = json.loads(line.strip().removeprefix("const rows = ").removesuffix(";"))

    assert [(row[0], row[2]) for row in rows] == [
        ("hija", "id"), ("hija", "padre_id"), ("hija", "v"), ("padre", "id"), ("padre", "nombre"),
    ]  # fmt: skip
    assert rows[0][-1] == "tables/hija.html"
    assert "<td" not in page


def test_a_table_whose_ddl_fails_is_told_in_the_document(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(self: Any, table: str, **_: Any) -> Any:
        raise DatabaseException(f"no se puede leer {table}")

    monkeypatch.setattr(SyncDatabaseManager, "get_table_ddl", broken)
    for name, text in _texts(_generate(tmp_path)).items():
        assert "no se puede leer hija" in text, name
        assert "DDL de la tabla hija" in text, name


def test_catalog_hash_does_not_change_with_the_new_details(tmp_path: Path) -> None:
    catalog = json.loads(next(_generate(tmp_path).rglob("catalog.json")).read_text("utf-8"))
    hija = next(item for item in catalog["objects"] if item["name"] == "hija")
    index = next(item for item in hija["indexes"] if item["name"] == "ix_parcial")

    assert index["predicate"]  # SQLite: solo que lo tiene
    old = {k: v for k, v in hija.items() if k not in {"hash", "path", "checks"}}
    old["indexes"] = [{k: i[k] for k in ("name", "columns", "unique", "primary", "method")} for i in hija["indexes"]]
    canonical = json.dumps(old, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    assert hija["hash"] == f"sha256:{hashlib.sha256(canonical.encode()).hexdigest()}"


def test_long_names_get_short_files(tmp_path: Path) -> None:
    slugs = HtmlGenerator("d", {})._build_slug_map(["a" * 200, "a" * 199, "corto"])
    assert [len(slug) for slug in slugs.values()] == [80, 82, 5]
    assert len(set(slugs.values())) == 3
