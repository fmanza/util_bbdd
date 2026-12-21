"""Atributos reales por tipo origen en los dorados de IR (``tests/fixtures/metadata_golden/*_migrate_ir.json``).

Uso, desde la raíz: ``venv/Scripts/python .ai/sessions/2026-12-21-r5-retirar-v1/scripts/atributos_dorados.py``.
"""

from __future__ import annotations

import json

from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[4]


def columns(node: Any) -> list[dict[str, Any]]:
    """Todas las columnas (dicts con ``source_type``) dentro de ``node``."""
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        if "source_type" in node and "name" in node:
            found.append(node)
        for value in node.values():
            found.extend(columns(value))
    elif isinstance(node, list):
        for value in node:
            found.extend(columns(value))
    return found


for engine in ("oracle", "mariadb", "mysql", "sqlserver", "postgresql"):
    path = ROOT / "tests" / "fixtures" / "metadata_golden" / f"{engine}_migrate_ir.json"
    if not path.exists():
        continue
    seen: dict[tuple[Any, ...], None] = {}
    for c in columns(json.loads(path.read_text(encoding="utf-8"))):
        key = (
            c["source_type"],
            c.get("char_length"),
            c.get("precision"),
            c.get("scale"),
            c.get("fractional_precision"),
            "unsigned" if c.get("unsigned") else "",
            "enum" if c.get("enum_values") else "",
            c.get("display_width"),
        )
        seen[key] = None
    print(f"== {engine}: (tipo, char_length, precision, scale, fractional_precision, unsigned, enum, display_width)")
    for key in sorted(seen, key=str):
        print(f"   {key}")
