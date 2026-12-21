"""Escritor de tipos hacia PostgreSQL (R-3a de TY-11).

- Diferencial: cada tipo origen que conoce v1 hacia PostgreSQL (las claves de los textos, más tipos desconocidos), con
  variantes de atributos que la puerta no tiene (sin longitud, ``(MAX)``, fracciones, sin signo, PK…), da con el
  escritor lo mismo que el transformer de v1: columnas, avisos y tabla.
- Casos sueltos: ``ENUM`` con comillas y sin valores, tipo desconocido con un nombre raro.
- Independencia: los escritores no importan v1.
"""

from __future__ import annotations

import ast
import dataclasses

from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from util_bbdd.migrate._types.canonical import TypeKind
from util_bbdd.migrate._types.engine import type_writer
from util_bbdd.migrate._types.readers import read_column
from util_bbdd.migrate._types.writers import WriterOptions
from util_bbdd.migrate._types.writers._common import source_base
from util_bbdd.migrate._types.writers._messages_postgresql import MESSAGES
from util_bbdd.migrate._types.writers.postgresql import write
from util_bbdd.migrate.ir.models import CanonicalColumn, CanonicalTable
from util_bbdd.migrate.planner import MigrationPlanner
from util_bbdd.migrate.transformers._base_transformer import BaseTransformer
from util_bbdd.migrate.transformers.mariadb_to_postgresql import MariaDBToPostgreSQLTransformer
from util_bbdd.migrate.transformers.oracle_to_postgresql import OracleToPostgreSQLTransformer
from util_bbdd.migrate.transformers.sqlserver_to_postgresql import SQLServerToPostgreSQLTransformer

pytestmark = pytest.mark.unit

WRITERS_DIR = Path(__file__).resolve().parents[4] / "src" / "util_bbdd" / "migrate" / "_types" / "writers"
_FAMILY = {"oracle": "oracle", "mariadb": "mariadb", "mysql": "mariadb", "sqlserver": "sqlserver"}
#: Tipos que v1 no conoce hacia PostgreSQL y nombres con parámetros dentro.
_EXTRA: dict[str, list[str]] = {
    "oracle": [
        "TIMESTAMP(3)",
        "TIMESTAMP(9) WITH TIME ZONE",
        "TIMESTAMP(0) WITH LOCAL TIME ZONE",
        "INTERVAL DAY(3) TO SECOND(2)",
        "INTERVAL YEAR(4) TO MONTH",
        "JSON",
        "BOOLEAN",
        "SDO_GEOMETRY",
        "FOO",
    ],
    "mariadb": ["MULTIPOINT", "INET6", "int(10) unsigned", "varchar(20)", "FOO"],
    "sqlserver": ["JSON", "SQL_VARIANT", "HIERARCHYID", "FOO"],
}
#: Máximo que da el catálogo de MariaDB/MySQL a la familia TEXT/BLOB (``char_length``).
_MARIADB_SIZED = {
    "TINYTEXT": 255,
    "TEXT": 65535,
    "MEDIUMTEXT": 16777215,
    "LONGTEXT": 4294967295,
    "TINYBLOB": 255,
    "BLOB": 65535,
    "MEDIUMBLOB": 16777215,
    "LONGBLOB": 4294967295,
}
_LENGTHS = [{"char_length": n} for n in (1, 40, 255, 4000, 70000)]
_DECIMALS = [{"precision": p, "scale": s} for p, s in ((1, 0), (5, 0), (10, 0), (18, 0), (20, 0), (10, 2), (5, -2))]
_FRACTIONS = [{"fractional_precision": n} for n in (0, 3, 6, 9)]


