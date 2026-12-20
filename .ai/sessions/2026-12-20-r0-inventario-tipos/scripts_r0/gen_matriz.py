"""R-0 de TY-11: matriz de tipos por motor destino (solo lectura; no toca src/ ni tests/).

Genera, en la carpeta de la sesión:

- ``MATRIZ.md``: § A, tipo base de los 12 mapas (``tests/fixtures/migrate_type_maps.json``) agrupado por concepto
  canónico; § B, tipo final que emiten hoy los transformers para columnas de sonda (longitud, precisión y fracciones
  concretas), con avisos y elecciones de ``type_choices``; § C, comprobaciones automáticas (entradas de mapa que no se
  alcanzan, ``TypeChoice.default`` distinto del tipo emitido).
- ``matriz_sondas.csv``: § B en CSV.

Uso (desde la raíz del repositorio)::

    venv\\Scripts\\python.exe .ai/sessions/2026-12-20-r0-inventario-tipos/scripts_r0/gen_matriz.py
"""

from __future__ import annotations

import csv
import json

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from util_bbdd.migrate import MigrationPlanner
from util_bbdd.migrate._compat.type_choices import choice_for, column_key, type_choices
from util_bbdd.migrate.ir.models import CanonicalColumn
from util_bbdd.migrate.transformers._oracle_strings import OracleTextMixin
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

ROOT = Path(__file__).resolve().parents[4]
OUT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "tests" / "fixtures" / "migrate_type_maps.json"
ENGINES = ("oracle", "mariadb", "sqlserver", "postgresql")
#: Posiciones de cada entrada del dorado: campos de ``TypeMapping`` en orden (``_compat/_type_mapping.py``).
FIELDS = ("source_base", "target_type", "warning_msg", "proposals", "requires_ddl_comment", "ddl_comment", "severity")

# ─── § A: concepto canónico de cada clave de los mapas ──────────────────────────────────────────────────────────────

