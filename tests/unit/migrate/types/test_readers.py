"""Lectores de tipos (R-2 de TY-11): cobertura total, robustez e independencia de v1.

La instantánea ``tests/fixtures/migrate_gate/canonical.json`` guarda el ``CanonicalType`` de cada sonda de la puerta
(gemelas incluidas, MySQL con las de MariaDB) y de cada columna de los 5 dorados de IR. Se regenera con
``UTIL_BBDD_UPDATE_GATE=1``, como el resto de la puerta; el diff se revisa en el commit.
"""

from __future__ import annotations

import ast
import dataclasses

from pathlib import Path
from typing import Any

import pytest

from util_bbdd.migrate._types import CanonicalType, TypeKind
from util_bbdd.migrate._types.readers import read_column
from util_bbdd.migrate.ir.models import CanonicalColumn

from .. import _gate

pytestmark = pytest.mark.unit

READERS_DIR = _gate.ROOT / "src" / "util_bbdd" / "migrate" / "_types" / "readers"


def canonical_dict(canonical: CanonicalType) -> dict[str, Any]:
    """Los campos de ``canonical`` que no tienen el valor por defecto (``kind`` siempre)."""
    result: dict[str, Any] = {"kind": str(canonical.kind)}
    for field in dataclasses.fields(canonical):
        value = getattr(canonical, field.name)
        if field.name not in ("kind", "source_type") and value != field.default:
            result[field.name] = list(value) if isinstance(value, tuple) else value
    return result


def all_columns() -> list[tuple[str, str, CanonicalColumn]]:
    """``(clave, origen, columna)`` de las sondas, las gemelas y las columnas de los dorados de IR."""
    result: list[tuple[str, str, CanonicalColumn]] = []
    for source in _gate.ENGINES:
        for probes, prefix in ((_gate.PROBES, "sonda"), (_gate.TWINS, "gemela")):
            for label, column in _gate.probe_columns(source, probes):
                result.append((f"{source} {prefix} {label}", source, column))
        ir = _gate.golden(source)["default"]
        for table in ir["tables"]:
            for data in table["columns"]:
                column = _gate.build_ir(CanonicalColumn, data)
                result.append((f"{source} dorado {table['name']}.{column.name}: {column.source_type}", source, column))
    return result


def test_every_column_reads_and_matches_snapshot() -> None:
    cases = {key: canonical_dict(read_column(source, column)) for key, source, column in all_columns()}
    _gate.check_snapshot("canonical", {"cases": cases})


def test_golden_columns_are_known() -> None:
    """Ninguna columna de los dorados de IR queda como ``UNKNOWN`` salvo los tipos que lo son de verdad."""
    unknown = {
        column.source_type
        for _key, source, column in all_columns()
        if " dorado " in _key and read_column(source, column).kind == TypeKind.UNKNOWN
    }
    assert unknown == {"SQL_VARIANT", "ARRAY", "USER-DEFINED"}


@pytest.mark.parametrize("source", _gate.ENGINES)
@pytest.mark.parametrize(
    "kw",
    [
        {},
        {"char_length": -1},
        {"char_length": 0, "precision": 0, "scale": 0},
        {"precision": -5, "scale": -3, "fractional_precision": 12},
        {"display_width": -1, "enum_values": []},
    ],
)
def test_never_raises(source: str, kw: dict[str, Any]) -> None:
    """Con atributos vacíos o fuera de rango, cada tipo conocido del origen se lee (sin error) a un tipo válido."""
    family = "mariadb" if source == "mysql" else source
    types = {t for by_engine in (*_gate.PROBES.values(), *_gate.TWINS.values()) for t, _kw in by_engine.get(family, [])}
    for source_type in sorted(types) + [t.lower() for t in sorted(types)] + ["", "  ", "X(1"]:
        column = CanonicalColumn("C", "C", source_type, "", True, None, "", 1, **kw)
        assert isinstance(read_column(source, column), CanonicalType)


def test_lowercase_and_parameters_are_ignored() -> None:
    column = CanonicalColumn("C", "C", "int(10) unsigned", "", True, None, "", 1, unsigned=True, display_width=10)
    assert read_column("mysql", column) == CanonicalType(
        TypeKind.INTEGER, byte_size=4, unsigned=True, display_width=10, source_type="int(10) unsigned"
    )


@pytest.mark.parametrize(
    ("source_type", "kw", "expected"),
    [
        # El extractor rellena siempre fractional_precision (y scale, la misma): manda ella
        ("TIMESTAMP(6)", {"scale": 6, "fractional_precision": 6}, 6),
        ("TIMESTAMP(9)", {"scale": 3, "fractional_precision": 6}, 6),
        # IR construido a mano sin fractional_precision: la de scale, como v1 (R-5 de TY-11)
        ("TIMESTAMP", {"scale": 3}, 3),
        ("TIMESTAMP(6) WITH TIME ZONE", {"scale": 0}, 0),
        # Sin ninguna de las dos, sin declarar (cada escritor pone su valor por defecto), aunque el nombre lleve (n): v1
        # no la leía
        ("TIMESTAMP(6)", {}, None),
        ("TIMESTAMP(3) WITH LOCAL TIME ZONE", {}, None),
    ],
)
def test_oracle_timestamp_fraction(source_type: str, kw: dict[str, Any], expected: int | None) -> None:
    column = CanonicalColumn("C", "C", source_type, "", True, None, "", 1, **kw)
    assert read_column("oracle", column).fsp == expected


def test_unknown_engine() -> None:
    with pytest.raises(KeyError):
        read_column("db2", CanonicalColumn("C", "C", "INT", "", True, None, "", 1))


@pytest.mark.parametrize("path", sorted(READERS_DIR.glob("*.py")), ids=lambda p: p.name)
def test_readers_do_not_import_v1(path: Path) -> None:
    """Los lectores describen el origen por sí mismos: no leen los mapas ni los transformers de v1."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules = [
        "." * node.level + (node.module or "") for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
    ] + [alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names]
    assert not [m for m in modules if "_compat" in m or "transformers" in m or "planner" in m]
