"""Puerta de equivalencia de tipos, G-2 y G-3 (sondas): una tabla por origen, hacia cada destino y con cada opción.

Ver ``_gate.py``. Fija el tipo destino de cada sonda, las sentencias, los avisos completos y la huella en
``tests/fixtures/migrate_gate/probes.json``.
"""

from __future__ import annotations

import pytest

from . import _gate

pytestmark = pytest.mark.unit


def test_probe_plans(type_engine: str) -> None:
    snapshot = _gate.Deduplicated()
    for source, target in _gate.probe_pairs():
        for name, options in _gate.OPTION_SETS.items():
            snapshot.add(f"{source}>{target} {name}", _gate.probe_snapshot(source, target, options))
            snapshot.add(f"{source}>{target} {name} gemelas", _gate.probe_snapshot(source, target, options, twins=True))
    _gate.check_snapshot("probes", snapshot.as_dict())


def test_every_option_set_changes_something() -> None:
    """Un juego de opciones que no cambia ningún plan no protege nada: o sobra o la sonda que lo ejercita falta."""
    by_option: dict[str, set[str]] = {}
    for source, target in _gate.probe_pairs():
        default = _gate.probe_snapshot(source, target, {})
        for name, options in list(_gate.OPTION_SETS.items())[1:]:
            if _gate.probe_snapshot(source, target, options) != default:
                by_option.setdefault(name, set()).add(f"{source}>{target}")
    assert sorted(by_option) == sorted(list(_gate.OPTION_SETS)[1:])
