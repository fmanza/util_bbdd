"""¿Basta el ``CanonicalType`` para escribir el destino? (R-2 de TY-11).

Para cada par y juego de opciones de la puerta se planifican con v1 las sondas, las gemelas y (con las opciones por
defecto) los dorados de IR. Las columnas de un mismo origen se agrupan por su ``CanonicalType`` sin ``source_type``
(y por ``auto_increment``/PK, que no son del tipo). Si dentro de un grupo v1 da tipos destino o avisos de tipo
(``category="TYPE"``: código y nivel) distintos, el lector ha perdido algo que v1 usa: o es una diferencia legítima del origen, que tiene
que estar en ``SOURCE_DISTINCTIONS`` con su motivo (y R-3 la resolverá con ``source_type``), o es un atributo que le
falta al modelo.

La lista tiene que ser exacta: una entrada que ya no hace falta también falla.
"""

from __future__ import annotations

import dataclasses

from collections import defaultdict
from collections.abc import Iterator
from typing import Any

import pytest

from util_bbdd.migrate._types import CanonicalType
from util_bbdd.migrate._types.readers import read_column
from util_bbdd.migrate.ir.models import CanonicalColumn, MigrationPlan
from util_bbdd.migrate.planner import MigrationPlanner

from .. import _gate

pytestmark = pytest.mark.unit

#: (origen, tipos origen que el lector no distingue) → motivo. Origen ``mariadb`` incluye MySQL. R-3 tendrá que
#: resolverlas con ``source_type``. Las marcadas «incoherencia de v1» son candidatas a una sesión ``fix`` aparte (R-2 no
#: cambia v1).
SOURCE_DISTINCTIONS: dict[tuple[str, frozenset[str]], str] = {
    ("mariadb", frozenset({"GEOMETRY", "POINT"})): "subtipo espacial: POINT de PostgreSQL es nativo (J-9)",
    ("mariadb", frozenset({"TINYBLOB", "VARBINARY"})): (
        "la familia BLOB va a LOB en Oracle aunque quepa en línea (TINYBLOB → BLOB, VARBINARY(255) → RAW(255)); "
        "incoherencia de v1: TINYTEXT sí va a VARCHAR2(255)"
    ),
    ("oracle", frozenset({"CLOB", "LONG"})): (
        "LONG es obsoleto y lleva aviso propio; incoherencia de v1: CLOB → LONGTEXT CHARACTER SET utf8mb4 y LONG → "
        "LONGTEXT"
    ),
    ("oracle", frozenset({"DATE", "TIMESTAMP(0)"})): "DATE tiene elecciones propias (J-11 y J-5)",
    ("oracle", frozenset({"INTEGER", "NUMBER"})): (
        "INTEGER no llega del catálogo (Oracle lo guarda como NUMBER(*,0)); la sonda solo fija lo que v1 hace con el "
        "nombre (INT(11) frente a DECIMAL(38,0))"
    ),
    ("postgresql", frozenset({"ARRAY", "FOO", "TSVECTOR", "USER-DEFINED"})): (
        "tipos desconocidos con aviso propio por tipo (D-7)"
    ),
    ("postgresql", frozenset({"CHARACTER VARYING", "TEXT"})): (
        "claves distintas de type_choices (CHARACTER VARYING(MAX) y TEXT, C-17) y aviso propio de TEXT (J-7)"
    ),
    ("postgresql", frozenset({"CIDR", "INET", "MACADDR"})): "subtipo de red: longitud del texto destino (45 o 17)",
    (
        "sqlserver",
        frozenset({"BINARY", "ROWVERSION", "TIMESTAMP"}),
    ): "ROWVERSION lo genera el motor: aviso propio (D-6)",
    (
        "sqlserver",
        frozenset({"DATETIME", "DATETIME2"}),
    ): "DATETIME redondea a 1/300 s: elecciones y avisos propios (J-5)",
    ("sqlserver", frozenset({"DATETIME2", "SMALLDATETIME"})): "SMALLDATETIME redondea al minuto: va a DATE en Oracle",
    ("sqlserver", frozenset({"GEOGRAPHY", "GEOMETRY"})): "subtipo espacial: GEOGRAPHY es geodésico, con aviso propio",
    ("sqlserver", frozenset({"IMAGE", "VARBINARY"})): "IMAGE es obsoleto y lleva aviso propio",
    ("sqlserver", frozenset({"NTEXT", "NVARCHAR"})): "NTEXT es obsoleto y lleva aviso propio",
    ("sqlserver", frozenset({"TEXT", "VARCHAR"})): "TEXT es obsoleto y lleva aviso propio",
}


