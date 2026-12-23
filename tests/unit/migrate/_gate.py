"""Puerta de equivalencia de tipos de ``migrate`` (R-1 de TY-11; huecos G-1 a G-4 de R-0).

Instantáneas de lo que produce el motor de tipos, sin base de datos. Un cambio de tipos que las altere tiene que ser
deliberado: se regeneran con ``UTIL_BBDD_UPDATE_GATE=1`` y el diff de las fixtures se revisa en el commit.

- G-1 y G-3 (IR): el IR de los dorados de integración (``tests/fixtures/metadata_golden/*_migrate_ir.json``) se
  planifica con el extractor sustituido; da el DDL de tablas del dorado y fija los avisos completos y la huella.
- G-2 y G-3 (sondas): una tabla de sondas por motor origen (conceptos y longitudes de R-0 § B) planificada hacia
  cada destino con cada juego de opciones.
- G-4: ``type_choices``, ``choice_for``, ``resolve_overrides`` y los ``*_fallback_choices``.

- G-5 (``test_gate_map_rows.py``): las entradas de los mapas de tipos de v1, retirados en R-5 de TY-11.

Hasta R-5, G-1 a G-3 se ejecutaban también con v1, que tenía que dar lo mismo que v2. Desde R-5 solo hay un motor de
tipos.

Las fixtures guardan los resultados una vez y los casos que coinciden los referencian (``ref``), para que el JSON
diga también qué opciones cambian algo.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import types
import typing

from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from util_bbdd.migrate import charset, planner as planner_module
from util_bbdd.migrate.ir import models
from util_bbdd.migrate.ir.models import CanonicalColumn, CanonicalTable, MigrationPlan, MigrationWarning
from util_bbdd.migrate.planner import MigrationPlanner

ROOT = Path(__file__).resolve().parents[3]
GOLDEN_DIR = ROOT / "tests" / "fixtures" / "metadata_golden"
GATE_DIR = ROOT / "tests" / "fixtures" / "migrate_gate"
UPDATE_ENV = "UTIL_BBDD_UPDATE_GATE"

#: Motores con dorado de IR (origen) y destinos de la puerta.
ENGINES = ("oracle", "mariadb", "mysql", "sqlserver", "postgresql")

_EXTRACTORS = (
    "OracleSchemaExtractor",
    "MariaDBSchemaExtractor",
    "MariaDBFullTypeSchemaExtractor",
    "MySQLSchemaExtractor",
    "SQLServerSchemaExtractor",
    "PostgreSQLSchemaExtractor",
)


# ─── Fixtures ────────────────────────────────────────────────────────────────────────────────────────────────────────


def check_snapshot(name: str, actual: dict[str, Any]) -> None:
    """Compara ``actual`` con ``migrate_gate/{name}.json`` o, con ``UTIL_BBDD_UPDATE_GATE=1``, lo reescribe.

    El fallo nombra las primeras claves que difieren de ``actual["cases"]`` (o de primer nivel).
    """
    path = GATE_DIR / f"{name}.json"
    text = json.dumps(actual, indent=1, ensure_ascii=False, sort_keys=True) + "\n"
    if os.environ.get(UPDATE_ENV) == "1":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        return
    assert path.exists(), f"Falta {path.relative_to(ROOT)}: genérala con {UPDATE_ENV}=1"
    expected = json.loads(path.read_text(encoding="utf-8"))
    actual = json.loads(text)  # mismas formas que el JSON (tuplas → listas)
    if actual == expected:
        return
    cases_a, cases_e = actual.get("cases", actual), expected.get("cases", expected)
    results_a, results_e = actual.get("results", {}), expected.get("results", {})
    differ = sorted(
        key
        for key in cases_a.keys() | cases_e.keys()
        if _resolve(cases_a.get(key), results_a) != _resolve(cases_e.get(key), results_e)
    )
    raise AssertionError(
        f"La puerta de tipos {name} cambia en {len(differ)} caso(s): {differ[:10]}. Si el cambio es deliberado, "
        f"regenera con {UPDATE_ENV}=1 y revisa el diff de {path.relative_to(ROOT)}"
        + ("" if differ else " (cambia la estructura del fichero)")
    )


def _resolve(case: Any, results: Mapping[str, Any]) -> Any:
    if isinstance(case, dict) and set(case) == {"ref"}:
        return results.get(case["ref"])
    return case


class Deduplicated:
    """``cases`` → ``{"ref": id}`` sobre ``results``, con el id derivado del contenido (estable entre ejecuciones)."""

    def __init__(self) -> None:
        self.cases: dict[str, Any] = {}
        self.results: dict[str, Any] = {}

    def add(self, key: str, result: Any) -> None:
        canonical = json.dumps(result, ensure_ascii=False, sort_keys=True)
        ref = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]
        self.results[ref] = result
        self.cases[key] = {"ref": ref}

    def as_dict(self) -> dict[str, Any]:
        return {"cases": self.cases, "results": self.results}


# ─── Planificar sin base de datos ────────────────────────────────────────────────────────────────────────────────────


class _FakeExtractor:
    def __init__(self, tables: Callable[[], list[CanonicalTable]], views: Callable[[], list[Any]], routines: Any):
        self._tables, self._views, self._routines = tables, views, routines

    def extract(self, schema: str) -> list[CanonicalTable]:
        return self._tables()

    def extract_views(self, schema: str) -> list[Any]:
        return self._views()

    def extract_routines(self, schema: str) -> list[Any]:
        return self._routines()


@contextmanager
def _extractor(fake: _FakeExtractor) -> Iterator[None]:
    originals = {name: getattr(planner_module, name) for name in _EXTRACTORS}
    try:
        for name in _EXTRACTORS:
            setattr(planner_module, name, lambda *a, _f=fake, **k: _f)
        yield
    finally:
        for name, value in originals.items():
            setattr(planner_module, name, value)


def plan_without_db(
    planner: MigrationPlanner,
    schema: str,
    tables: Callable[[], list[CanonicalTable]],
    views: Callable[[], list[Any]] = list,
    routines: Callable[[], list[Any]] = list,
) -> MigrationPlan:
    """``planner.plan`` con el IR de ``tables``/``views``/``routines`` en lugar del extractor (nuevo en cada llamada)."""
    with _extractor(_FakeExtractor(tables, views, routines)):
        return planner.plan(types.SimpleNamespace(), schema)


def warning_dict(warning: MigrationWarning) -> dict[str, Any]:
    """Todos los campos del aviso (el dorado de IR solo guarda ``code:tabla:columna``)."""
    return {f.name: getattr(warning, f.name) for f in dataclasses.fields(warning)}


def plan_snapshot(plan: MigrationPlan, *, statements: bool = True) -> dict[str, Any]:
    """Sentencias (opcional), avisos completos en orden y huella de ``plan``."""
    emitted = plan.emit_statements()
    result: dict[str, Any] = {
        "fingerprint": plan.fingerprint(),
        "warnings": [warning_dict(w) for w in plan.warnings],
    }
    if statements:
        result["statements"] = emitted
    return result


# ─── G-1: IR de los dorados ──────────────────────────────────────────────────────────────────────────────────────────


def build_ir(cls: type, data: dict[str, Any]) -> Any:
    """Dataclass ``cls`` desde el ``dataclasses.asdict`` guardado en el dorado (listas de dataclasses incluidas)."""
    hints = typing.get_type_hints(cls, vars(models))
    kwargs: dict[str, Any] = {}
    for f in dataclasses.fields(cls):
        if f.name not in data:
            continue
        value = data[f.name]
        hint = hints[f.name]
        args = [a for a in typing.get_args(hint) if a is not type(None)]
        inner = typing.get_args(args[0])[0] if args and typing.get_args(args[0]) else None
        if typing.get_origin(hint) is list and dataclasses.is_dataclass(typing.get_args(hint)[0]):
            value = [build_ir(typing.get_args(hint)[0], v) for v in value]
        elif inner is not None and dataclasses.is_dataclass(inner) and value is not None:
            value = [build_ir(inner, v) for v in value]
        kwargs[f.name] = value
    return cls(**kwargs)


def golden(engine: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((GOLDEN_DIR / f"{engine}_migrate_ir.json").read_text(encoding="utf-8"))
    return data


def plan_golden(engine: str, target: str) -> MigrationPlan:
    """Plan de ``engine`` → ``target`` sobre el IR del dorado de ``engine``.

    MariaDB ↔ MySQL leen el tipo completo (variante ``full_types`` del dorado), como el planificador real.
    """
    data = golden(engine)
    ir = data["full_types" if {engine, target} == {"mariadb", "mysql"} else "default"]
    return plan_without_db(
        MigrationPlanner(source_engine=engine, target_engine=target, **text_options(target)),
        ir["tables"][0]["schema"],
        lambda: [build_ir(models.CanonicalTable, t) for t in ir["tables"]],
        lambda: [build_ir(models.CanonicalView, v) for v in ir["views"]],
        lambda: [build_ir(models.CanonicalRoutine, r) for r in ir["routines"]],
    )


def text_options(target: str) -> dict[str, str]:
    """Charset y collation que ponía la 9.x si no se indicaban: las fixtures se generaron con ellos (10.0.0)."""
    collations = {"mariadb": charset.DEFAULT_COLLATION, "mysql": charset.DEFAULT_COLLATION_MYSQL}
    return {"charset": charset.DEFAULT_CHARSET, "collation": collations[target]} if target in collations else {}


def tables_part(lines: list[str]) -> list[str]:
    """Líneas del DDL antes de la primera vista o rutina.

    El dorado guarda las rutinas ordenadas por nombre, no en el orden del extractor (en Oracle no coinciden).
    """
    for i, line in enumerate(lines):
        if line.startswith(
            ("-- NOTE:", "-- FUNCTION", "-- PROCEDURE", "-- PACKAGE", "CREATE OR REPLACE VIEW", "CREATE VIEW")
        ):
            return lines[:i]
    return lines


def golden_pairs() -> list[tuple[str, str]]:
    return [(engine, target) for engine in ENGINES for target in sorted(golden(engine)["ddl"])]


# ─── G-2: sondas ─────────────────────────────────────────────────────────────────────────────────────────────────────

_P = tuple[str, dict[str, Any]]

#: Concepto → motor origen → sondas ``(tipo origen, atributos de CanonicalColumn)``, como los rellenan los
#: extractores (ver los dorados de IR). Sale de R-0 § B (``.ai/sessions/2026-12-20-r0-inventario-tipos/scripts_r0/
#: gen_matriz.py``), con los límites de las olas de R-0 y R-1 (255, 16383, 4000, 8000, ``BIT(64)``). MySQL usa las
#: sondas de MariaDB.
PROBES: dict[str, dict[str, list[_P]]] = {
    "texto variable": {
        "oracle": [("VARCHAR2", {"char_length": n}) for n in (100, 1500, 4000, 5000, 20000)],
        "mariadb": [("VARCHAR", {"char_length": n}) for n in (100, 1500, 5000, 16383, 20000)],
        "sqlserver": [("VARCHAR", {"char_length": n}) for n in (100, 1500, 5000, 8000)],
        "postgresql": [("CHARACTER VARYING", {"char_length": n}) for n in (100, 1500, 5000, 16383, 16384, 20000)],
    },
    "texto nacional variable": {
        "oracle": [("NVARCHAR2", {"char_length": n}) for n in (100, 2000, 3000)],
        "sqlserver": [("NVARCHAR", {"char_length": n}) for n in (100, 2000, 3000, 4000)],
    },
    "texto sin límite": {
        "oracle": [("CLOB", {}), ("NCLOB", {}), ("LONG", {})],
        "mariadb": [("TEXT", {"char_length": 65535}), ("MEDIUMTEXT", {}), ("LONGTEXT", {"char_length": 4294967295})],
        "sqlserver": [("VARCHAR", {"char_length": -1}), ("NVARCHAR", {"char_length": -1}), ("TEXT", {}), ("NTEXT", {})],
        "postgresql": [("TEXT", {}), ("CHARACTER VARYING", {})],
    },
    "texto fijo": {
        "oracle": [("CHAR", {"char_length": n}) for n in (1, 10, 300, 1500)] + [("NCHAR", {"char_length": 10})],
        "mariadb": [("CHAR", {"char_length": n}) for n in (1, 10, 255)],
        "sqlserver": [("CHAR", {"char_length": n}) for n in (1, 10, 300, 1500)]
        + [("NCHAR", {"char_length": n}) for n in (10, 300, 3000)],
        "postgresql": [("CHARACTER", {"char_length": n}) for n in (1, 10, 300, 1500, 5000)],
    },
    "binario variable": {
        "oracle": [("RAW", {"char_length": n}) for n in (16, 100, 2000, 3000, 9000)],
        "mariadb": [("VARBINARY", {"char_length": n}) for n in (16, 3000, 9000)],
        "sqlserver": [("VARBINARY", {"char_length": n}) for n in (16, 3000, 8000)],
        "postgresql": [("BYTEA", {})],
    },
    "binario fijo": {
        "mariadb": [("BINARY", {"char_length": n}) for n in (16, 255)],
        "sqlserver": [("BINARY", {"char_length": n}) for n in (16, 300)],
    },
    "binario sin límite": {
        "oracle": [("BLOB", {}), ("LONG RAW", {})],
        "mariadb": [("BLOB", {"char_length": 65535}), ("LONGBLOB", {"char_length": 4294967295})],
        "sqlserver": [("VARBINARY", {"char_length": -1}), ("IMAGE", {})],
    },
    "entero": {
        "oracle": [("NUMBER", {"precision": p, "scale": 0}) for p in (1, 2, 3, 4, 5, 9, 10, 18, 19, 38)]
        + [("NUMBER", {"scale": 0}), ("INTEGER", {})],
        "mariadb": [
            ("TINYINT", {"precision": 3, "display_width": 4}),
            ("TINYINT", {"precision": 3, "display_width": 4, "unsigned": True}),
            ("SMALLINT", {"precision": 5, "display_width": 6}),
            ("SMALLINT", {"precision": 5, "display_width": 6, "unsigned": True}),
            ("MEDIUMINT", {"precision": 7, "display_width": 9}),
            ("MEDIUMINT", {"precision": 7, "display_width": 9, "unsigned": True}),
            ("INT", {"precision": 10, "display_width": 11}),
            ("INT", {"precision": 10, "display_width": 11, "unsigned": True}),
            ("BIGINT", {"precision": 19, "display_width": 20}),
            ("BIGINT", {"precision": 19, "display_width": 20, "unsigned": True}),
            ("INT", {"precision": 10, "display_width": 11, "auto_increment": True}),
        ],
        "sqlserver": [
            ("TINYINT", {"precision": 3}),
            ("SMALLINT", {"precision": 5}),
            ("INT", {"precision": 10}),
            ("BIGINT", {"precision": 19}),
            ("INT", {"precision": 10, "auto_increment": True}),
        ],
        "postgresql": [
            ("SMALLINT", {"precision": 16}),
            ("INTEGER", {"precision": 32}),
            ("BIGINT", {"precision": 64}),
            ("INTEGER", {"precision": 32, "auto_increment": True}),
            ("OID", {}),
        ],
    },
    "decimal": {
        "oracle": [
            ("NUMBER", {"precision": 12, "scale": 2}),
            ("NUMBER", {"precision": 38, "scale": 10}),
            ("NUMBER", {"precision": 5, "scale": -2}),
            ("NUMBER", {}),
        ],
        "mariadb": [
            ("DECIMAL", {"precision": 12, "scale": 2}),
            ("DECIMAL", {"precision": 65, "scale": 30}),
            ("DECIMAL", {"precision": 12, "scale": 2, "unsigned": True}),
            ("DECIMAL", {}),
        ],
        "sqlserver": [
            ("DECIMAL", {"precision": 12, "scale": 2}),
            ("NUMERIC", {"precision": 38, "scale": 10}),
            ("DECIMAL", {}),
        ],
        "postgresql": [
            ("NUMERIC", {"precision": 12, "scale": 2}),
            ("NUMERIC", {"precision": 50, "scale": 10}),
            ("NUMERIC", {}),
        ],
    },
    "coma flotante": {
        "oracle": [("BINARY_FLOAT", {}), ("BINARY_DOUBLE", {}), ("FLOAT", {"precision": 126})],
        "mariadb": [("FLOAT", {"precision": 12}), ("DOUBLE", {"precision": 22})],
        "sqlserver": [("REAL", {"precision": 24}), ("FLOAT", {"precision": 53})],
        "postgresql": [("REAL", {"precision": 24}), ("DOUBLE PRECISION", {"precision": 53})],
    },
    "booleano": {
        "oracle": [("BOOLEAN", {})],
        "mariadb": [("TINYINT", {"precision": 3, "display_width": 1})],
        "sqlserver": [("BIT", {})],
        "postgresql": [("BOOLEAN", {})],
    },
    "fecha": {"mariadb": [("DATE", {})], "sqlserver": [("DATE", {})], "postgresql": [("DATE", {})]},
    "fecha con hora": {
        "oracle": [("DATE", {})] + [(f"TIMESTAMP({n})", {"scale": n, "fractional_precision": n}) for n in (0, 3, 6, 9)],
        "mariadb": [("DATETIME", {})] + [("DATETIME", {"fractional_precision": n}) for n in (0, 3, 6)],
        "sqlserver": [("SMALLDATETIME", {}), ("DATETIME", {"fractional_precision": 3})]
        + [("DATETIME2", {"fractional_precision": n}) for n in (0, 3, 6, 7)],
        "postgresql": [("TIMESTAMP WITHOUT TIME ZONE", {"fractional_precision": n}) for n in (0, 3, 6)],
    },
    "fecha con hora y zona": {
        "oracle": [
            ("TIMESTAMP(6) WITH TIME ZONE", {"scale": 6, "fractional_precision": 6}),
            ("TIMESTAMP(6) WITH LOCAL TIME ZONE", {"scale": 6, "fractional_precision": 6}),
        ],
        "mariadb": [("TIMESTAMP", {}), ("TIMESTAMP", {"fractional_precision": 6})],
        "sqlserver": [("DATETIMEOFFSET", {"fractional_precision": n}) for n in (0, 7)],
        "postgresql": [("TIMESTAMP WITH TIME ZONE", {"fractional_precision": n}) for n in (0, 6)],
    },
    "hora": {
        "mariadb": [("TIME", {})] + [("TIME", {"fractional_precision": n}) for n in (3, 6)],
        "sqlserver": [("TIME", {"fractional_precision": n}) for n in (0, 7)],
        "postgresql": [
            ("TIME WITHOUT TIME ZONE", {"fractional_precision": 6}),
            ("TIME WITH TIME ZONE", {"fractional_precision": 6}),
        ],
    },
    "intervalo": {
        "oracle": [
            ("INTERVAL DAY(2) TO SECOND(6)", {"precision": 2, "scale": 6}),
            ("INTERVAL YEAR(2) TO MONTH", {"precision": 2}),
        ],
        "postgresql": [("INTERVAL", {})],
    },
    "año": {"mariadb": [("YEAR", {})]},
    "UUID": {
        "oracle": [("RAW", {"char_length": 16})],
        "mariadb": [("UUID", {})],
        "sqlserver": [("UNIQUEIDENTIFIER", {})],
        "postgresql": [("UUID", {})],
    },
    "JSON": {
        "oracle": [("JSON", {})],
        "mariadb": [("JSON", {})],
        "sqlserver": [("JSON", {})],
        "postgresql": [("JSON", {}), ("JSONB", {})],
    },
    "XML": {"oracle": [("XMLTYPE", {})], "sqlserver": [("XML", {"char_length": -1})], "postgresql": [("XML", {})]},
    "ENUM y SET": {
        "mariadb": [("ENUM", {"enum_values": ["a", "b"]}), ("SET", {"enum_values": ["x", "y"]})],
    },
    "moneda": {
        "sqlserver": [("MONEY", {"precision": 19, "scale": 4}), ("SMALLMONEY", {"precision": 10, "scale": 4})],
        "postgresql": [("MONEY", {})],
    },
    "cadena de bits": {
        "mariadb": [("BIT", {"precision": n}) for n in (1, 3, 64)],
        "postgresql": [("BIT", {"char_length": n}) for n in (1, 3, 64, 70, 300)]
        + [("BIT VARYING", {"char_length": n}) for n in (10, 70000)],
    },
    "red y otros": {
        "oracle": [("ROWID", {}), ("SDO_GEOMETRY", {})],
        "mariadb": [("GEOMETRY", {}), ("FOO", {})],
        "sqlserver": [("SQL_VARIANT", {}), ("HIERARCHYID", {}), ("ROWVERSION", {})],
        "postgresql": [("INET", {}), ("CIDR", {}), ("MACADDR", {}), ("TSVECTOR", {}), ("FOO", {})],
    },
}


#: Sondas gemelas (R-2 de TY-11): columnas que, leídas como ``CanonicalType``, coinciden con otra sonda o con otro
#: tipo del mismo origen y solo se distinguen por el nombre del tipo (``MONEY`` y ``DECIMAL(19,4)``, ``TIMESTAMP`` de
#: SQL Server y ``BINARY(8)``…). Las fija la instantánea de los lectores (``types/test_readers.py``); hasta R-5
#: daban fuerza a la prueba de suficiencia (``test_sufficiency.py``, retirada con v1). Van en su propia tabla
#: (``GEMELAS``) para no renumerar las columnas de ``SONDAS`` ni cambiar sus casos.
TWINS: dict[str, dict[str, list[_P]]] = {
    "gemelas": {
        "oracle": [
            ("NUMBER", {"precision": 38, "scale": 0}),
            ("FLOAT", {"precision": 53}),
            ("RAW", {"char_length": 8}),
        ],
        "mariadb": [
            ("TINYTEXT", {"char_length": 255}),
            ("TINYBLOB", {"char_length": 255}),
            ("MEDIUMBLOB", {"char_length": 16777215}),
            ("VARBINARY", {"char_length": 255}),
            ("POINT", {}),
        ],
        "sqlserver": [
            ("DECIMAL", {"precision": 19, "scale": 4}),
            ("DECIMAL", {"precision": 10, "scale": 4}),
            ("NUMERIC", {"precision": 12, "scale": 2}),
            ("BINARY", {"char_length": 8}),
            ("TIMESTAMP", {}),
            ("GEOMETRY", {}),
            ("GEOGRAPHY", {}),
        ],
        "postgresql": [("POINT", {}), ("ARRAY", {}), ("USER-DEFINED", {}), ("BIT", {"char_length": 10})],
    }
}


def probe_columns(
    source: str, probes: Mapping[str, Mapping[str, list[_P]]] = PROBES
) -> list[tuple[str, CanonicalColumn]]:
    """``(etiqueta, columna)`` de las sondas de ``source``, en orden, con nombres ``C001``…"""
    family = "mariadb" if source == "mysql" else source
    result: list[tuple[str, CanonicalColumn]] = []
    for concept, by_engine in probes.items():
        for source_type, kw in by_engine.get(family, []):
            name = f"C{len(result) + 1:03d}"
            extra = ",".join(f"{k}={v}" for k, v in kw.items())
            label = f"{name} {concept}: {source_type}" + (f" ({extra})" if extra else "")
            column = CanonicalColumn(
                name=name,
                original_name=name,
                source_type=source_type,
                target_type="",
                nullable=not kw.get("auto_increment", False),
                default=None,
                comment="",
                ordinal=len(result) + 1,
                **kw,
            )
            result.append((label, column))
    return result


def probe_table(
    source: str, probes: Mapping[str, Mapping[str, list[_P]]] = PROBES, name: str = "SONDAS"
) -> CanonicalTable:
    columns = [column for _label, column in probe_columns(source, probes)]
    keys = [c.name for c in columns if c.auto_increment][:1]
    for column in columns:
        column.is_primary_key = column.name in keys
    return CanonicalTable(
        name=name,
        original_name=name,
        schema="S",
        columns=columns,
        primary_key=keys,
        indexes=[],
        foreign_keys=[],
        comment="",
        warnings=[],
    )


#: Juegos de opciones de las sondas: nombre → kwargs del planificador. ``default`` va primero.
OPTION_SETS: dict[str, dict[str, Any]] = {
    "default": {},
    "oracle_max_string_size=32767": {"oracle_max_string_size": 32767},
    "oracle_length_semantics=BYTE": {"oracle_length_semantics": "BYTE"},
    **{f"number_fallback={v}": {"number_fallback": v} for v in ("DECIMAL(38,10)", "DECIMAL(18,4)", "NUMERIC")},
    **{f"numeric_fallback={v}": {"numeric_fallback": v} for v in ("NUMERIC", "DOUBLE")},
    "charset=latin1": {"charset": "latin1", "collation": "latin1_swedish_ci"},
    "int_display_width=0": {"int_display_width": 0},
    # 9.3.0: la tabla de sondas no cabe en una fila de MariaDB/MySQL; las sondas usan "warn" y este juego, el ajuste
    "mariadb_row_size=fit": {"mariadb_row_size": "fit"},
}


def probe_pairs() -> list[tuple[str, str]]:
    return [(s, t) for s in ENGINES for t in ENGINES if s != t]


def probe_snapshot(source: str, target: str, options: Mapping[str, Any], *, twins: bool = False) -> dict[str, Any]:
    """Plan de la tabla de sondas (o, con ``twins``, de la de gemelas) de ``source`` hacia ``target``."""
    probes, name = (TWINS, "GEMELAS") if twins else (PROBES, "SONDAS")
    # 9.3.0: con "warn" las sondas miden el tipo de cada columna sin el ajuste de la fila (mariadb_row_size="fit")
    options = {"mariadb_row_size": "warn", **options} if target in ("mariadb", "mysql") else dict(options)
    planner = MigrationPlanner(source_engine=source, target_engine=target, **{**text_options(target), **options})
    plan = plan_without_db(planner, "S", lambda: [probe_table(source, probes, name)])
    snapshot = plan_snapshot(plan)
    snapshot["columns"] = {
        label: column.target_type
        for (label, _c), column in zip(probe_columns(source, probes), plan.tables[0].columns, strict=True)
    }
    return snapshot


# ─── G-4: type_choices ───────────────────────────────────────────────────────────────────────────────────────────────


def choice_dict(choice: Any) -> dict[str, Any] | None:
    """Todos los campos de un ``TypeChoice`` (privados incluidos), o ``None``."""
    if choice is None:
        return None
    return {f.name: getattr(choice, f.name) for f in dataclasses.fields(choice)}


def previous_version(version: str) -> str:
    """La versión anterior a ``version`` en su último componente (``10.7`` → ``10.6``, ``21`` → ``20``)."""
    parts = version.split(".")
    parts[-1] = str(int(parts[-1]) - 1)
    return ".".join(parts)


def required_versions(source: str, target: str) -> list[str]:
    """``None`` no incluido: las versiones mínimas de las alternativas del par y la anterior de cada una."""
    found = {
        version
        for choice in MigrationPlanner.type_choices(source, target)
        for version in choice.min_version
        if version is not None
    }
    return sorted(found | {previous_version(v) for v in found}, key=lambda v: tuple(int(p) for p in v.split(".")))


def error_or(call: Callable[[], Any]) -> Any:
    """El resultado de ``call`` o ``{"error": código}`` si lanza (el código estable de la excepción)."""
    try:
        return call()
    except Exception as exc:  # noqa: BLE001 - la puerta fija también el tipo de error
        return {"error": f"{type(exc).__name__}:{getattr(exc, 'code', None)}"}
