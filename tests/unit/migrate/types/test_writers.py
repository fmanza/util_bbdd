"""Escritores de tipos (R-3 de TY-11) y escritor propio de cada transformer (R-5).

- Diferencial: cada tipo origen con texto hacia el destino (las claves de los textos, más tipos desconocidos), con
  las variantes de atributos que dan los extractores y la puerta no combina (sin longitud, ``(MAX)``, longitudes que no
  caben, fracciones, sin signo, PK…), da con el escritor propio del transformer (sus opciones de constructor) lo mismo
  que con el del planificador con esas opciones: columnas, avisos y tabla. Hasta R-5 la referencia era v1 (D-2).
  Las variantes respetan lo que el catálogo de cada origen puede dar (un ``CHAR`` de Oracle no pasa de 2000; ver
  ``NOTAS.md`` de la sesión, «Equivalencia: qué cubre»).
- Casos sueltos: ``ENUM`` con comillas y sin valores, tipo desconocido con un nombre raro, texto sin longitud.
- Independencia: los escritores no importan v1.
"""

from __future__ import annotations

import ast
import dataclasses
import importlib

from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from util_bbdd.migrate._types.canonical import TypeKind
from util_bbdd.migrate._types.engine import V2_TARGETS, type_writer
from util_bbdd.migrate._types.readers import read_column
from util_bbdd.migrate._types.writers import WRITERS, ColumnType, WriterOptions
from util_bbdd.migrate._types.writers._common import Message, source_base
from util_bbdd.migrate.ir.models import CanonicalColumn, CanonicalTable
from util_bbdd.migrate.planner import MigrationPlanner
from util_bbdd.migrate.transformers._base_transformer import BaseTransformer
from util_bbdd.migrate.transformers.mariadb_to_oracle import MariaDBToOracleTransformer
from util_bbdd.migrate.transformers.mariadb_to_postgresql import MariaDBToPostgreSQLTransformer
from util_bbdd.migrate.transformers.mariadb_to_sqlserver import MariaDBToSQLServerTransformer
from util_bbdd.migrate.transformers.oracle_to_mariadb import OracleToMariaDBTransformer
from util_bbdd.migrate.transformers.oracle_to_postgresql import OracleToPostgreSQLTransformer
from util_bbdd.migrate.transformers.oracle_to_sqlserver import OracleToSQLServerTransformer
from util_bbdd.migrate.transformers.postgresql_to_mariadb import PostgreSQLToMariaDBTransformer
from util_bbdd.migrate.transformers.postgresql_to_oracle import PostgreSQLToOracleTransformer
from util_bbdd.migrate.transformers.postgresql_to_sqlserver import PostgreSQLToSQLServerTransformer
from util_bbdd.migrate.transformers.sqlserver_to_mariadb import SQLServerToMariaDBTransformer
from util_bbdd.migrate.transformers.sqlserver_to_oracle import SQLServerToOracleTransformer
from util_bbdd.migrate.transformers.sqlserver_to_postgresql import SQLServerToPostgreSQLTransformer

pytestmark = pytest.mark.unit

WRITERS_DIR = Path(__file__).resolve().parents[4] / "src" / "util_bbdd" / "migrate" / "_types" / "writers"
_FAMILY = {"mysql": "mariadb"}
_ENGINES = ("oracle", "mariadb", "mysql", "sqlserver", "postgresql")


def _to_mariadb(source: str) -> Callable[[WriterOptions], BaseTransformer]:
    if source == "oracle":
        return lambda o: OracleToMariaDBTransformer(o.number_fallback, o.charset, o.int_display_width)
    if source == "sqlserver":
        return lambda o: SQLServerToMariaDBTransformer(charset=o.charset)
    return lambda o: PostgreSQLToMariaDBTransformer(numeric_fallback=o.numeric_fallback, charset=o.charset)


def _to_oracle(source: str) -> Callable[[WriterOptions], BaseTransformer]:
    def factory(options: WriterOptions) -> BaseTransformer:
        if source == "postgresql":
            transformer: Any = PostgreSQLToOracleTransformer(numeric_fallback=options.numeric_fallback)
        else:
            transformer = SQLServerToOracleTransformer() if source == "sqlserver" else MariaDBToOracleTransformer()
        semantics, size = options.oracle_length_semantics, options.oracle_max_string_size
        result: BaseTransformer = transformer.configure_oracle_text(length_semantics=semantics, max_string_size=size)
        return result

    return factory