def _outcome(plan: MigrationPlan, table: str, column: CanonicalColumn) -> tuple[Any, ...]:
    warnings = sorted(
        {
            (w.code or "", w.severity)
            for w in plan.warnings
            if w.table == table and w.column == column.name and w.category == "TYPE"
        }
    )
    return column.target_type, tuple(warnings)


def _columns(source: str, target: str, name: str, options: dict[str, Any]) -> Iterator[tuple[CanonicalColumn, Any]]:
    """``(columna del IR, resultado de v1)`` de las sondas, las gemelas y, por defecto, los dorados."""
    for probes, table in ((_gate.PROBES, "SONDAS"), (_gate.TWINS, "GEMELAS")):
        planner = MigrationPlanner(source_engine=source, target_engine=target, **options)
        plan = _gate.plan_without_db(planner, "S", lambda p=probes, t=table: [_gate.probe_table(source, p, t)])
        plan.emit_statements()
        originals = [c for _label, c in _gate.probe_columns(source, probes)]
        for original, column in zip(originals, plan.tables[0].columns, strict=True):
            yield original, _outcome(plan, plan.tables[0].name, column)
    if name == "default":
        plan = _gate.plan_golden(source, target)
        plan.emit_statements()
        ir = _gate.golden(source)["default"]
        for raw_table, table in zip(ir["tables"], plan.tables, strict=True):
            originals = [_gate.build_ir(CanonicalColumn, c) for c in raw_table["columns"]]
            by_name = {c.name: c for c in table.columns}
            for original in originals:
                # el transformer puede renombrar (mayúsculas, recortes): se empareja por posición si no está
                column = by_name.get(original.name) or table.columns[originals.index(original)]
                yield original, _outcome(plan, table.name, column)


def _key(source: str, column: CanonicalColumn) -> tuple[Any, ...]:
    canonical: CanonicalType = dataclasses.replace(read_column(source, column), source_type="")
    return canonical, column.auto_increment, column.is_primary_key


def measured_distinctions() -> dict[tuple[str, frozenset[str]], set[str]]:
    """(origen, tipos origen) → casos ``origen>destino opciones`` donde v1 los distingue y el lector no."""
    found: dict[tuple[str, frozenset[str]], set[str]] = defaultdict(set)
    for source, target in _gate.probe_pairs():
        if {source, target} == {"mariadb", "mysql"}:
            continue  # fuera de TY-11: transformers de paso con el tipo completo
        for name, options in _gate.OPTION_SETS.items():
            groups: dict[tuple[Any, ...], dict[Any, set[str]]] = defaultdict(lambda: defaultdict(set))
            for column, outcome in _columns(source, target, name, options):
                groups[_key(source, column)][outcome].add(column.source_type)
            for outcomes in groups.values():
                if len(outcomes) > 1:
                    types = frozenset(t for ts in outcomes.values() for t in ts)
                    family = "mariadb" if source == "mysql" else source
                    found[family, types].add(f"{source}>{target} {name}")
    return found


def test_source_distinctions_are_exactly_the_listed_ones() -> None:
    found = measured_distinctions()
    missing = {k: sorted(v)[:3] for k, v in found.items() if k not in SOURCE_DISTINCTIONS}
    stale = [k for k in SOURCE_DISTINCTIONS if k not in found]
    assert not missing, f"El lector no distingue lo que v1 sí (añadir con motivo o ampliar el modelo): {missing}"
    assert not stale, f"Entradas de SOURCE_DISTINCTIONS que ya no hacen falta: {stale}"
