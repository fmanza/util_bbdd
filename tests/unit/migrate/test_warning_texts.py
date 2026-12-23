"""Avisos y motivos de ``migrate`` en inglés a partir del texto en español (9.12.0)."""

from __future__ import annotations

import ast

from collections.abc import Iterator
from pathlib import Path
from string import Formatter

import pytest

import util_bbdd.migrate as migrate

from util_bbdd._core.i18n import catalog_texts
from util_bbdd.migrate import MigrationPlan, MigrationWarning
from util_bbdd.migrate._compat import type_choices
from util_bbdd.migrate._warning_texts import translate, translate_items
from util_bbdd.migrate.emitters.mariadb import MariaDBDDLEmitter

pytestmark = pytest.mark.unit

SPANISH = catalog_texts("es", "migrate_warnings")
ENGLISH = catalog_texts("en", "migrate_warnings")
PACKAGE = Path(migrate.__file__).parent

#: Mensajes que el código completa con otro texto en español: el catálogo tiene cada variante entera. Si cambia uno o
#: aparece otro, revisa sus variantes en ``migrate_warnings.json`` antes de tocar esta lista.
COMPOSED = {
    "7: 7",
    "Body de '7' no disponible7; emitir stub.",
    "Identificadores '7' y '7' solo difieren en mayúsculas/minúsculas: 7.",
    "FK '7' referencia tabla '7'7 fuera del schema migrado; emitida como ALTER TABLE al final del script — verificar que "
    "la tabla existe",
    "La fila de '7' ocupa 7 bytes y el límite 7 de 7 es 7: CREATE TABLE fallará con el error 1118. 77",
    "7 pasa a 7: la fila de '7' no cabe en 7 (65535 bytes por fila o la página de InnoDB, error 1118). Se pierde 7; los "
    "datos caben igual",
    "Vista '7': 7 sustitución7 léxica de '7' → '7'; la sustitución es puramente textual (regex, sin parser SQL) y puede "
    "afectar apariciones dentro de literales de texto. Verificar manualmente.",
}


def _filled(template: str) -> str:
    """``template`` con datos de prueba en sus marcadores."""
    names = {name for _, name, _, _ in Formatter().parse(template) if name}
    return template.format_map({name: "7" if name.startswith("num") else f"<{name}>" for name in names})


@pytest.mark.parametrize("key", [key for key in SPANISH if not key.startswith(("fragment.", "part."))])
def test_each_template_translates_to_its_own_text(key: str) -> None:
    """Ninguna plantilla se queda con el mensaje de otra más general."""
    assert translate(_filled(SPANISH[key]), "en") == _filled(ENGLISH[key])


@pytest.mark.parametrize("key", [key for key in SPANISH if key.startswith("fragment.")])
def test_each_fragment_is_translated_inside_a_list(key: str) -> None:
    assert translate_items(_filled(SPANISH[key]), "en") == _filled(ENGLISH[key])


def test_parts_are_only_translated_inside_another_text() -> None:
    reason = _filled(SPANISH["part.view_unparsed"])
    whole = SPANISH["message.view_not_rewritten"].format(text_reason=reason)

    assert translate(whole, "en") == ENGLISH["message.view_not_rewritten"].format(
        text_reason=_filled(ENGLISH["part.view_unparsed"])
    )


def _messages_in_code() -> Iterator[tuple[str, str]]:
    """Textos que el código pasa a ``MigrationWarning``, con ``7`` en lugar de cada expresión."""
    for path in sorted(PACKAGE.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "MigrationWarning"):
                continue
            values = [k.value for k in node.keywords if k.arg == "message"] or node.args[4:5]
            for value in values:
                if isinstance(value, ast.Constant):
                    yield f"{path.name}:{node.lineno}", str(value.value)
                elif isinstance(value, ast.JoinedStr):
                    text = "".join(str(p.value) if isinstance(p, ast.Constant) else "7" for p in value.values)
                    yield f"{path.name}:{node.lineno}", text


def test_every_message_written_in_the_code_is_in_the_catalog() -> None:
    found = dict(_messages_in_code())

    assert len(found) > 20
    assert {text for text in found.values() if translate(text, "en") == text} == COMPOSED


def test_every_type_message_is_in_the_catalog() -> None:
    from util_bbdd.migrate._types.writers import (
        _messages_mariadb,
        _messages_oracle,
        _messages_postgresql,
        _messages_sqlserver,
    )

    modules = (_messages_mariadb, _messages_oracle, _messages_postgresql, _messages_sqlserver)
    texts = {item.warning for module in modules for item in module.MESSAGES.values() if item.warning}

    assert len(texts) > 200
    assert {text for text in texts if translate(text, "en") == text} == set()


def _choices(value: object) -> Iterator[type_choices.TypeChoice]:
    if isinstance(value, type_choices.TypeChoice):
        yield value
    elif isinstance(value, dict | list | tuple):
        for item in value.values() if isinstance(value, dict) else value:
            yield from _choices(item)


def test_every_type_choice_reason_is_in_the_catalog() -> None:
    reasons = {choice.reason for choice in _choices(vars(type_choices))}

    assert reasons
    assert {reason for reason in reasons if translate(reason, "en") == reason} == set()


def test_data_from_the_source_is_not_translated() -> None:
    """Un nombre o una expresión con palabras del catálogo se queda igual."""
    text = SPANISH["message.fk_outside"].format(fk="(vista)", table="tiene filas")

    assert translate(text, "en") == ENGLISH["message.fk_outside"].format(fk="(vista)", table="tiene filas")


def test_warning_in_english_keeps_the_original() -> None:
    warning = MigrationWarning("t", "c", "TYPE", "(omitido)", "BIT mapeado a BIGINT", proposals=("RAW(n) si n<=2000",))

    translated = warning.translated("en")

    assert (translated.message, translated.target_type) == ("BIT mapped to BIGINT", "(omitted)")
    assert translated.proposals == ("RAW(n) if n<=2000",)
    assert warning.localized("en") == translated.message
    assert warning.localized() == warning.message == "BIT mapeado a BIGINT"
    assert warning.translated("es") is warning


def test_new_name_of_an_object_is_not_a_label() -> None:
    warning = MigrationWarning("t", None, "IDENTIFIER", "(vista)", "x")

    assert warning.translated("en").target_type == "(vista)"


def test_unknown_text_is_returned_as_is() -> None:
    assert MigrationWarning("t", None, "TYPE", "X", "texto de quien llama").localized("en") == "texto de quien llama"


@pytest.mark.parametrize("method", ["localized", "translated"])
def test_unsupported_locale(method: str) -> None:
    with pytest.raises(ValueError, match="fr"):
        getattr(MigrationWarning("t", None, "TYPE", "X", "m"), method)("fr")


def test_warnings_of_a_saved_plan_are_translated() -> None:
    warning = MigrationWarning("t", "c", "TYPE", "BIGINT", "BIT mapeado a BIGINT")
    plan = MigrationPlan([], [warning], "S", "oracle", "mariadb", MariaDBDDLEmitter("utf8mb4", "utf8mb4_unicode_ci"))

    loaded = MigrationPlan.from_dict(plan.to_dict())

    assert loaded.warnings[0].localized("en") == "BIT mapped to BIGINT"
