"""Especificación ejecutable para R-2 de TY-11: sonda del origen → ``CanonicalType`` esperado.

Los lectores de R-2 (``migrate/_types/readers``) convierten cada columna del IR en un ``CanonicalType`` y tienen que
dar exactamente estos para las sondas de la puerta (``_gate.PROBES`` y las gemelas de ``_gate.TWINS``). Además, cada
entrada es una sonda real, cada concepto tiene al menos una y cada ``TypeKind`` tiene un ejemplo.

Decisiones que deja escritas (para que R-2 no las redescubra):

- El lector describe el origen; no elige el destino. ``NUMBER(9,0)`` de Oracle es un decimal de 9 dígitos sin
  decimales, no un entero (el destino decide); ``RAW(16)`` es binario de 16 bytes, no un UUID; ``TINYINT(1)`` de
  MariaDB/MySQL es un entero de 1 byte con ancho 1, no un booleano.
- ``DATE`` de Oracle es fecha **con hora** (sin decimales).
- ``TINYINT`` de SQL Server es sin signo (0 a 255).
- Lo que el IR no trae no se inventa (R-2): unas fracciones que no llegan quedan sin declarar (``fsp=None``; el
  extractor ya rellena las de por defecto, y v1 distingue ``DATETIME`` de ``DATETIME(0)``); la unidad de ``VARCHAR2``/``CHAR`` de Oracle y de ``VARCHAR``/``CHAR`` de
  SQL Server queda sin declarar (D-1), y el ``JSON`` de MariaDB, que llega como ``LONGTEXT``, es texto ilimitado (D-2).
- ``INTERVAL`` de PostgreSQL es un intervalo general (D-3); ``FLOAT(p)`` de Oracle, coma flotante de 8 bytes (D-4);
  ``TINYTEXT``/``TEXT``/``MEDIUMTEXT`` conservan su máximo en bytes y ``LONGTEXT`` es ilimitado (D-5); ``ROWVERSION``
  es binario fijo de 8 bytes (D-6); ``ARRAY`` y ``USER-DEFINED`` de PostgreSQL son desconocidos (D-7).
- ``TIMESTAMP`` de MariaDB/MySQL y ``TIMESTAMP WITH TIME ZONE`` de PostgreSQL guardan un instante y lo muestran en la
  zona de la sesión (``time_zone="local"``); ``DATETIMEOFFSET`` y ``TIMESTAMP WITH TIME ZONE`` de Oracle guardan el
  desfase (``"offset"``).
"""

from __future__ import annotations

from typing import Any

import pytest

from util_bbdd.migrate._types import CanonicalType, TypeKind
from util_bbdd.migrate._types.readers import read_column
from util_bbdd.migrate.ir.models import CanonicalColumn

from .. import _gate

pytestmark = pytest.mark.unit

K = TypeKind


def _t(kind: TypeKind, source_type: str, **kwargs: Any) -> CanonicalType:
    return CanonicalType(kind, source_type=source_type, **kwargs)


