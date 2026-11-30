"""Red de seguridad del refactor de los mapas de tipos (F3 de 6.0.0): los 12 mapas no cambian de contenido.

``tests/fixtures/migrate_type_maps.json`` es la foto de cada entrada (campos en orden) tomada antes de unificar las
dataclasses. Si un cambio de mapeo es intencionado, regenera la foto y explícalo en el CHANGELOG.
"""

from __future__ import annotations

import importlib
import json
import pkgutil

from dataclasses import fields, is_dataclass
from pathlib import Path
from typing import Any

import util_bbdd.migrate._compat as compat

REFERENCE = Path(__file__).resolve().parents[2] / "fixtures" / "migrate_type_maps.json"


def _current() -> dict[str, Any]:
    out: dict[str, Any] = {}
    names = sorted(m.name for m in pkgutil.iter_modules(compat.__path__) if m.name.startswith("type_map_"))
    for module_name in names:
        module = importlib.import_module(f"util_bbdd.migrate._compat.{module_name}")
        for name, value in sorted(vars(module).items()):
            if isinstance(value, dict) and value and all(is_dataclass(v) for v in value.values()):
                out[f"{module_name}.{name}"] = {
                    key: [list(v) if isinstance(v, tuple) else v for v in (getattr(m, f.name) for f in fields(m))]
                    for key, m in value.items()
                }
    return out


def test_type_maps_match_the_reference() -> None:
    assert _current() == json.loads(REFERENCE.read_text(encoding="utf-8"))
