"""``type_choices`` no pierde claves ni tipos admitidos respecto a 9.2.1 (R-0, 9.3.0).

La web guarda ``type_overrides`` y ``column_overrides`` con las claves y tipos de una versión: si una versión posterior
quitara una clave o dejara de admitir un tipo (aunque antes fuera el ``default``), el plan guardado dejaría de ser
válido. ``tests/fixtures/migrate_type_choices_9_2_1.json`` es el catálogo de 9.2.1 (``default`` y alternativas por
par y clave); solo se puede añadir.
"""

from __future__ import annotations

import json

from pathlib import Path

import pytest

from util_bbdd.migrate._compat.type_choices import _CATALOG

REFERENCE = Path(__file__).resolve().parents[2] / "fixtures" / "migrate_type_choices_9_2_1.json"
_REFERENCE: dict[str, dict[str, list[str]]] = json.loads(REFERENCE.read_text(encoding="utf-8"))


@pytest.mark.parametrize("pair", sorted(_REFERENCE))
def test_every_9_2_1_choice_is_still_accepted(pair: str) -> None:
    source, target = pair.split("->")
    current = _CATALOG[(source, target)]
    for key, accepted in _REFERENCE[pair].items():
        assert key in current, f"{pair}: falta la clave {key}"
        rejected = [t for t in accepted if not current[key].accepts(t)]
        assert rejected == [], f"{pair} {key}: ya no admite {rejected}"