CONCEPT_OF_KEY: dict[str, dict[str, str]] = {
    "oracle": {
        "VARCHAR2": "texto variable",
        "VARCHAR": "texto variable",
        "NVARCHAR2": "texto nacional variable",
        "CHAR": "texto fijo",
        "NCHAR": "texto nacional fijo",
        "CLOB": "texto sin límite",
        "NCLOB": "texto sin límite",
        "LONG": "texto sin límite",
        "RAW": "binario variable",
        "BLOB": "binario sin límite",
        "LONG RAW": "binario sin límite",
        "NUMBER": "decimal sin precisión (NUMBER)",
        "NUMERIC": "decimal (p,s)",
        "DECIMAL": "decimal (p,s)",
        "INT": "entero 4 bytes",
        "INTEGER": "entero 4 bytes",
        "SMALLINT": "entero 2 bytes",
        "BINARY_FLOAT": "coma flotante 4 bytes",
        "REAL": "coma flotante 4 bytes",
        "BINARY_DOUBLE": "coma flotante 8 bytes",
        "DOUBLE PRECISION": "coma flotante 8 bytes",
        "FLOAT": "coma flotante 8 bytes",
        "DATE": "fecha con hora (s)",
        "TIMESTAMP": "fecha con hora (fracciones)",
        "TIMESTAMP WITH TIME ZONE": "fecha con hora y zona",
        "TIMESTAMP WITH LOCAL TIME ZONE": "fecha con hora UTC/local",
        "INTERVAL DAY TO SECOND": "intervalo día-segundo",
        "INTERVAL YEAR TO MONTH": "intervalo año-mes",
        "XMLTYPE": "XML",
        "BFILE": "otros",
        "ROWID": "otros",
        "UROWID": "otros",
    },
    "mariadb": {
        "VARCHAR": "texto variable",
        "CHAR": "texto fijo",
        "TINYTEXT": "texto variable (255)",
        "TEXT": "texto sin límite",
        "MEDIUMTEXT": "texto sin límite",
        "LONGTEXT": "texto sin límite",
        "ENUM": "enumerado",
        "SET": "conjunto",
        "BINARY": "binario fijo",
        "VARBINARY": "binario variable",
        "TINYBLOB": "binario variable (255)",
        "BLOB": "binario sin límite",
        "MEDIUMBLOB": "binario sin límite",
        "LONGBLOB": "binario sin límite",
        "TINYINT": "entero 1 byte",
        "SMALLINT": "entero 2 bytes",
        "MEDIUMINT": "entero 3 bytes",
        "INT": "entero 4 bytes",
        "INTEGER": "entero 4 bytes",
        "BIGINT": "entero 8 bytes",
        "DECIMAL": "decimal (p,s)",
        "NUMERIC": "decimal (p,s)",
        "FLOAT": "coma flotante 4 bytes",
        "REAL": "coma flotante 4 bytes",
        "DOUBLE": "coma flotante 8 bytes",
        "DOUBLE PRECISION": "coma flotante 8 bytes",
        "BOOL": "booleano",
        "BOOLEAN": "booleano",
        "BIT": "cadena de bits",
        "DATE": "fecha",
        "DATETIME": "fecha con hora (fracciones)",
        "TIMESTAMP": "fecha con hora UTC/local",
        "TIME": "hora",
        "YEAR": "año",
        "UUID": "UUID",
        "JSON": "JSON",
        "GEOMETRY": "espacial",
        "POINT": "espacial",
        "LINESTRING": "espacial",
        "POLYGON": "espacial",
    },
    "sqlserver": {
        "VARCHAR": "texto variable",
        "NVARCHAR": "texto nacional variable",
        "CHAR": "texto fijo",
        "NCHAR": "texto nacional fijo",
        "TEXT": "texto sin límite",
        "NTEXT": "texto sin límite",
        "BINARY": "binario fijo",
        "VARBINARY": "binario variable",
        "IMAGE": "binario sin límite",
        "TINYINT": "entero 1 byte",
        "SMALLINT": "entero 2 bytes",
        "INT": "entero 4 bytes",
        "BIGINT": "entero 8 bytes",
        "DECIMAL": "decimal (p,s)",
        "NUMERIC": "decimal (p,s)",
        "MONEY": "moneda",
        "SMALLMONEY": "moneda",
        "REAL": "coma flotante 4 bytes",
        "FLOAT": "coma flotante 8 bytes",
        "BIT": "booleano",
        "DATE": "fecha",
        "DATETIME": "fecha con hora (fracciones)",
        "DATETIME2": "fecha con hora (fracciones)",
        "SMALLDATETIME": "fecha con hora (s)",
        "DATETIMEOFFSET": "fecha con hora y zona",
        "TIME": "hora",
        "UNIQUEIDENTIFIER": "UUID",
        "XML": "XML",
        "GEOMETRY": "espacial",
        "GEOGRAPHY": "espacial",
        "ROWVERSION": "otros",
        "TIMESTAMP": "otros",
    },
    "postgresql": {
        "CHARACTER VARYING": "texto variable",
        "CHARACTER": "texto fijo",
        "TEXT": "texto sin límite",
        "BYTEA": "binario sin límite",
        "SMALLINT": "entero 2 bytes",
        "INTEGER": "entero 4 bytes",
        "BIGINT": "entero 8 bytes",
        "NUMERIC": "decimal (p,s)",
        "DECIMAL": "decimal (p,s)",
        "MONEY": "moneda",
        "REAL": "coma flotante 4 bytes",
        "DOUBLE PRECISION": "coma flotante 8 bytes",
        "BOOLEAN": "booleano",
        "BIT": "cadena de bits",
        "BIT VARYING": "cadena de bits variable",
        "DATE": "fecha",
        "TIMESTAMP WITHOUT TIME ZONE": "fecha con hora (fracciones)",
        "TIMESTAMP WITH TIME ZONE": "fecha con hora y zona",
        "TIME WITHOUT TIME ZONE": "hora",
        "TIME WITH TIME ZONE": "hora con zona",
        "INTERVAL": "intervalo día-segundo",
        "UUID": "UUID",
        "JSON": "JSON",
        "JSONB": "JSON",
        "XML": "XML",
        "POINT": "espacial",
        "POLYGON": "espacial",
        "LINE": "espacial",
        "LSEG": "espacial",
        "BOX": "espacial",
        "PATH": "espacial",
        "CIRCLE": "espacial",
        "INET": "red",
        "CIDR": "red",
        "MACADDR": "red",
        "MACADDR8": "red",
        "OID": "otros",
        "ARRAY": "otros",
        "TSVECTOR": "otros",
        "TSQUERY": "otros",
        "USER-DEFINED": "otros",
    },
}