def _variants(source: str, source_type: str) -> list[dict[str, Any]]:
    """Atributos del IR para ``source_type`` como los rellena el extractor (ver los dorados de IR), más ``{}``."""
    family = _FAMILY[source]
    base = source_base(family, source_type)
    bare = read_column(source, _column(1, source_type, {}))
    if family == "mariadb" and base in _MARIADB_SIZED:
        return [{"char_length": _MARIADB_SIZED[base]}, {}]
    if family == "sqlserver" and base in ("MONEY", "SMALLMONEY"):
        return [{"precision": 19 if base == "MONEY" else 10, "scale": 4}]
    if family == "sqlserver" and base in ("FLOAT", "REAL"):
        return [{"precision": 53 if base == "FLOAT" else 24}, {}]
    kind = bare.kind
    if kind in (TypeKind.TEXT, TypeKind.BINARY) and bare.length is None and not bare.unlimited:
        maximum = [{"char_length": -1}] if family == "sqlserver" and not bare.fixed else []
        return [{}, *_LENGTHS, *maximum]
    if kind is TypeKind.DECIMAL and family != "oracle" or base == "NUMBER":
        extra = [{"precision": 12, "scale": 2, "unsigned": True}] if family == "mariadb" else []
        return [{}, {"scale": 0}, *_DECIMALS, *extra]
    if kind is TypeKind.INTEGER and family == "mariadb":
        return [{}, {"unsigned": True}, {"display_width": 1}, {"display_width": 4, "unsigned": True}]
    if kind is TypeKind.BITS:
        return [{"precision": n} for n in (1, 3, 64)]
    if family == "oracle" and base.startswith("TIMESTAMP"):
        declared = source_type[source_type.find("(") + 1] if "(" in source_type else None
        if declared is not None:  # TIMESTAMP(n): escala y fracciones n, como el extractor
            return [{"scale": int(declared), "fractional_precision": int(declared)}]
        return [{}, *({"scale": n, "fractional_precision": n} for n in (0, 3, 6, 9))]
    if family == "oracle" and base.startswith("INTERVAL"):
        return [{}, {"precision": 2, "scale": 6}, {"precision": 9, "scale": 0}]
    if kind in (TypeKind.DATETIME, TypeKind.TIME):
        return [{}, *_FRACTIONS]
    if kind in (TypeKind.ENUM, TypeKind.SET) or base in ("ENUM", "SET"):
        return [{"enum_values": ["a", "b"]}, {}]
    return [{}]


def _transformer(source: str, number_fallback: str = "DOUBLE PRECISION") -> BaseTransformer:
    if source == "oracle":
        return OracleToPostgreSQLTransformer(number_fallback=number_fallback)
    if source == "sqlserver":
        return SQLServerToPostgreSQLTransformer()
    return MariaDBToPostgreSQLTransformer()


def _table(name: str, columns: list[CanonicalColumn], primary_key: list[str]) -> CanonicalTable:
    for column in columns:
        column.is_primary_key = column.name in primary_key
    return CanonicalTable(
        name=name,
        original_name=name,
        schema="S",
        columns=columns,
        primary_key=primary_key,
        indexes=[],
        foreign_keys=[],
        comment="",
        warnings=[],
    )


def _column(index: int, source_type: str, attrs: dict[str, Any]) -> CanonicalColumn:
    name = f"C{index:03d}"
    return CanonicalColumn(name, name, source_type, "", True, None, "", index, **attrs)


def _tables(source: str) -> list[CanonicalTable]:
    """Una tabla con cada tipo origen en cada variante, tablas con un ``NUMBER`` como PK (Oracle) y un nombre largo."""
    family = _FAMILY[source]
    types = [key for fam, key in MESSAGES if fam == family] + _EXTRA[family]
    cases = [(t, attrs) for t in types for attrs in _variants(source, t)]
    tables = [_table("T", [_column(i, t, attrs) for i, (t, attrs) in enumerate(cases, 1)], [])]
    if family == "oracle":
        for v, attrs in enumerate([{}, {"scale": 0}, {"precision": 10, "scale": 0}, {"precision": 38, "scale": 2}]):
            tables.append(_table(f"PK{v}", [_column(1, "NUMBER", attrs), _column(2, "VARCHAR2", {})], ["C001"]))
    # Nombre de columna que no cabe en PostgreSQL (63): el aviso de identificador va antes que los de tipo.
    tables.append(_table("LARGO", [_column(1, "NVARCHAR2" if family == "oracle" else "TINYINT", {})], []))
    tables[-1].columns[0].name = "X" * 70
    return tables