#: (origen, destino) → transformer con las opciones del planificador (fallbacks ya resueltos para el destino).
_TRANSFORMERS: dict[tuple[str, str], Callable[[WriterOptions], BaseTransformer]] = {
    ("oracle", "postgresql"): lambda o: OracleToPostgreSQLTransformer(number_fallback=o.number_fallback),
    ("mariadb", "postgresql"): lambda _o: MariaDBToPostgreSQLTransformer(),
    ("mysql", "postgresql"): lambda _o: MariaDBToPostgreSQLTransformer(),
    ("sqlserver", "postgresql"): lambda _o: SQLServerToPostgreSQLTransformer(),
    ("oracle", "sqlserver"): lambda o: OracleToSQLServerTransformer(number_fallback=o.number_fallback),
    ("mariadb", "sqlserver"): lambda _o: MariaDBToSQLServerTransformer(),
    ("mysql", "sqlserver"): lambda _o: MariaDBToSQLServerTransformer(),
    ("postgresql", "sqlserver"): lambda o: PostgreSQLToSQLServerTransformer(numeric_fallback=o.numeric_fallback),
    **{(s, t): _to_mariadb(s) for t in ("mariadb", "mysql") for s in ("oracle", "sqlserver", "postgresql")},
    **{(s, "oracle"): _to_oracle(s) for s in ("mariadb", "mysql", "sqlserver", "postgresql")},
}
#: Charset y display width de INT que cambian algo hacia MariaDB/MySQL (además de los por defecto, utf8mb4 y 11).
_MARIADB_OPTIONS = [{"charset": "latin1", "int_display_width": 0}, {"charset": "utf8mb3", "int_display_width": 4}]
#: ``MAX_STRING_SIZE`` y semántica de longitud hacia Oracle (además de los por defecto, 4000 y CHAR).
_ORACLE_OPTIONS = [
    {"oracle_max_string_size": 32767},
    {"oracle_length_semantics": "BYTE"},
    {"oracle_max_string_size": 32767, "oracle_length_semantics": "BYTE"},
]
#: Tipos que v1 no conoce en algún destino y nombres con parámetros dentro o en minúsculas.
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
    "postgresql": ["character varying", "INT4", "FOO"],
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
#: Longitud máxima que puede declarar el origen (sin entrada: sin máximo que importe aquí).
_MAX_LENGTH: dict[tuple[str, str], int] = {
    ("oracle", "CHAR"): 2000,
    ("oracle", "NCHAR"): 1000,
    ("oracle", "NVARCHAR2"): 16383,
    ("oracle", "VARCHAR2"): 32767,
    ("oracle", "VARCHAR"): 32767,
    ("oracle", "RAW"): 32767,
    ("mariadb", "CHAR"): 255,
    ("mariadb", "BINARY"): 255,
    ("mariadb", "VARCHAR"): 65535,
    ("mariadb", "VARBINARY"): 65535,
    **{("sqlserver", t): 8000 for t in ("CHAR", "VARCHAR", "BINARY", "VARBINARY")},
    **{("sqlserver", t): 4000 for t in ("NCHAR", "NVARCHAR")},
}
_LENGTHS = (1, 40, 255, 1000, 1001, 2000, 4000, 4001, 8000, 8001, 8191, 8192, 16383, 32767, 65535, 70000)
_DECIMALS = [
    {"precision": p, "scale": s}
    for p, s in ((1, 0), (2, 0), (3, 0), (4, 0), (5, 0), (9, 0), (10, 0), (18, 0), (19, 0), (20, 0), (10, 2), (5, -2))
]
_FRACTIONS = [{"fractional_precision": n} for n in (0, 3, 6, 9)]


def _family(source: str) -> str:
    return _FAMILY.get(source, source)


def _messages(target: str) -> dict[tuple[str, str], Message]:
    module = importlib.import_module(f"util_bbdd.migrate._types.writers._messages_{target}")
    messages: dict[tuple[str, str], Message] = module.MESSAGES
    return messages


def _column(index: int, source_type: str, attrs: dict[str, Any]) -> CanonicalColumn:
    name = f"C{index:03d}"
    return CanonicalColumn(name, name, source_type, "", True, None, "", index, **attrs)