def load_golden() -> dict[tuple[str, str], dict[str, dict[str, Any]]]:
    raw = json.loads(GOLDEN.read_text(encoding="utf-8"))
    out: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
    for key, entries in raw.items():
        src, dst = key.split(".")[0].removeprefix("type_map_").split("_to_")
        out[(src, dst)] = {k: dict(zip(FIELDS, v, strict=True)) for k, v in entries.items()}
    return out


def section_a(golden: dict[tuple[str, str], dict[str, dict[str, Any]]]) -> list[str]:
    lines = ["## A. Tipo base de los mapas por concepto canónico (desde el dorado)", ""]
    lines += [
        "Celda: `CLAVE_ORIGEN → tipo_base [nivel]`; `+P` si la entrada tiene `proposals`, `+C` si lleva comentario DDL.",
        "El tipo base **no** es el DDL final: los transformers añaden longitud, precisión y fracciones (§ B).",
        "",
    ]
    for dst in ENGINES:
        sources = [s for s in ENGINES if s != dst]
        concepts: dict[str, dict[str, list[str]]] = {}
        for src in sources:
            for key, e in golden[(src, dst)].items():
                concept = CONCEPT_OF_KEY[src].get(key, "SIN CLASIFICAR")
                flag = ("+P" if e["proposals"] else "") + ("+C" if e["requires_ddl_comment"] else "")
                target = e["target_type"] or "(omitida)"
                concepts.setdefault(concept, {}).setdefault(src, []).append(
                    f"`{key}` → `{target}` [{e['severity']}]{flag}"
                )
        lines += [
            f"### Destino {dst}",
            "",
            "| Concepto | " + " | ".join(sources) + " |",
            "|---" * (len(sources) + 1) + "|",
        ]
        for concept in sorted(concepts):
            cells = ["<br>".join(concepts[concept].get(s, ["—"])) for s in sources]
            lines.append(f"| {concept} | " + " | ".join(cells) + " |")
        lines.append("")
    return lines


# ─── § B: sondas sobre los transformers reales ──────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Probe:
    source_type: str
    kw: dict[str, Any] = field(default_factory=dict)

    def column(self) -> CanonicalColumn:
        return CanonicalColumn(
            name="C",
            original_name="C",
            source_type=self.source_type,
            target_type="",
            nullable=True,
            default=None,
            comment="",
            ordinal=1,
            **self.kw,
        )

    def label(self) -> str:
        extra = ",".join(f"{k}={v}" for k, v in self.kw.items())
        return f"{self.source_type}" + (f" ({extra})" if extra else "")


