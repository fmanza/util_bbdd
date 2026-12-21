"""Tests para las exportaciones públicas de migrate/_compat/__init__.py."""

from __future__ import annotations

from pathlib import Path

from util_bbdd.migrate import _compat


class TestCompatPackageExports:
    """Desde R-5 de TY-11 (9.4.0) ``_compat`` ya no tiene los 12 mapas de tipos de v1 (``type_map_*.py``): solo exporta
    las reglas de identificadores. CMP-03 (AUDIT_CODE 2026-09-22) comprobaba que los 12 mapas se reexportaban."""

    def test_only_identifier_rules_are_exported(self) -> None:
        assert _compat.__all__ == ["check_identifier", "find_case_insensitive_collisions", "truncate_identifier"]
        assert all(callable(getattr(_compat, name)) for name in _compat.__all__)

    def test_type_maps_are_gone(self) -> None:
        package = Path(_compat.__file__).parent
        assert not sorted(p.name for p in package.glob("type_map_*.py"))
        assert not (package / "_type_mapping.py").exists()
