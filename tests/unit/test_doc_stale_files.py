"""Ficheros de otra generación en la carpeta de salida y diagramas HTML fuera de ella (11.2.0)."""

from __future__ import annotations

import logging
import sqlite3

from pathlib import Path
from typing import Any

import pytest

from util_bbdd import SyncDatabaseManager
from util_bbdd.doc import DatabaseDocumentation, DocumentationResult
from util_bbdd.doc.infrastructure.renderers.html._diagrams import DiagramTabs

pytestmark = pytest.mark.unit


@pytest.fixture
def db(tmp_path: Path) -> Path:
    path = tmp_path / "d.db"
    _run(path, "".join(f"CREATE TABLE t{i} (id INTEGER PRIMARY KEY, p INTEGER REFERENCES t1(id));" for i in (1, 2, 3)))
    return path


def _run(db: Path, script: str) -> None:
    connection = sqlite3.connect(db)
    connection.executescript(script)
    connection.close()


def _generate(db: Path, formats: list[str], **imprimir: Any) -> DocumentationResult:
    config = {"tablas": {"imprimir_tablas": True, "columnas": True}, **imprimir}
    with SyncDatabaseManager("sqlite", {"database": str(db)}, use_pool=False) as manager:
        return DatabaseDocumentation(
            manager, db.parent / "out", Path("doc"), imprimir=config, formatos=formats
        ).generate()


def test_word_reports_the_parts_of_another_generation_without_deleting_them(
    db: Path, caplog: pytest.LogCaptureFixture
) -> None:
    assert _generate(db, ["word"], tablas_por_documento=1).stale_files == ()
    folder = db.parent / "out" / "doc" / "WORD"
    (folder / "doc_part2_notas.docx").write_text("mío")  # no es un nombre de la librería

    with caplog.at_level(logging.WARNING):
        fewer = _generate(db, ["word"], tablas_por_documento=2)
        single = _generate(db, ["word"])

    assert [file.name for file in fewer.stale_files] == ["doc_part3.docx"]
    assert [file.name for file in single.stale_files] == ["doc_part1.docx", "doc_part2.docx", "doc_part3.docx"]
    assert all(file.is_file() for file in single.stale_files)
    assert any("doc_part3.docx" in record.getMessage() for record in caplog.records)
    assert [file.name for file in _generate(db, ["word"], tablas_por_documento=1).stale_files] == ["doc.docx"]


def test_html_reports_the_page_of_a_table_that_no_longer_exists(db: Path) -> None:
    assert _generate(db, ["html"]).stale_files == ()
    _run(db, "DROP TABLE t3;")

    result = _generate(db, ["html"])

    assert [file.relative_to(result.outputs["html"]).as_posix() for file in result.stale_files] == ["tables/t3.html"]
    assert result.stale_files[0].is_file()


def test_html_diagrams_can_be_written_outside_the_site(db: Path) -> None:
    pytest.importorskip("graphviz")
    graphs = db.parent / "graficos"

    result = _generate(db, ["html"], grafo={"enabled": True, "output_dir": str(graphs)})

    assert list(graphs.glob("graphviz_ext_t1_*.svg"))
    assert "<svg" in (result.outputs["html"] / "tables" / "t1.html").read_text(encoding="utf-8")
    assert result.stale_files == ()


def test_path_of_a_diagram_outside_the_site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    site = tmp_path / "HTML"
    assert DiagramTabs._path_from(site, site / "graphs" / "a.svg") == "graphs/a.svg"
    assert DiagramTabs._path_from(site, tmp_path / "otra" / "a.svg") == "../otra/a.svg"

    def _other_drive(*_: Any) -> str:
        raise ValueError("path is on mount 'D:', start on mount 'C:'")

    monkeypatch.setattr("os.path.relpath", _other_drive)
    assert DiagramTabs._path_from(site, tmp_path / "a.svg") == ""


@pytest.mark.parametrize("formats", [["word"], ["excel"], ["html"], ["markdown"]])
def test_a_character_that_cannot_be_written_does_not_stop_the_document(
    db: Path, monkeypatch: pytest.MonkeyPatch, formats: list[str]
) -> None:
    from util_bbdd.doc.application.use_cases.catalog_rows import CatalogRows

    original = CatalogRows.tables
    monkeypatch.setattr(
        CatalogRows, "tables", lambda self: [(row[0], "a\ud800b\uffff", *row[2:]) for row in original(self)]
    )

    assert _generate(db, formats).tables == 3