P = Probe
#: concepto → motor origen → sondas (atributos como los rellenan los extractores; ver IR dorados).
PROBES: dict[str, dict[str, list[Probe]]] = {
    "texto variable n=100": {
        "oracle": [P("VARCHAR2", {"char_length": 100})],
        "mariadb": [P("VARCHAR", {"char_length": 100})],
        "sqlserver": [P("VARCHAR", {"char_length": 100})],
        "postgresql": [P("CHARACTER VARYING", {"char_length": 100})],
    },
    "texto variable n=1500": {
        "oracle": [P("VARCHAR2", {"char_length": 1500})],
        "mariadb": [P("VARCHAR", {"char_length": 1500})],
        "sqlserver": [P("VARCHAR", {"char_length": 1500})],
        "postgresql": [P("CHARACTER VARYING", {"char_length": 1500})],
    },
    "texto variable n=5000": {
        "oracle": [P("VARCHAR2", {"char_length": 5000})],
        "mariadb": [P("VARCHAR", {"char_length": 5000})],
        "sqlserver": [P("VARCHAR", {"char_length": 5000})],
        "postgresql": [P("CHARACTER VARYING", {"char_length": 5000})],
    },
    "texto variable n=20000": {
        "oracle": [P("VARCHAR2", {"char_length": 20000})],
        "mariadb": [P("VARCHAR", {"char_length": 20000})],
        "postgresql": [P("CHARACTER VARYING", {"char_length": 20000})],
    },
    "texto nacional variable n=100": {
        "oracle": [P("NVARCHAR2", {"char_length": 100})],
        "sqlserver": [P("NVARCHAR", {"char_length": 100})],
    },
    "texto nacional variable n=3000": {
        "oracle": [P("NVARCHAR2", {"char_length": 3000})],
        "sqlserver": [P("NVARCHAR", {"char_length": 3000})],
    },
    "texto sin límite": {
        "oracle": [P("CLOB"), P("NCLOB")],
        "mariadb": [P("LONGTEXT", {"char_length": 4294967295})],
        "sqlserver": [P("VARCHAR", {"char_length": -1}), P("NVARCHAR", {"char_length": -1})],
        "postgresql": [P("TEXT"), P("CHARACTER VARYING")],
    },
    "texto fijo n=10": {
        "oracle": [P("CHAR", {"char_length": 10})],
        "mariadb": [P("CHAR", {"char_length": 10})],
        "sqlserver": [P("CHAR", {"char_length": 10}), P("NCHAR", {"char_length": 10})],
        "postgresql": [P("CHARACTER", {"char_length": 10})],
    },
    "texto fijo n=1500": {
        "oracle": [P("CHAR", {"char_length": 1500})],
        "sqlserver": [P("CHAR", {"char_length": 1500})],
        "postgresql": [P("CHARACTER", {"char_length": 1500})],
    },
    "binario variable n=16": {
        "oracle": [P("RAW", {"char_length": 16})],
        "mariadb": [P("VARBINARY", {"char_length": 16})],
        "sqlserver": [P("VARBINARY", {"char_length": 16})],
        "postgresql": [P("BYTEA")],
    },
    "binario variable n=3000": {
        "oracle": [P("RAW", {"char_length": 3000})],
        "mariadb": [P("VARBINARY", {"char_length": 3000})],
        "sqlserver": [P("VARBINARY", {"char_length": 3000})],
    },
    "binario fijo n=300": {
        "mariadb": [P("BINARY", {"char_length": 255})],
        "sqlserver": [P("BINARY", {"char_length": 300})],
    },
    "binario sin límite": {
        "oracle": [P("BLOB")],
        "mariadb": [P("LONGBLOB", {"char_length": 4294967295})],
        "sqlserver": [P("VARBINARY", {"char_length": -1})],
        "postgresql": [P("BYTEA")],
    },
    "entero 1 byte": {
        "oracle": [P("NUMBER", {"precision": 2, "scale": 0})],
        "mariadb": [P("TINYINT", {"precision": 3, "display_width": 4})],
        "sqlserver": [P("TINYINT", {"precision": 3})],
    },
    "entero 4 bytes": {
        "oracle": [P("NUMBER", {"precision": 9, "scale": 0})],
        "mariadb": [P("INT", {"precision": 10, "display_width": 11})],
        "sqlserver": [P("INT", {"precision": 10})],
        "postgresql": [P("INTEGER", {"precision": 32})],
    },
    "entero 8 bytes": {
        "oracle": [P("NUMBER", {"precision": 18, "scale": 0})],
        "mariadb": [P("BIGINT", {"precision": 19, "display_width": 20})],
        "sqlserver": [P("BIGINT", {"precision": 19})],
        "postgresql": [P("BIGINT", {"precision": 64})],
    },
    "entero sin precisión (38 dígitos)": {"oracle": [P("NUMBER", {"scale": 0})]},
    "decimal (12,2)": {
        "oracle": [P("NUMBER", {"precision": 12, "scale": 2})],
        "mariadb": [P("DECIMAL", {"precision": 12, "scale": 2})],
        "sqlserver": [P("DECIMAL", {"precision": 12, "scale": 2})],
        "postgresql": [P("NUMERIC", {"precision": 12, "scale": 2})],
    },
    "decimal sin precisión": {
        "oracle": [P("NUMBER")],
        "mariadb": [P("DECIMAL")],
        "sqlserver": [P("DECIMAL")],
        "postgresql": [P("NUMERIC")],
    },
    "coma flotante 4 bytes": {
        "oracle": [P("BINARY_FLOAT")],
        "mariadb": [P("FLOAT", {"precision": 12})],
        "sqlserver": [P("REAL", {"precision": 24})],
        "postgresql": [P("REAL", {"precision": 24})],
    },
    "coma flotante 8 bytes": {
        "oracle": [P("BINARY_DOUBLE")],
        "mariadb": [P("DOUBLE", {"precision": 22})],
        "sqlserver": [P("FLOAT", {"precision": 53})],
        "postgresql": [P("DOUBLE PRECISION", {"precision": 53})],
    },
    "booleano": {
        "mariadb": [P("TINYINT", {"precision": 3, "display_width": 1})],
        "sqlserver": [P("BIT")],
        "postgresql": [P("BOOLEAN")],
    },
    "fecha": {"mariadb": [P("DATE")], "sqlserver": [P("DATE")], "postgresql": [P("DATE")]},
    "fecha con hora sin fracciones": {
        "oracle": [P("DATE")],
        "mariadb": [P("DATETIME")],
        "sqlserver": [P("SMALLDATETIME")],
        "postgresql": [P("TIMESTAMP WITHOUT TIME ZONE", {"fractional_precision": 0})],
    },
    "fecha con hora, 3 fracciones": {
        "oracle": [P("TIMESTAMP(3)", {"scale": 3, "fractional_precision": 3})],
        "mariadb": [P("DATETIME", {"fractional_precision": 3})],
        "sqlserver": [P("DATETIME", {"fractional_precision": 3}), P("DATETIME2", {"fractional_precision": 3})],
        "postgresql": [P("TIMESTAMP WITHOUT TIME ZONE", {"fractional_precision": 3})],
    },
    "fecha con hora, 6-7 fracciones": {
        "oracle": [P("TIMESTAMP(6)", {"scale": 6, "fractional_precision": 6})],
        "mariadb": [P("DATETIME", {"fractional_precision": 6})],
        "sqlserver": [P("DATETIME2", {"fractional_precision": 7})],
        "postgresql": [P("TIMESTAMP WITHOUT TIME ZONE", {"fractional_precision": 6})],
    },
    "fecha con hora y zona": {
        "oracle": [P("TIMESTAMP(6) WITH TIME ZONE", {"scale": 6, "fractional_precision": 6})],
        "sqlserver": [P("DATETIMEOFFSET", {"fractional_precision": 7})],
        "postgresql": [P("TIMESTAMP WITH TIME ZONE", {"fractional_precision": 6})],
    },
    "fecha con hora UTC/local": {
        "oracle": [P("TIMESTAMP(6) WITH LOCAL TIME ZONE", {"scale": 6, "fractional_precision": 6})],
        "mariadb": [P("TIMESTAMP")],
    },
    "hora": {
        "mariadb": [P("TIME")],
        "sqlserver": [P("TIME")],
        "postgresql": [P("TIME WITHOUT TIME ZONE", {"fractional_precision": 6})],
    },
    "intervalo día-segundo": {
        "oracle": [P("INTERVAL DAY(2) TO SECOND(6)", {"precision": 2, "scale": 6})],
        "postgresql": [P("INTERVAL")],
    },
    "intervalo año-mes": {"oracle": [P("INTERVAL YEAR(2) TO MONTH", {"precision": 2})]},
    "UUID": {
        "oracle": [P("RAW", {"char_length": 16})],
        "mariadb": [P("UUID")],
        "sqlserver": [P("UNIQUEIDENTIFIER")],
        "postgresql": [P("UUID")],
    },
    "JSON": {"mariadb": [P("JSON")], "postgresql": [P("JSON"), P("JSONB")]},
    "XML": {"oracle": [P("XMLTYPE")], "sqlserver": [P("XML", {"char_length": -1})], "postgresql": [P("XML")]},
    "moneda": {"sqlserver": [P("MONEY", {"precision": 19, "scale": 4})], "postgresql": [P("MONEY")]},
    "cadena de bits n=3": {"mariadb": [P("BIT", {"precision": 3})], "postgresql": [P("BIT", {"char_length": 3})]},
    "cadena de bits n=1": {"mariadb": [P("BIT", {"precision": 1})], "postgresql": [P("BIT", {"char_length": 1})]},
    "tipo desconocido": {
        "oracle": [P("SDO_GEOMETRY")],
        "mariadb": [P("FOO")],
        "sqlserver": [P("SQL_VARIANT")],
        "postgresql": [P("FOO")],
    },
}