def _snapshot(tables: list[CanonicalTable]) -> list[dict[str, Any]]:
    return [dataclasses.asdict(t) for t in tables]


@pytest.mark.parametrize("source", ["oracle", "mariadb", "mysql", "sqlserver"])
@pytest.mark.parametrize("fallback", ["DOUBLE", "NUMERIC", "DECIMAL(38,10)"])
def test_writer_matches_v1(source: str, fallback: str) -> None:
    if source != "oracle" and fallback != "DOUBLE":
        pytest.skip("number_fallback solo cambia el NUMBER de Oracle")
    number_fallback = MigrationPlanner.number_fallback_choices("postgresql")[fallback]
    options = WriterOptions(number_fallback=number_fallback, numeric_fallback="DECIMAL(38,10)")
    writer = type_writer("v2", source, "postgresql", options)
    assert writer is not None
    v1 = _transformer(source, number_fallback)
    v2 = _transformer(source, number_fallback)
    v2.use_type_writer(writer)
    tables = _tables(source)
    expected = _snapshot(v1.transform(deepcopy(tables)))
    actual = _snapshot(v2.transform(deepcopy(tables)))
    differ = [
        (table["name"], column_v1["source_type"], column_v1, column_v2)
        for t1, table in zip(expected, actual, strict=True)
        for column_v1, column_v2 in zip(t1["columns"], table["columns"], strict=True)
        if column_v1 != column_v2
    ]
    assert not differ, differ[:3]
    assert actual == expected
    assert len(tables[0].columns) > 100  # las variantes llegan a la tabla


def _write(source: str, column: CanonicalColumn) -> Any:
    writer = type_writer(
        "v2", source, "postgresql", WriterOptions(number_fallback="DOUBLE PRECISION", numeric_fallback="NUMERIC")
    )
    assert writer is not None
    return write(read_column(source, column), column, writer.caps, writer.options, source_engine=source, table="T")


def test_enum_values_with_quotes_do_not_reach_the_type() -> None:
    result = _write("mariadb", _column(1, "ENUM", {"enum_values": ["it's", 'a "b"']}))
    assert result.target_type == "TEXT"
    assert result.warnings[0].proposals == ("TEXT", "CREATE TYPE name AS ENUM (...)")


def test_enum_without_values_keeps_its_message() -> None:
    """Sin valores el lector no puede crear un ENUM (``UNKNOWN``), pero el tipo es conocido: texto y aviso de ENUM."""
    result = _write("mariadb", _column(1, "ENUM", {}))
    assert result.target_type == "TEXT"
    assert result.warnings[0].message.startswith("ENUM mapeado a TEXT")


def test_unknown_type_with_odd_name() -> None:
    result = _write("sqlserver", _column(1, "foo  bar(x)", {}))
    assert result.target_type == "TEXT"
    assert result.ddl_comment == "-- AVISO: tipo SQL Server 'foo  bar(x)' desconocido → TEXT"
    assert result.warnings[0].severity == "WARNING"


def test_text_without_length() -> None:
    assert _write("oracle", _column(1, "VARCHAR2", {})).target_type == "VARCHAR(255)"
    assert _write("sqlserver", _column(1, "NCHAR", {})).target_type == "CHAR(1)"


@pytest.mark.parametrize("path", sorted(WRITERS_DIR.glob("*.py")), ids=lambda p: p.name)
def test_writers_do_not_import_v1(path: Path) -> None:
    """Los escritores deciden con el ``CanonicalType`` y sus propios textos: no leen los mapas ni los transformers."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules = [
        "." * node.level + (node.module or "") for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
    ] + [alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names]
    assert not [m for m in modules if "_compat" in m or "transformers" in m or "planner" in m]