#: (concepto, origen, tipo origen, atributos de la sonda, tipo canónico esperado).
SPEC: list[tuple[str, str, str, dict[str, Any], CanonicalType]] = [
    (
        "texto variable",
        "mariadb",
        "VARCHAR",
        {"char_length": 100},
        _t(K.TEXT, "VARCHAR", length=100, length_unit="CHAR"),
    ),
    (
        "texto variable",
        "postgresql",
        "CHARACTER VARYING",
        {"char_length": 20000},
        _t(K.TEXT, "CHARACTER VARYING", length=20000, length_unit="CHAR"),
    ),
    (
        "texto nacional variable",
        "sqlserver",
        "NVARCHAR",
        {"char_length": 100},
        _t(K.TEXT, "NVARCHAR", length=100, length_unit="CHAR", national=True),
    ),
    ("texto variable", "oracle", "VARCHAR2", {"char_length": 100}, _t(K.TEXT, "VARCHAR2", length=100)),
    ("texto variable", "sqlserver", "VARCHAR", {"char_length": 8000}, _t(K.TEXT, "VARCHAR", length=8000)),
    ("texto sin límite", "oracle", "CLOB", {}, _t(K.TEXT, "CLOB", unlimited=True)),
    (
        "texto sin límite",
        "mariadb",
        "TEXT",
        {"char_length": 65535},
        _t(K.TEXT, "TEXT", length=65535, length_unit="BYTE"),
    ),
    ("texto sin límite", "mariadb", "LONGTEXT", {"char_length": 4294967295}, _t(K.TEXT, "LONGTEXT", unlimited=True)),
    ("texto sin límite", "sqlserver", "NTEXT", {}, _t(K.TEXT, "NTEXT", unlimited=True, national=True)),
    ("texto sin límite", "oracle", "NCLOB", {}, _t(K.TEXT, "NCLOB", unlimited=True, national=True)),
    (
        "texto sin límite",
        "sqlserver",
        "NVARCHAR",
        {"char_length": -1},
        _t(K.TEXT, "NVARCHAR", unlimited=True, national=True),
    ),
    ("texto sin límite", "postgresql", "TEXT", {}, _t(K.TEXT, "TEXT", unlimited=True)),
    ("texto sin límite", "postgresql", "CHARACTER VARYING", {}, _t(K.TEXT, "CHARACTER VARYING", unlimited=True)),
    (
        "texto fijo",
        "postgresql",
        "CHARACTER",
        {"char_length": 10},
        _t(K.TEXT, "CHARACTER", length=10, length_unit="CHAR", fixed=True),
    ),
    ("binario variable", "oracle", "RAW", {"char_length": 100}, _t(K.BINARY, "RAW", length=100)),
    ("binario variable", "postgresql", "BYTEA", {}, _t(K.BINARY, "BYTEA", unlimited=True)),
    ("binario fijo", "sqlserver", "BINARY", {"char_length": 16}, _t(K.BINARY, "BINARY", length=16, fixed=True)),
    ("binario sin límite", "oracle", "BLOB", {}, _t(K.BINARY, "BLOB", unlimited=True)),
    (
        "entero",
        "mariadb",
        "INT",
        {"precision": 10, "display_width": 11},
        _t(K.INTEGER, "INT", byte_size=4, display_width=11),
    ),
    (
        "entero",
        "mariadb",
        "MEDIUMINT",
        {"precision": 7, "display_width": 9, "unsigned": True},
        _t(K.INTEGER, "MEDIUMINT", byte_size=3, display_width=9, unsigned=True),
    ),
    ("entero", "sqlserver", "TINYINT", {"precision": 3}, _t(K.INTEGER, "TINYINT", byte_size=1, unsigned=True)),
    ("entero", "postgresql", "BIGINT", {"precision": 64}, _t(K.INTEGER, "BIGINT", byte_size=8)),
    ("entero", "oracle", "NUMBER", {"precision": 9, "scale": 0}, _t(K.DECIMAL, "NUMBER", precision=9, scale=0)),
    (
        "decimal",
        "postgresql",
        "NUMERIC",
        {"precision": 12, "scale": 2},
        _t(K.DECIMAL, "NUMERIC", precision=12, scale=2),
    ),
    ("decimal", "oracle", "NUMBER", {"precision": 5, "scale": -2}, _t(K.DECIMAL, "NUMBER", precision=5, scale=-2)),
    ("decimal", "oracle", "NUMBER", {}, _t(K.DECIMAL, "NUMBER")),
    ("coma flotante", "oracle", "BINARY_FLOAT", {}, _t(K.FLOAT, "BINARY_FLOAT", byte_size=4)),
    ("coma flotante", "oracle", "FLOAT", {"precision": 126}, _t(K.FLOAT, "FLOAT", byte_size=8, precision=126)),
    ("coma flotante", "mariadb", "FLOAT", {"precision": 12}, _t(K.FLOAT, "FLOAT", byte_size=4)),
    (
        "coma flotante",
        "postgresql",
        "DOUBLE PRECISION",
        {"precision": 53},
        _t(K.FLOAT, "DOUBLE PRECISION", byte_size=8),
    ),
    ("booleano", "postgresql", "BOOLEAN", {}, _t(K.BOOLEAN, "BOOLEAN")),
    ("booleano", "sqlserver", "BIT", {}, _t(K.BOOLEAN, "BIT")),
    (
        "booleano",
        "mariadb",
        "TINYINT",
        {"precision": 3, "display_width": 1},
        _t(K.INTEGER, "TINYINT", byte_size=1, display_width=1),
    ),
    ("fecha", "postgresql", "DATE", {}, _t(K.DATE, "DATE")),
    ("fecha con hora", "oracle", "DATE", {}, _t(K.DATETIME, "DATE", fsp=0, time_zone="none")),
    ("fecha con hora", "mariadb", "DATETIME", {}, _t(K.DATETIME, "DATETIME", time_zone="none")),
    (
        "fecha con hora",
        "sqlserver",
        "DATETIME",
        {"fractional_precision": 3},
        _t(K.DATETIME, "DATETIME", fsp=3, time_zone="none"),
    ),
    (
        "fecha con hora",
        "sqlserver",
        "DATETIME2",
        {"fractional_precision": 7},
        _t(K.DATETIME, "DATETIME2", fsp=7, time_zone="none"),
    ),
    (
        "fecha con hora",
        "postgresql",
        "TIMESTAMP WITHOUT TIME ZONE",
        {"fractional_precision": 6},
        _t(K.DATETIME, "TIMESTAMP WITHOUT TIME ZONE", fsp=6, time_zone="none"),
    ),
    (
        "fecha con hora",
        "oracle",
        "TIMESTAMP(9)",
        {"scale": 9, "fractional_precision": 9},
        _t(K.DATETIME, "TIMESTAMP(9)", fsp=9, time_zone="none"),
    ),
    (
        "fecha con hora y zona",
        "oracle",
        "TIMESTAMP(6) WITH TIME ZONE",
        {"scale": 6, "fractional_precision": 6},
        _t(K.DATETIME, "TIMESTAMP(6) WITH TIME ZONE", fsp=6, time_zone="offset"),
    ),
    (
        "fecha con hora y zona",
        "oracle",
        "TIMESTAMP(6) WITH LOCAL TIME ZONE",
        {"scale": 6, "fractional_precision": 6},
        _t(K.DATETIME, "TIMESTAMP(6) WITH LOCAL TIME ZONE", fsp=6, time_zone="local"),
    ),
    ("fecha con hora y zona", "mariadb", "TIMESTAMP", {}, _t(K.DATETIME, "TIMESTAMP", time_zone="local")),
    (
        "fecha con hora y zona",
        "sqlserver",
        "DATETIMEOFFSET",
        {"fractional_precision": 7},
        _t(K.DATETIME, "DATETIMEOFFSET", fsp=7, time_zone="offset"),
    ),
    (
        "fecha con hora y zona",
        "postgresql",
        "TIMESTAMP WITH TIME ZONE",
        {"fractional_precision": 6},
        _t(K.DATETIME, "TIMESTAMP WITH TIME ZONE", fsp=6, time_zone="local"),
    ),
    ("hora", "mariadb", "TIME", {}, _t(K.TIME, "TIME", time_zone="none")),
    (
        "hora",
        "postgresql",
        "TIME WITH TIME ZONE",
        {"fractional_precision": 6},
        _t(K.TIME, "TIME WITH TIME ZONE", fsp=6, time_zone="offset"),
    ),
    (
        "intervalo",
        "oracle",
        "INTERVAL DAY(2) TO SECOND(6)",
        {"precision": 2, "scale": 6},
        _t(K.INTERVAL_DAY_SECOND, "INTERVAL DAY(2) TO SECOND(6)", precision=2, fsp=6),
    ),
    (
        "intervalo",
        "oracle",
        "INTERVAL YEAR(2) TO MONTH",
        {"precision": 2},
        _t(K.INTERVAL_YEAR_MONTH, "INTERVAL YEAR(2) TO MONTH", precision=2),
    ),
    ("intervalo", "postgresql", "INTERVAL", {}, _t(K.INTERVAL, "INTERVAL")),
    ("año", "mariadb", "YEAR", {}, _t(K.YEAR, "YEAR")),
    ("UUID", "postgresql", "UUID", {}, _t(K.UUID, "UUID")),
    ("UUID", "sqlserver", "UNIQUEIDENTIFIER", {}, _t(K.UUID, "UNIQUEIDENTIFIER")),
    ("UUID", "oracle", "RAW", {"char_length": 16}, _t(K.BINARY, "RAW", length=16)),
    ("JSON", "postgresql", "JSONB", {}, _t(K.JSON, "JSONB", binary_json=True)),
    ("JSON", "mariadb", "JSON", {}, _t(K.JSON, "JSON")),
    ("XML", "postgresql", "XML", {}, _t(K.XML, "XML")),
    ("ENUM y SET", "mariadb", "ENUM", {"enum_values": ["a", "b"]}, _t(K.ENUM, "ENUM", values=("a", "b"))),
    ("ENUM y SET", "mariadb", "SET", {"enum_values": ["x", "y"]}, _t(K.SET, "SET", values=("x", "y"))),
    ("moneda", "sqlserver", "MONEY", {"precision": 19, "scale": 4}, _t(K.MONEY, "MONEY", precision=19, scale=4)),
    ("moneda", "postgresql", "MONEY", {}, _t(K.MONEY, "MONEY")),
    ("cadena de bits", "mariadb", "BIT", {"precision": 3}, _t(K.BITS, "BIT", length=3, fixed=True)),
    ("cadena de bits", "postgresql", "BIT", {"char_length": 70}, _t(K.BITS, "BIT", length=70, fixed=True)),
    ("cadena de bits", "postgresql", "BIT VARYING", {"char_length": 10}, _t(K.BITS, "BIT VARYING", length=10)),
    ("red y otros", "postgresql", "INET", {}, _t(K.NETWORK, "INET")),
    ("red y otros", "oracle", "ROWID", {}, _t(K.ROWID, "ROWID")),
    ("red y otros", "mariadb", "GEOMETRY", {}, _t(K.SPATIAL, "GEOMETRY")),
    ("red y otros", "oracle", "SDO_GEOMETRY", {}, _t(K.SPATIAL, "SDO_GEOMETRY")),
    ("red y otros", "sqlserver", "SQL_VARIANT", {}, _t(K.UNKNOWN, "SQL_VARIANT")),
    ("red y otros", "postgresql", "FOO", {}, _t(K.UNKNOWN, "FOO")),
    ("red y otros", "sqlserver", "ROWVERSION", {}, _t(K.BINARY, "ROWVERSION", length=8, fixed=True)),
    ("gemelas", "sqlserver", "TIMESTAMP", {}, _t(K.BINARY, "TIMESTAMP", length=8, fixed=True)),
    ("gemelas", "mariadb", "TINYTEXT", {"char_length": 255}, _t(K.TEXT, "TINYTEXT", length=255, length_unit="BYTE")),
    ("gemelas", "postgresql", "ARRAY", {}, _t(K.UNKNOWN, "ARRAY")),
    ("gemelas", "postgresql", "USER-DEFINED", {}, _t(K.UNKNOWN, "USER-DEFINED")),
]

