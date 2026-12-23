"""Todo fallo atribuible a la plantilla Word sale con código ``DOC_WORD_TEMPLATE_*`` (7.1.0, util_bbdd_web G64).

La web distinguía las plantillas malas leyendo el texto de las excepciones (``KeyError`` con «style», «not a Word
file»…). Estos tests garantizan que eso ya no hace falta: cada estilo que ``WordGenerator`` aplica por nombre está en
:attr:`WordTemplateValidator.REQUIRED_STYLES` (se valida al construir, antes de leer la base de datos) y cada forma de
plantilla mala llega como ``DocumentationConfigError`` con su código desde el constructor público.
"""

from __future__ import annotations

import ast

from pathlib import Path
from typing import Any

import pytest

from docx import Document
from openpyxl import Workbook

from util_bbdd.doc import DatabaseDocumentation
from util_bbdd.doc.infrastructure.renderers import word_generator
from util_bbdd.doc.infrastructure.renderers.word_template import WordTemplateValidator
from util_bbdd.exceptions import DocumentationConfigError


class _FakeDbManager:
    """``DocumentationSourcePort`` mínimo: la plantilla se valida al construir, antes de leer la base de datos."""

    db_type = "postgresql"
    database = "demo"
    conn_params: dict[str, Any] = {}

    def get_query_context_database(self) -> str:
        raise AssertionError("no debe leer la base de datos")

    def get_schema_metadata(self, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("no debe leer la base de datos")


def _styles_used_by_word_generator() -> set[str]:
    """Estilos de párrafo que ``WordGenerator`` aplica por nombre: ``add_heading`` (nivel → estilo) y ``style=``."""
    main = Path(word_generator.__file__)
    modules = [main, *sorted((main.parent / "word").glob("*.py"))]
    used: set[str] = set()
    for node in (node for path in modules for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add_heading":
            level: ast.expr | None = node.args[1] if len(node.args) > 1 else None
            level = next((kw.value for kw in node.keywords if kw.arg == "level"), level)
            value = level.value if isinstance(level, ast.Constant) else 1  # sin nivel: Heading 1
            assert isinstance(value, int), f"add_heading con nivel no constante en la línea {node.lineno}"
            used.add("Title" if value == 0 else f"Heading {value}")
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg == "style" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                    used.add(kw.value.value)
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            for target in node.targets:
                if isinstance(target, ast.Attribute) and target.attr == "style":
                    owner = target.value
                    if not (isinstance(owner, ast.Name) and owner.id == "table"):
                        used.add(node.value.value)
    return used


def test_every_paragraph_style_used_by_word_generator_is_validated() -> None:
    used = _styles_used_by_word_generator()

    assert used, "el análisis no encontró estilos: revisar el test"
    assert used <= set(WordTemplateValidator.REQUIRED_STYLES), sorted(used - set(WordTemplateValidator.REQUIRED_STYLES))


def _not_a_zip(path: Path) -> Path:
    path.write_bytes(b"no es un docx")
    return path


def _excel_renamed(path: Path) -> Path:
    Workbook().save(str(path))
    return path


def _without_styles(path: Path) -> Path:
    document = Document()
    document.save(str(path))
    return path


@pytest.mark.parametrize(
    ("make", "code"),
    [
        (lambda tmp: tmp / "no_existe.docx", "DOC_WORD_TEMPLATE_NOT_FOUND"),
        (lambda tmp: _not_a_zip(tmp / "plantilla.docx"), "DOC_WORD_TEMPLATE_INVALID"),
        (lambda tmp: _excel_renamed(tmp / "plantilla.docx"), "DOC_WORD_TEMPLATE_INVALID"),
    ],
    ids=["no_existe", "no_es_zip", "excel_renombrado"],
)
def test_bad_word_template_fails_at_construction_with_a_code(tmp_path: Path, make: Any, code: str) -> None:
    template = make(tmp_path)

    with pytest.raises(DocumentationConfigError) as raised:
        DatabaseDocumentation(
            _FakeDbManager(),
            directorio_salida=tmp_path / "out",
            imprimir={"plantilla_word": str(template)},
            formatos=["word"],
        )

    assert raised.value.code == code


def test_template_missing_styles_fails_at_construction_with_a_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    template = _without_styles(tmp_path / "plantilla.docx")
    monkeypatch.setattr(WordTemplateValidator, "REQUIRED_STYLES", ("Normal", "Estilo inexistente"))

    with pytest.raises(DocumentationConfigError) as raised:
        DatabaseDocumentation(
            _FakeDbManager(),
            directorio_salida=tmp_path / "out",
            imprimir={"plantilla_word": str(template)},
            formatos=["word"],
        )

    assert raised.value.code == "DOC_WORD_TEMPLATE_MISSING_STYLES"
    assert raised.value.params["styles"] == ["Estilo inexistente"]
