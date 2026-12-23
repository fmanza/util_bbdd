"""Textos de ``migrate`` en otro idioma: avisos del plan y motivos de la comprobación del destino (10.0.0).

El código compone los mensajes en español. Aquí se reconoce cada uno con las plantillas en español del catálogo
``migrate_warnings`` y se devuelve la del idioma pedido con los mismos datos. Así el plan guardado no cambia y también se
traducen los que se guardaron con versiones anteriores. Un texto que no está en el catálogo se devuelve tal cual; las
pruebas exigen que estén todos los que escribe la librería.

Marcadores de una plantilla, por el principio de su nombre:

- ``num``: solo cifras.
- ``text``: otro texto del catálogo, que también se traduce. Si lleva marcadores, su clave es ``part.*``: solo se busca
  dentro de otro, para que no se confunda con un mensaje entero.
- ``items``: lista con trozos del catálogo (claves ``fragment.*``) entre nombres y expresiones, que no se tocan.
- El resto son datos (nombres, tipos, SQL) y no se traducen.
"""

from __future__ import annotations

import re

from dataclasses import dataclass
from functools import cache
from string import Formatter

from .._core.i18n import Locale, catalog_texts

_NAMESPACE = "migrate_warnings"
_FRAGMENT = "fragment."
_PART = "part."


@dataclass(frozen=True, slots=True)
class _Template:
    """Plantilla en español (``pattern``) y su traducción; ``longest`` descarta casi todas sin probar la expresión."""

    pattern: re.Pattern[str]
    longest: str
    fixed: int
    target: str


@dataclass(frozen=True, slots=True)
class _Catalog:
    exact: dict[str, str]
    messages: tuple[_Template, ...]
    parts: tuple[_Template, ...]
    fragments: tuple[_Template, ...]


def _compile(source: str, target: str) -> _Template:
    pattern, literals, seen = "", [""], set[str]()
    for literal, name, _, _ in Formatter().parse(source):
        pattern += re.escape(literal)
        literals.append(literal)
        if name is None:
            continue
        if name in seen:
            pattern += f"(?P={name})"
        else:
            pattern += f"(?P<{name}>{r'\d+' if name.startswith('num') else '.+?'})"
            seen.add(name)
    fixed = sum(len(literal) for literal in literals)
    return _Template(re.compile(pattern, re.DOTALL), max(literals, key=len), fixed, target)


@cache
def _catalog(locale: Locale) -> _Catalog:
    spanish, translated = catalog_texts("es", _NAMESPACE), catalog_texts(locale, _NAMESPACE)
    exact: dict[str, str] = {}
    messages: list[_Template] = []
    parts: list[_Template] = []
    fragments: list[_Template] = []
    for key, source in spanish.items():
        template = _compile(source, translated[key])
        if key.startswith(_FRAGMENT):
            fragments.append(template)
        elif "{" not in source:
            exact[source] = translated[key]
        else:
            (parts if key.startswith(_PART) else messages).append(template)

    def by_detail(found: list[_Template]) -> tuple[_Template, ...]:
        """Primero la que tiene más texto fijo: «{a} mapeado a {b}» encajaría con casi todas las de tipos."""
        return tuple(sorted(found, key=lambda template: -template.fixed))

    return _Catalog(exact, by_detail(messages), by_detail(parts), by_detail(fragments))


def translate(text: str, locale: Locale) -> str:
    """``text`` (en español) en ``locale``; el mismo texto si no está en el catálogo."""
    if locale == "es":
        return text
    catalog = _catalog(locale)
    return _translate(text, catalog, catalog.messages)


def translate_items(text: str, locale: Locale) -> str:
    """Como :func:`translate`; si el texto entero no está en el catálogo, traduce los trozos que sí."""
    if locale == "es":
        return text
    catalog = _catalog(locale)
    whole = _translate(text, catalog, catalog.messages)
    return whole if whole != text else _translate_fragments(text, catalog)


def _translate(text: str, catalog: _Catalog, templates: tuple[_Template, ...]) -> str:
    exact = catalog.exact.get(text)
    if exact is not None:
        return exact
    for template in templates:
        if template.longest in text and (match := template.pattern.fullmatch(text)):
            values = {name: _value(name, value, catalog) for name, value in match.groupdict().items()}
            return template.target.format_map(values)
    return text


def _value(name: str, value: str, catalog: _Catalog) -> str:
    if name.startswith("text"):
        return _translate(value, catalog, catalog.parts)
    return _translate_fragments(value, catalog) if name.startswith("items") else value


def _translate_fragments(text: str, catalog: _Catalog) -> str:
    for template in catalog.fragments:
        if template.longest in text:
            target = template.target
            text = template.pattern.sub(lambda match, target=target: target.format_map(match.groupdict()), text)  # type: ignore[misc]
    return text


__all__: list[str] = ["translate", "translate_items"]