TRANSFORMERS: dict[tuple[str, str], Any] = {
    ("oracle", "mariadb"): lambda: OracleToMariaDBTransformer(
        number_fallback=MigrationPlanner.number_fallback_choices("mariadb")["DOUBLE"]
    ),
    ("oracle", "postgresql"): lambda: OracleToPostgreSQLTransformer(
        number_fallback=MigrationPlanner.number_fallback_choices("postgresql")["DOUBLE"]
    ),
    ("oracle", "sqlserver"): lambda: OracleToSQLServerTransformer(
        number_fallback=MigrationPlanner.number_fallback_choices("sqlserver")["DOUBLE"]
    ),
    ("mariadb", "oracle"): MariaDBToOracleTransformer,
    ("mariadb", "postgresql"): MariaDBToPostgreSQLTransformer,
    ("mariadb", "sqlserver"): MariaDBToSQLServerTransformer,
    ("sqlserver", "oracle"): SQLServerToOracleTransformer,
    ("sqlserver", "mariadb"): SQLServerToMariaDBTransformer,
    ("sqlserver", "postgresql"): SQLServerToPostgreSQLTransformer,
    ("postgresql", "oracle"): lambda: PostgreSQLToOracleTransformer(
        numeric_fallback=MigrationPlanner.numeric_fallback_choices("oracle")["DECIMAL(38,10)"]
    ),
    ("postgresql", "mariadb"): lambda: PostgreSQLToMariaDBTransformer(
        numeric_fallback=MigrationPlanner.numeric_fallback_choices("mariadb")["DECIMAL(38,10)"]
    ),
    ("postgresql", "sqlserver"): lambda: PostgreSQLToSQLServerTransformer(
        numeric_fallback=MigrationPlanner.numeric_fallback_choices("sqlserver")["DECIMAL(38,10)"]
    ),
}


