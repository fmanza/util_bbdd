"""``code`` y ``params`` de los ``DocumentationConfigError`` de la documentación (6.1.0, G58 de util_bbdd_web)."""

from __future__ import annotations

import json

from pathlib import Path

import pytest

from docx import Document
from openpyxl import Workbook

from util_bbdd.doc import validate_trace_map
from util_bbdd.doc.infrastructure.renderers.excel_template import ExcelTemplate
from util_bbdd.doc.infrastructure.renderers.markdown._changes import load_previous
from util_bbdd.doc.infrastructure.renderers.word_template import WordTemplateValidator
from util_bbdd.exceptions import DocumentationConfigError


def _raised(call, *args) -> DocumentationConfigError:  # type: ignore[no-untyped-def]
    with pytest.raises(DocumentationConfigError) as raised:
        call(*args)
    return raised.value


def test_trace_map_extension(tmp_path: Path) -> None:
    error = _raised(validate_trace_map, tmp_path / "trazas.yaml")

    assert error.code == "DOC_TRACE_MAP_EXTENSION"
    assert error.params == {"file": "trazas.yaml"}


def test_trace_map_unreadable_has_no_path(tmp_path: Path) -> None:
    path = tmp_path / "trazas.toml"
    path.write_text("[tables", encoding="utf-8")

    error = _raised(validate_trace_map, path)

    assert error.code == "DOC_TRACE_MAP_UNREADABLE"
    assert error.params["file"] == "trazas.toml"
    assert str(tmp_path) not in error.params["error"]


def test_trace_map_invalid_lists_every_issue_with_its_code(tmp_path: Path) -> None:
    path = tmp_path / "trazas.json"
    content = {"version": 2, "otras": {}, "tables": {"PEDIDOS": {"code": "x", "nota": 1, "columns": {"ID": 3}}}}
    path.write_text(json.dumps(content), encoding="utf-8")

    error = _raised(validate_trace_map, path)

    assert error.code == "DOC_TRACE_MAP_INVALID"
    assert error.params["file"] == "trazas.json"
    issues = error.params["errors"]
    assert {"code": "TRACE_MAP_VERSION_UNSUPPORTED", "params": {"version": "2"}} in issues
    assert {"code": "TRACE_MAP_NOT_STRING_LIST", "params": {"where": "tables.PEDIDOS.code"}} in issues
    assert {"code": "TRACE_MAP_NOT_TABLE", "params": {"where": "tables.PEDIDOS.columns.ID"}} in issues
    unknown = next(i for i in issues if i["code"] == "TRACE_MAP_UNKNOWN_SECTIONS")
    assert unknown["params"]["sections"] == ["otras"]
    fields = next(i for i in issues if i["code"] == "TRACE_MAP_UNKNOWN_FIELDS")
    assert fields["params"]["where"] == "tables.PEDIDOS"
    assert fields["params"]["fields"] == ["nota"]
    # Un detalle por cada error del texto
    assert len(issues) == str(error).count(";") + 1


def test_trace_map_root_not_table(tmp_path: Path) -> None:
    path = tmp_path / "trazas.json"
    path.write_text("[]", encoding="utf-8")

    error = _raised(validate_trace_map, path)

    assert error.params["errors"] == [{"code": "TRACE_MAP_ROOT_NOT_TABLE", "params": {}}]


def test_previous_not_found(tmp_path: Path) -> None:
    error = _raised(load_previous, tmp_path / "anterior")

    assert error.code == "DOC_PREVIOUS_NOT_FOUND"
    assert error.params == {"folder": "anterior"}


def test_previous_not_a_catalog(tmp_path: Path) -> None:
    (tmp_path / "catalog.json").write_text('{"format": "otro"}', encoding="utf-8")

    error = _raised(load_previous, tmp_path)

    assert error.code == "DOC_PREVIOUS_NOT_A_CATALOG"
    assert error.params["file"] == f"{tmp_path.name}/catalog.json"


def test_previous_unreadable(tmp_path: Path) -> None:
    (tmp_path / "catalog.json").write_text("{", encoding="utf-8")

    error = _raised(load_previous, tmp_path)

    assert error.code == "DOC_PREVIOUS_UNREADABLE"


def test_word_template_invalid(tmp_path: Path) -> None:
    path = tmp_path / "plantilla.docx"
    path.write_bytes(b"no es un docx")

    error = _raised(WordTemplateValidator.check, path)

    assert error.code == "DOC_WORD_TEMPLATE_INVALID"
    assert error.params == {"file": "plantilla.docx"}


def test_word_template_missing_styles(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "plantilla.docx"
    Document().save(str(path))
    monkeypatch.setattr(WordTemplateValidator, "REQUIRED_STYLES", ("Normal", "Estilo inexistente"))

    error = _raised(WordTemplateValidator.check, path)

    assert error.code == "DOC_WORD_TEMPLATE_MISSING_STYLES"
    assert error.params == {"file": "plantilla.docx", "styles": ["Estilo inexistente"]}


def test_excel_template_invalid(tmp_path: Path) -> None:
    path = tmp_path / "plantilla.xlsx"
    path.write_bytes(b"no es un libro")

    error = _raised(ExcelTemplate.check, path)

    assert error.code == "DOC_EXCEL_TEMPLATE_INVALID"
    assert error.params == {"file": "plantilla.xlsx"}
    assert str(tmp_path) in str(error)  # el texto conserva la ruta, pero params solo el nombre


def test_excel_template_is_valid(tmp_path: Path) -> None:
    path = tmp_path / "plantilla.xlsx"
    Workbook().save(path)

    ExcelTemplate.check(path)