_ALL_PROBES = {**_gate.PROBES, **_gate.TWINS}


def _column(source_type: str, kw: dict[str, Any]) -> CanonicalColumn:
    return CanonicalColumn("C", "C", source_type, "", True, None, "", 1, **kw)


@pytest.mark.parametrize(("concept", "source", "source_type", "kw", "expected"), SPEC)
def test_spec_entry_is_a_gate_probe(
    concept: str, source: str, source_type: str, kw: dict[str, Any], expected: CanonicalType
) -> None:
    assert (source_type, kw) in _ALL_PROBES[concept][source]
    assert expected.source_type == source_type


@pytest.mark.parametrize(("concept", "source", "source_type", "kw", "expected"), SPEC)
def test_reader_matches_spec(
    concept: str, source: str, source_type: str, kw: dict[str, Any], expected: CanonicalType
) -> None:
    assert read_column(source, _column(source_type, kw)) == expected
    if source == "mariadb":
        assert read_column("mysql", _column(source_type, kw)) == expected


def test_every_concept_has_a_spec() -> None:
    assert {concept for concept, *_ in SPEC} == set(_ALL_PROBES)


def test_spec_kinds_cover_type_kind() -> None:
    """Cada ``TypeKind`` tiene al menos un ejemplo (``DATE`` incluido): no hay conceptos sin sonda."""
    assert {entry[-1].kind for entry in SPEC} == set(TypeKind)