def run_probe(src: str, dst: str, probe: Probe, max_string_size: int = 4000) -> dict[str, Any]:
    transformer = TRANSFORMERS[(src, dst)]()
    if isinstance(transformer, OracleTextMixin):
        transformer.configure_oracle_text(length_semantics="CHAR", max_string_size=max_string_size)  # type: ignore[arg-type]
    col = probe.column()
    out = transformer._transform_column("T", col)
    warns = [w for w in out.warnings if w.category == "TYPE"]
    available = {c.source_type: c for c in type_choices(src, dst, oracle_max_string_size=max_string_size)}
    choice = choice_for(
        src,
        dst,
        probe.source_type,
        specific=column_key(probe.source_type, char_length=col.char_length, display_width=col.display_width),
        char_length=col.char_length,
        oracle_max_string_size=max_string_size,
    )
    engine_choice = available.get(choice.source_type) if choice is not None else None
    return {
        "target": "(omitida)" if out.omit else out.target_type,
        "warnings": [
            f"{w.severity}{':' + w.code if w.code else ''}{' P=' + '|'.join(w.proposals) if w.proposals else ''}"
            for w in warns
        ],
        "ddl_comment": bool(out.ddl_comment),
        "choice_key": choice.source_type if choice else None,
        "choice_default": engine_choice.default if engine_choice else None,
        "choice_alts": list(engine_choice.alternatives) if engine_choice else [],
    }