def _variants(source: str, source_type: str) -> list[dict[str, Any]]:
    """Atributos del IR para ``source_type`` como los rellena el extractor (ver los dorados de IR), más ``{}``."""
    family = _family(source)
    base = source_base(family, source_type)
    bare = read_column(source, _column(1, source_type, {}))
    if family == "mariadb" and base in _MARIADB_SIZED:
        return [{"char_length": _MARIADB_SIZED[base]}, {}]
    if family == "sqlserver" and base in ("MONEY", "SMALLMONEY"):
        return [{"precision": 19 if base == "MONEY" else 10, "scale": 4}]
    if family == "sqlserver" and base in ("FLOAT", "REAL"):
        return [{"precision": 53 if base == "FLOAT" else 24}, {}]
    kind = bare.kind
    if family == "mariadb" and kind is TypeKind.BITS:
        return [{"precision": n} for n in (1, 3, 64)]
    if read_column(source, _column(1, source_type, {"char_length": 40})).length == 40 and bare.length is None:
        maximum = _MAX_LENGTH.get((family, base), 10_485_760)
        lengths = [{"char_length": n} for n in _LENGTHS if n <= maximum]
        unlimited = [{"char_length": -1}] if family == "sqlserver" and not bare.fixed else []
        return [{}, *lengths, *unlimited]
    if kind is TypeKind.DECIMAL and family != "oracle" or base == "NUMBER":
        extra = [{"precision": 12, "scale": 2, "unsigned": True}] if family == "mariadb" else []
        return [{}, {"scale": 0}, *_DECIMALS, *extra]
    if kind is TypeKind.INTEGER and family == "mariadb":
        return [{}, {"unsigned": True}, {"display_width": 1}, {"display_width": 4, "unsigned": True}]
    if family == "oracle" and base.startswith("TIMESTAMP"):
        declared = source_type[source_type.find("(") + 1] if "(" in source_type else None
        if declared is not None:  # TIMESTAMP(n): escala y fracciones n, como el extractor
            return [{"scale": int(declared), "fractional_precision": int(declared)}]
        return [{}, *({"scale": n, "fractional_precision": n} for n in (0, 3, 6, 9))]
    if family == "oracle" and base.startswith("INTERVAL"):
        return [{}, {"precision": 2, "scale": 6}, {"precision": 9, "scale": 0}]
    if kind in (TypeKind.DATETIME, TypeKind.TIME, TypeKind.INTERVAL):
        return [{}, *_FRACTIONS]
    if kind in (TypeKind.ENUM, TypeKind.SET) or base in ("ENUM", "SET"):
        return [{"enum_values": ["a", "b"]}, {}]
    return [{}]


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


def _tables(source: str, target: str) -> list[CanonicalTable]:
    """Una tabla con cada tipo origen en cada variante, tablas con un ``NUMBER`` como PK (Oracle) y un nombre largo."""
    family = _family(source)
    types = [key for fam, key in _messages(_family(target)) if fam == family] + _EXTRA[family]
    cases = [(t, attrs) for t in types for attrs in _variants(source, t)]
    tables = [_table("T", [_column(i, t, attrs) for i, (t, attrs) in enumerate(cases, 1)], [])]
    if family == "oracle":
        for v, attrs in enumerate([{}, {"scale": 0}, {"precision": 10, "scale": 0}, {"precision": 38, "scale": 2}]):
            tables.append(_table(f"PK{v}", [_column(1, "NUMBER", attrs), _column(2, "VARCHAR2", {})], ["C001"]))
    # Nombre de columna que no cabe en el destino: el aviso de identificador va antes que los de tipo.
    long_type = {"oracle": "NVARCHAR2", "postgresql": "CHARACTER VARYING"}.get(family, "VARCHAR")
    tables.append(_table("LARGO", [_column(1, long_type, {"char_length": 9000})], []))
    tables[-1].columns[0].name = "X" * 140
    return tables


def _snapshot(tables: list[CanonicalTable]) -> list[dict[str, Any]]:
    return [dataclasses.asdict(t) for t in tables]


def _cases() -> list[Any]:
    """``(origen, destino, opciones)``: fallbacks, charset y display width solo varían donde cambian algo."""
    cases = []
    for source, target in _TRANSFORMERS:
        number = MigrationPlanner.number_fallback_choices(target)
        numeric = MigrationPlanner.numeric_fallback_choices(target)
        first = WriterOptions(
            number_fallback=next(iter(number.values())), numeric_fallback=next(iter(numeric.values()))
        )
        options = [first]
        if source == "oracle":
            options = [dataclasses.replace(first, number_fallback=number[n]) for n in number]
        elif source == "postgresql":
            options = [dataclasses.replace(first, numeric_fallback=numeric[n]) for n in numeric]
        if target in ("mariadb", "mysql"):
            options += [dataclasses.replace(first, **extra) for extra in _MARIADB_OPTIONS]
        if target == "oracle":
            options += [dataclasses.replace(first, **extra) for extra in _ORACLE_OPTIONS]
        cases += [
            pytest.param(
                source,
                target,
                o,
                id=f"{source}-{target}-{o.number_fallback}-{o.numeric_fallback}-{o.charset}-{o.oracle_max_string_size}{o.oracle_length_semantics}",
            )
            for o in options
        ]
    return cases


