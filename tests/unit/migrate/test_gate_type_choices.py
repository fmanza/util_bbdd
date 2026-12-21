"""Puerta de equivalencia de tipos, G-4: ``type_choices`` y lo que depende del catálogo.

Ver ``_gate.py``. Fija en ``tests/fixtures/migrate_gate/type_choices.json``:

- ``type_choices`` de cada par (MySQL incluido) con ``oracle_max_string_size`` ∈ {``None``, 4000, 32767} y
  ``target_version`` ∈ {``None``, cada versión mínima de una alternativa y la anterior}, con todos los campos;
- ``choice_for`` de cada sonda de ``_gate.PROBES`` (clave con parámetros y desbordamiento incluidos);
- ``resolve_overrides`` de cada alternativa (y con la versión anterior a la que exige) y de entradas inválidas;
- ``number_fallback_choices`` y ``numeric_fallback_choices`` de cada destino.

``test_type_choices_compat.py`` (9.2.1) protege a la web frente a quitar opciones; esta puerta, frente a cualquier
cambio.
"""

from __future__ import annotations

from typing import Any

import pytest

from util_bbdd.migrate._compat.type_choices import choice_for, column_key, resolve_overrides
from util_bbdd.migrate.planner import MigrationPlanner

from . import _gate

pytestmark = pytest.mark.unit

_MAX_STRING_SIZES = (None, 4000, 32767)


def _type_choices(snapshot: _gate.Deduplicated, source: str, target: str) -> None:
    for version in (None, *_gate.required_versions(source, target)):
        for size in _MAX_STRING_SIZES:
            result = _gate.error_or(
                lambda v=version, s=size: [
                    _gate.choice_dict(c)
                    for c in MigrationPlanner.type_choices(source, target, target_version=v, oracle_max_string_size=s)
                ]
            )
            snapshot.add(f"type_choices {source}>{target} target_version={version} max_string_size={size}", result)


def _choice_for(snapshot: _gate.Deduplicated, source: str, target: str) -> None:
    gemelas = [(f"gemelas {label}", column) for label, column in _gate.probe_columns(source, _gate.TWINS)]
    for label, column in [*_gate.probe_columns(source), *gemelas]:
        specific = column_key(column.source_type, char_length=column.char_length, display_width=column.display_width)
        for size in _MAX_STRING_SIZES:
            choice = choice_for(
                source,
                target,
                column.source_type,
                specific=specific,
                char_length=column.char_length,
                oracle_max_string_size=size,
            )
            key = None if choice is None else [choice.source_type, choice.default, choice.code]
            snapshot.cases[f"choice_for {source}>{target} {label} max_string_size={size}"] = key


def _resolve_overrides(snapshot: _gate.Deduplicated, source: str, target: str) -> None:
    choices = MigrationPlanner.type_choices(source, target)
    prefix = f"resolve_overrides {source}>{target}"
    for choice in choices:
        for candidate, minimum in zip((choice.default, *choice.alternatives), (None, *choice.min_version), strict=True):
            snapshot.cases[f"{prefix} {choice.source_type}={candidate}"] = _gate.error_or(
                lambda c=choice, t=candidate: resolve_overrides(source, target, {c.source_type: t})
            )
            if minimum is not None:
                before = _gate.previous_version(minimum)
                snapshot.cases[f"{prefix} {choice.source_type}={candidate} target_version={before}"] = _gate.error_or(
                    lambda c=choice, t=candidate, v=before: resolve_overrides(
                        source, target, {c.source_type: t}, target_version=v
                    )
                )
    invalid: dict[str, dict[Any, Any]] = {"tipo origen sin elecciones": {"NO_EXISTE": "TEXT"}, "no texto": {1: "TEXT"}}
    if choices:
        invalid["tipo destino no válido"] = {choices[0].source_type: "NO_ES_UN_TIPO"}
        invalid["clave en minúsculas y con espacios"] = {f" {choices[0].source_type.lower()} ": choices[0].default}
    for name, overrides in invalid.items():
        snapshot.cases[f"{prefix} {name}"] = _gate.error_or(lambda o=overrides: resolve_overrides(source, target, o))
    snapshot.cases[f"{prefix} target_version no válida"] = _gate.error_or(
        lambda: resolve_overrides(source, target, None, target_version="x.y")
    )


def test_type_choices_catalog() -> None:
    snapshot = _gate.Deduplicated()
    for source, target in _gate.probe_pairs():
        _type_choices(snapshot, source, target)
        _choice_for(snapshot, source, target)
        _resolve_overrides(snapshot, source, target)
    for target in _gate.ENGINES:
        snapshot.cases[f"number_fallback_choices {target}"] = MigrationPlanner.number_fallback_choices(target)
        snapshot.cases[f"numeric_fallback_choices {target}"] = MigrationPlanner.numeric_fallback_choices(target)
    snapshot.cases["type_choices max_string_size no válido"] = _gate.error_or(
        lambda: MigrationPlanner.type_choices("mariadb", "oracle", oracle_max_string_size=1000)  # type: ignore[arg-type]
    )
    _gate.check_snapshot("type_choices", snapshot.as_dict())