def fmt(r: dict[str, Any]) -> str:
    cell = f"`{r['target']}`"
    if r["warnings"]:
        cell += " " + " ".join(f"[{w}]" for w in r["warnings"])
    if r["ddl_comment"]:
        cell += " +C"
    if r["choice_key"] and (r["choice_alts"] or r["choice_default"]):
        cell += f" ⇄{r['choice_key']}: {r['choice_default']} / {', '.join(r['choice_alts']) or '—'}"
    return cell.replace("|", "¦")


def section_b() -> tuple[list[str], list[list[str]], list[str]]:
    lines = ["## B. Tipo final emitido hoy (sondas sobre los transformers)", ""]
    lines += [
        "Celda: `tipo destino` + avisos `TYPE` `[NIVEL:CÓDIGO P=proposals]` + `+C` si hay comentario DDL +",
        "`⇄clave: default / alternativas` si `type_choices` ofrece elección. Oracle destino con `CHAR` y",
        '`MAX_STRING_SIZE=STANDARD` (4000); `number_fallback="DOUBLE"` y `numeric_fallback="DECIMAL(38,10)"` (los',
        "valores por defecto de `MigrationPlanner`). Solo `_transform_column`: no incluye el paso de PK",
        "(`NUMBER` sin precisión en PK → `BIGINT`) ni `align_fk_types`.",
        "",
    ]
    rows: list[list[str]] = [
        [
            "destino",
            "concepto",
            "origen",
            "sonda",
            "tipo",
            "avisos",
            "comentario_ddl",
            "choice_key",
            "choice_default",
            "choice_alts",
        ]
    ]
    mismatches: list[str] = []
    for dst in ENGINES:
        sources = [s for s in ENGINES if s != dst]
        lines += [
            f"### Destino {dst}",
            "",
            "| Concepto | " + " | ".join(sources) + " |",
            "|---" * (len(sources) + 1) + "|",
        ]
        for concept, by_src in PROBES.items():
            cells = []
            for src in sources:
                parts = []
                for probe in by_src.get(src, []):
                    r = run_probe(src, dst, probe)
                    parts.append(f"{probe.label()}: {fmt(r)}")
                    rows.append(
                        [
                            dst,
                            concept,
                            src,
                            probe.label(),
                            r["target"],
                            " ".join(r["warnings"]),
                            str(r["ddl_comment"]),
                            r["choice_key"] or "",
                            r["choice_default"] or "",
                            "|".join(r["choice_alts"]),
                        ]
                    )
                    if r["choice_default"] and r["choice_default"].upper() != r["target"].upper():
                        mismatches.append(
                            f"- `{src}→{dst}` `{probe.label()}`: emite `{r['target']}`, pero `TypeChoice"
                            f"[{r['choice_key']}].default` = `{r['choice_default']}` (el aviso `TYPE_CHOICE_AVAILABLE`"
                            " lista ese default en `proposals[0]`)"
                        )
                cells.append("<br>".join(parts) if parts else "—")
            if any(c != "—" for c in cells):
                lines.append(f"| {concept} | " + " | ".join(cells) + " |")
        lines.append("")
    return lines, rows, mismatches