def test_every_v2_target_is_compared() -> None:
    assert {t for _s, t in _TRANSFORMERS} == set(V2_TARGETS)
    assert {s for s, t in _TRANSFORMERS if t == "sqlserver"} == set(_ENGINES) - {"sqlserver"}
    # Entre MariaDB y MySQL no hay escritor (el tipo completo pasa tal cual).
    assert {s for s, t in _TRANSFORMERS if t == "mysql"} == set(_ENGINES) - {"mariadb", "mysql"}
    assert {s for s, t in _TRANSFORMERS if t == "oracle"} == set(_ENGINES) - {"oracle"}


@pytest.mark.parametrize(("source", "target", "options"), _cases())
def test_own_writer_matches_the_planner_writer(source: str, target: str, options: WriterOptions) -> None:
    """D-2 de R-5: el transformer sin planificador (escritor propio con sus opciones) da lo mismo que con el escritor
    que le pasaría el planificador con esas opciones."""
    writer = type_writer(source, target, options)
    assert writer is not None
    own = _TRANSFORMERS[source, target](options)
    planned = _TRANSFORMERS[source, target](options)
    planned.use_type_writer(writer)
    tables = _tables(source, target)
    expected = _snapshot(own.transform(deepcopy(tables)))
    actual = _snapshot(planned.transform(deepcopy(tables)))
    differ = [
        (table["name"], column_own["source_type"], column_own, column_planned)
        for t1, table in zip(expected, actual, strict=True)
        for column_own, column_planned in zip(t1["columns"], table["columns"], strict=True)
        if column_own != column_planned
    ]
    assert not differ, differ[:3]
    assert actual == expected
    assert len(tables[0].columns) > 100  # las variantes llegan a la tabla


def _write(source: str, target: str, column: CanonicalColumn) -> ColumnType:
    options = WriterOptions(number_fallback="DOUBLE PRECISION", numeric_fallback="NUMERIC(38,10)")
    writer = type_writer(source, target, options)
    assert writer is not None
    canonical = read_column(source, column)
    return WRITERS[writer.caps.family](canonical, column, writer.caps, writer.options, source_engine=source, table="T")


@pytest.mark.parametrize(("target", "expected"), [("postgresql", "TEXT"), ("sqlserver", "NVARCHAR(255)")])
def test_enum_values_with_quotes_do_not_reach_the_type(target: str, expected: str) -> None:
    result = _write("mariadb", target, _column(1, "ENUM", {"enum_values": ["it's", 'a "b"']}))
    assert result.target_type == expected
    assert "it's" not in result.target_type


@pytest.mark.parametrize(("target", "expected"), [("postgresql", "TEXT"), ("sqlserver", "NVARCHAR(255)")])
def test_enum_without_values_keeps_its_message(target: str, expected: str) -> None:
    """Sin valores el lector no puede crear un ENUM (``UNKNOWN``), pero el tipo es conocido: su tipo y su aviso."""
    result = _write("mariadb", target, _column(1, "ENUM", {}))
    assert result.target_type == expected
    assert result.warnings[0].message.startswith("ENUM mapeado a")


def test_unknown_type_with_odd_name() -> None:
    result = _write("sqlserver", "postgresql", _column(1, "foo  bar(x)", {}))
    assert result.target_type == "TEXT"
    assert result.ddl_comment == "-- AVISO: tipo SQL Server 'foo  bar(x)' desconocido → TEXT"
    assert result.warnings[0].severity == "WARNING"
    result = _write("postgresql", "sqlserver", _column(1, "foo  bar(x)", {}))
    assert result.target_type == "NVARCHAR(MAX)"
    assert result.ddl_comment == "-- AVISO: tipo PostgreSQL 'foo  bar(x)' desconocido → NVARCHAR(MAX)"