def extended_rows() -> list[str]:
    """Mismas sondas de longitud hacia Oracle con ``MAX_STRING_SIZE=EXTENDED`` (32767)."""
    lines = [
        "### Destino oracle con `oracle_max_string_size=32767`",
        "",
        "| Concepto | mariadb | sqlserver | postgresql |",
        "|---|---|---|---|",
    ]
    for concept in (
        "texto variable n=5000",
        "texto variable n=20000",
        "texto nacional variable n=3000",
        "binario variable n=3000",
        "texto fijo n=1500",
    ):
        cells = []
        for src in ("mariadb", "sqlserver", "postgresql"):
            parts = [f"{p.label()}: {fmt(run_probe(src, 'oracle', p, 32767))}" for p in PROBES[concept].get(src, [])]
            cells.append("<br>".join(parts) or "—")
        lines.append(f"| {concept} | " + " | ".join(cells) + " |")
    return lines + [""]


def unreachable_keys(golden: dict[tuple[str, str], dict[str, dict[str, Any]]]) -> list[str]:
    """Claves de mapa que el transformer nunca consulta con lo que dan los extractores (verificado con los IR dorados)."""
    notes = []
    for dst in ("mariadb", "postgresql", "sqlserver"):
        entries = golden[("oracle", dst)]
        for key in (
            "TIMESTAMP WITH TIME ZONE",
            "TIMESTAMP WITH LOCAL TIME ZONE",
            "INTERVAL DAY TO SECOND",
            "INTERVAL YEAR TO MONTH",
            "NUMBER",
        ):
            e = entries[key]
            notes.append(f"- `type_map_oracle_to_{dst}.{key}` → `{e['target_type']}` [{e['severity']}]: no se alcanza")
    return notes


def main() -> None:
    golden = load_golden()
    lines = [
        "# MATRIZ R-0 · TY-11 (generada; no editar a mano)",
        "",
        "Generada por `scripts_r0/gen_matriz.py` desde `tests/fixtures/migrate_type_maps.json` y los transformers",
        "de `src/util_bbdd/migrate/transformers/`. Ver `INVENTARIO.md` para el análisis.",
        "",
    ]
    lines += section_a(golden)
    b_lines, rows, mismatches = section_b()
    lines += b_lines + extended_rows()
    lines += ["## C. Comprobaciones automáticas", "", "### C.1 `TypeChoice.default` distinto del tipo emitido", ""]
    lines += mismatches or ["- Ninguna."]
    lines += [
        "",
        "### C.2 Entradas de mapa Oracle que no se alcanzan",
        "",
        "El transformer busca `source_type.split('(')[0]`: `TIMESTAMP(6) WITH TIME ZONE` → `TIMESTAMP`;",
        "`INTERVAL DAY(2) TO SECOND(6)` → `INTERVAL DAY` (sin entrada → tipo desconocido). `NUMBER` se resuelve",
        "antes con `resolve_number_type*` y nunca llega al mapa.",
        "",
    ]
    lines += unreachable_keys(golden)
    (OUT / "MATRIZ.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    with (OUT / "matriz_sondas.csv").open("w", encoding="utf-8", newline="") as fh:
        csv.writer(fh).writerows(rows)
    print(f"MATRIZ.md: {len(lines)} líneas; matriz_sondas.csv: {len(rows) - 1} filas; C.1: {len(mismatches)}")


if __name__ == "__main__":
    main()