def test_text_without_length() -> None:
    assert _write("oracle", "postgresql", _column(1, "VARCHAR2", {})).target_type == "VARCHAR(255)"
    assert _write("sqlserver", "postgresql", _column(1, "NCHAR", {})).target_type == "CHAR(1)"
    assert _write("oracle", "sqlserver", _column(1, "VARCHAR2", {})).target_type == "NVARCHAR(255)"
    assert _write("postgresql", "sqlserver", _column(1, "CHARACTER VARYING", {})).target_type == "NVARCHAR(MAX)"
    assert _write("oracle", "mariadb", _column(1, "VARCHAR2", {})).target_type == "VARCHAR(255)"
    assert _write("sqlserver", "mysql", _column(1, "NCHAR", {})).target_type == "CHAR(1)"
    assert _write("postgresql", "mariadb", _column(1, "CHARACTER VARYING", {})).target_type == "LONGTEXT"


def test_length_over_the_limit_explains_itself() -> None:
    result = _write("oracle", "sqlserver", _column(1, "VARCHAR2", {"char_length": 5000}))
    assert result.target_type == "NVARCHAR(MAX)"
    assert result.ddl_comment == "-- AVISO: VARCHAR2(5000) → NVARCHAR(MAX) (supera el límite de SQL Server 4000)"
    assert [w.message for w in result.warnings] == [
        "VARCHAR2(5000) supera el límite de SQL Server (4000); mapeado a NVARCHAR(MAX)"
    ]
    result = _write("oracle", "mariadb", _column(1, "VARCHAR2", {"char_length": 20000}))
    assert result.target_type == "LONGTEXT"
    assert [w.message for w in result.warnings] == [
        "VARCHAR(20000) supera el máximo de MariaDB/MySQL (16383 en utf8mb4); mapeado a LONGTEXT"
    ]


def test_oracle_length_exceeded_proposes_the_extended_type() -> None:
    """Por encima del límite de ``STANDARD``: el LOB, con el tipo que tendría con ``MAX_STRING_SIZE=EXTENDED``."""
    result = _write("sqlserver", "oracle", _column(1, "NVARCHAR", {"char_length": 3000}))
    assert result.target_type == "NCLOB"
    assert result.ddl_comment == "-- AVISO: NVARCHAR(3000) → NCLOB (supera el límite de NVARCHAR2 en Oracle (2000))"
    [warning] = result.warnings
    assert (warning.code, warning.proposals) == ("ORACLE_LENGTH_EXCEEDED", ("NVARCHAR2(3000)",))
    result = _write("mariadb", "oracle", _column(1, "VARCHAR", {"char_length": 5000}))
    assert result.target_type == "CLOB"
    assert result.warnings[0].proposals == ("VARCHAR2(5000 CHAR)",)
    assert _write("postgresql", "oracle", _column(1, "CHARACTER VARYING", {"char_length": 1001})).warnings[
        0
    ].severity == ("INFO")


def test_oracle_national_text_keeps_utf8mb4_in_mariadb() -> None:
    """``NVARCHAR2``/``NCHAR``/``NCLOB`` van en utf8mb4; ``CHARACTER SET`` en el tipo solo si la tabla usa otro."""
    assert _write("oracle", "mariadb", _column(1, "NVARCHAR2", {"char_length": 100})).target_type == "VARCHAR(100)"
    assert _write("oracle", "mysql", _column(1, "NCLOB", {})).target_type == "LONGTEXT"
    assert _write("oracle", "mariadb", _column(1, "CLOB", {})).target_type == "LONGTEXT"
    latin1 = WriterOptions(number_fallback="DOUBLE", numeric_fallback="DECIMAL(38,10)", charset="latin1")
    writer = type_writer("oracle", "mariadb", latin1)
    assert writer is not None
    nclob = _column(1, "NCLOB", {})
    assert writer.column_type("T", nclob).target_type == "LONGTEXT CHARACTER SET utf8mb4"
    assert writer.column_type("T", _column(2, "CLOB", {})).target_type == "LONGTEXT"
    assert _write("sqlserver", "mariadb", _column(1, "NVARCHAR", {"char_length": 100})).target_type == "VARCHAR(100)"


@pytest.mark.parametrize("path", sorted(WRITERS_DIR.glob("*.py")), ids=lambda p: p.name)
def test_writers_do_not_import_v1(path: Path) -> None:
    """Los escritores deciden con el ``CanonicalType`` y sus propios textos: no leen los mapas ni los transformers."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules = [
        "." * node.level + (node.module or "") for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
    ] + [alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names]
    assert not [m for m in modules if "_compat" in m or "transformers" in m or "planner" in m]
