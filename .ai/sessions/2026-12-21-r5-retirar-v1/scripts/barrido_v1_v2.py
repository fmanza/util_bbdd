"""Barrido final v1 = v2 de R-5 de TY-11 (paso 2 del PLAN; condición para retirar v1, D-6).

Tres comprobaciones, todas sin base de datos:

- A. Planificador: cada entrada de los 12 mapas ``_compat/type_map_*`` (una tabla por tipo origen, con variantes de
  longitud, precisión, escala, fracción, ``unsigned``, PK, ``enum_values``…) planificada hacia cada destino con cada
  juego de opciones de la puerta (``OPTION_SETS``), con ``UTIL_BBDD_TYPE_ENGINE=v1`` y con v2. Compara sentencias,
  avisos completos (``code``, nivel, texto, ``proposals``…), huella y, columna a columna, tipo, comentario y ``omit``.
- B. Transformers por par sin planificador: v1 (``_transform_column``) frente al escritor propio
  (``_own_type_writer``), con los valores por defecto y con cada opción de constructor y de ``configure_oracle_text``.
- C. Los 13 ``tests/unit/migrate/test_transformer*.py`` con el escritor propio forzado (``barrido_forzar.py``).

Uso, desde la raíz del repositorio::

    venv/Scripts/python .ai/sessions/2026-12-21-r5-retirar-v1/scripts/barrido_v1_v2.py > build/logs/r5_barrido.txt

Sale con código 1 si hay una sola diferencia.
"""

from __future__ import annotations

import dataclasses
import importlib
import json
import os
import pkgutil
import re
import subprocess
import sys
import time

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "tests" / "unit" / "migrate"))
sys.path.insert(0, str(Path(__file__).parent))

import _gate  # noqa: E402
import realismo  # noqa: E402

from util_bbdd.migrate import _compat  # noqa: E402
from util_bbdd.migrate._compat._type_mapping import TypeMapping  # noqa: E402
from util_bbdd.migrate._types.engine import ENV_VAR  # noqa: E402
from util_bbdd.migrate.ir.models import CanonicalColumn, CanonicalTable  # noqa: E402
from util_bbdd.migrate.planner import MigrationPlanner  # noqa: E402
from util_bbdd.migrate.transformers import (  # noqa: E402
    MariaDBToOracleTransformer,
    MariaDBToPostgreSQLTransformer,
    MariaDBToSQLServerTransformer,
    OracleToMariaDBTransformer,
    OracleToPostgreSQLTransformer,
    OracleToSQLServerTransformer,
    PostgreSQLToMariaDBTransformer,
    PostgreSQLToOracleTransformer,
    PostgreSQLToSQLServerTransformer,
    SQLServerToMariaDBTransformer,
    SQLServerToOracleTransformer,
    SQLServerToPostgreSQLTransformer,
)
from util_bbdd.migrate.transformers._base_transformer import BaseTransformer  # noqa: E402

# ─── Entradas de los mapas ───────────────────────────────────────────────────────────────────────────────────────────


def map_keys() -> dict[str, list[str]]:
    """Tipos origen de los 12 mapas por familia origen (``oracle``, ``mariadb``, ``sqlserver``, ``postgresql``)."""
    keys: dict[str, set[str]] = {}
    for info in pkgutil.iter_modules(_compat.__path__):
        match = re.fullmatch(r"type_map_(\w+?)_to_(\w+)", info.name)
        if not match:
            continue
        module = importlib.import_module(f"{_compat.__name__}.{info.name}")
        for value in vars(module).values():
            if isinstance(value, dict) and value and all(isinstance(v, TypeMapping) for v in value.values()):
                keys.setdefault(match[1], set()).update(value)
    return {family: sorted(k) for family, k in sorted(keys.items())}


_LENGTHS = (1, 10, 255, 256, 1000, 2000, 2001, 3000, 4000, 4001, 8000, 8001, 16383, 16384, 21845, 32767, 32768)
_LENGTHS += (65532, 65535, 65536, 16777215, 4294967295, -1)
_NUMBERS: tuple[tuple[int | None, int | None], ...] = (
    (None, 0),
    (1, 0),
    (2, 0),
    (3, 0),
    (4, 0),
    (5, 0),
    (9, 0),
    (10, 0),
    (11, 0),
    (18, 0),
    (19, 0),
    (20, 0),
    (38, 0),
    (10, 2),
    (38, 10),
    (65, 30),
    (24, None),
    (53, None),
    (126, None),
    (5, -2),
)

#: Variantes de una columna: cada una cambia una dimensión (o dos que van juntas).
VARIANTS: list[dict[str, Any]] = [
    {},
    *({"char_length": n} for n in _LENGTHS),
    *({"precision": p, "scale": s} for p, s in _NUMBERS),
    *({"fractional_precision": f} for f in (0, 3, 6, 7, 9)),
    *({"fractional_precision": f, "precision": p} for f, p in ((3, 2), (6, 9))),
    {"unsigned": True},
    *({"unsigned": True, "precision": p, "scale": 0} for p in (3, 5, 7, 10, 19)),
    {"display_width": 1},
    {"precision": 1, "display_width": 1},
    {"precision": 3, "display_width": 4},
    {"enum_values": ["a", "bb", "ccc"]},
    {"enum_values": ["x" * 300]},
    {"check_values": ["0", "1"]},
    {"is_primary_key": True},
    {"is_primary_key": True, "precision": 10, "scale": 0},
    {"is_primary_key": True, "char_length": 5000},
    *realismo.EXTRA_VARIANTS,
]

#: Con ``--todas`` se generan también las variantes irreales (``realismo.irreal``), para ver cuántas difieren.
ALL_VARIANTS = "--todas" in sys.argv


def _table_name(source_type: str) -> str:
    return "T_" + re.sub(r"\W+", "_", source_type).strip("_")[:50]


def map_tables(family: str, keys: list[str]) -> list[CanonicalTable]:
    """Una tabla por tipo origen con una columna por variante real (más un tipo desconocido, con todas).

    Las columnas se llaman ``C<n>`` con ``n`` la posición de la variante en ``VARIANTS``, haya o no huecos.
    """
    tables: list[CanonicalTable] = []
    for source_type in [*keys, "TIPO_INEXISTENTE"]:
        columns: list[CanonicalColumn] = []
        for i, kw in enumerate(VARIANTS, start=1):
            if not ALL_VARIANTS and source_type != "TIPO_INEXISTENTE" and realismo.irreal(family, source_type, kw):
                continue
            name = f"C{i:03d}"
            columns.append(
                CanonicalColumn(
                    name=name,
                    original_name=name,
                    source_type=source_type,
                    target_type="",
                    nullable=not kw.get("is_primary_key", False),
                    default=None,
                    comment="",
                    ordinal=i,
                    **kw,
                )
            )
        if not columns:
            continue
        name = _table_name(source_type)
        keys_pk = [c.name for c in columns if c.is_primary_key]
        tables.append(
            CanonicalTable(
                name=name,
                original_name=name,
                schema="S",
                columns=columns,
                primary_key=keys_pk,
                indexes=[],
                foreign_keys=[],
                comment="",
                warnings=[],
            )
        )
    return tables


def _jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value, default=lambda o: dataclasses.asdict(o) if dataclasses.is_dataclass(o) else str(o)))


def column_view(table: CanonicalTable) -> dict[str, Any]:
    return {
        c.name: {
            "target_type": c.target_type,
            "ddl_comment": c.ddl_comment,
            "omit": c.omit,
            "warnings": [_gate.warning_dict(w) for w in c.warnings],
        }
        for c in table.columns
    }


def diff(a: Any, b: Any, path: str = "") -> Iterator[str]:
    """Rutas en las que ``a`` y ``b`` difieren (JSON), con los dos valores."""
    if isinstance(a, dict) and isinstance(b, dict):
        for key in sorted(set(a) | set(b), key=str):
            if key not in a or key not in b:
                yield f"{path}/{key}: solo en {'v2' if key not in a else 'v1'}"
            else:
                yield from diff(a[key], b[key], f"{path}/{key}")
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b, strict=True)):
            yield from diff(x, y, f"{path}[{i}]")
    elif a != b:
        yield f"{path}: v1={a!r} | v2={b!r}"


# ─── A. Planificador v1 frente a v2 ──────────────────────────────────────────────────────────────────────────────────


def plan_view(source: str, target: str, options: dict[str, Any], engine: str, tables: Callable[[], list[CanonicalTable]]):
    os.environ[ENV_VAR] = engine
    try:
        opts = {"mariadb_row_size": "warn", **options} if target in ("mariadb", "mysql") else dict(options)
        planner = MigrationPlanner(source_engine=source, target_engine=target, **opts)
        plan = _gate.plan_without_db(planner, "S", tables)
    finally:
        os.environ.pop(ENV_VAR, None)
    snapshot = _gate.plan_snapshot(plan)
    snapshot["columns"] = {t.name: column_view(t) for t in plan.tables}
    return _jsonable(snapshot)


def check_planner(keys: dict[str, list[str]]) -> tuple[int, int]:
    cases = differences = 0
    for source, target in _gate.probe_pairs():
        family = "mariadb" if source == "mysql" else source
        for label, options in _gate.OPTION_SETS.items():
            try:
                v1 = plan_view(source, target, options, "v1", lambda f=family: map_tables(f, keys[f]))
                v2 = plan_view(source, target, options, "v2", lambda f=family: map_tables(f, keys[f]))
            except Exception as exc:  # noqa: BLE001 - un error en los dos motores es un caso más
                print(f"A {source}->{target} [{label}]: ERROR {type(exc).__name__}: {exc}")
                differences += 1
                continue
            cases += 1
            found = list(diff(v1, v2))
            if found:
                differences += len(found)
                print(f"A {source}->{target} [{label}]: {len(found)} diferencias")
                for line in found[:40]:
                    print(f"    {line}")
    return cases, differences


# ─── B. Transformers por par sin planificador ────────────────────────────────────────────────────────────────────────

_ORACLE_TEXT = (
    {},
    {"length_semantics": "BYTE"},
    {"max_string_size": 32767},
    {"length_semantics": "BYTE", "max_string_size": 32767},
)

#: (clase, familia origen, kwargs de constructor, kwargs de configure_oracle_text)
TRANSFORMER_CASES: list[tuple[type[BaseTransformer], str, dict[str, Any], dict[str, Any]]] = []


def _cases() -> None:
    fallbacks = {t: MigrationPlanner.number_fallback_choices(t) for t in ("mariadb", "postgresql", "sqlserver")}
    numerics = {t: MigrationPlanner.numeric_fallback_choices(t) for t in ("mariadb", "oracle", "sqlserver")}
    add = TRANSFORMER_CASES.append
    add((OracleToMariaDBTransformer, "oracle", {}, {}))
    for value in fallbacks["mariadb"].values():
        add((OracleToMariaDBTransformer, "oracle", {"number_fallback": value}, {}))
    add((OracleToMariaDBTransformer, "oracle", {"charset": "latin1"}, {}))
    add((OracleToMariaDBTransformer, "oracle", {"int_display_width": 0}, {}))
    for cls, target in ((OracleToPostgreSQLTransformer, "postgresql"), (OracleToSQLServerTransformer, "sqlserver")):
        add((cls, "oracle", {}, {}))
        for value in fallbacks[target].values():
            add((cls, "oracle", {"number_fallback": value}, {}))
    for text in _ORACLE_TEXT:
        add((MariaDBToOracleTransformer, "mariadb", {}, text))
        add((SQLServerToOracleTransformer, "sqlserver", {}, text))
        add((PostgreSQLToOracleTransformer, "postgresql", {}, text))
    add((MariaDBToPostgreSQLTransformer, "mariadb", {}, {}))
    add((MariaDBToSQLServerTransformer, "mariadb", {}, {}))
    add((SQLServerToMariaDBTransformer, "sqlserver", {}, {}))
    add((SQLServerToMariaDBTransformer, "sqlserver", {"charset": "latin1"}, {}))
    add((SQLServerToPostgreSQLTransformer, "sqlserver", {}, {}))
    for cls, target in (
        (PostgreSQLToMariaDBTransformer, "mariadb"),
        (PostgreSQLToOracleTransformer, "oracle"),
        (PostgreSQLToSQLServerTransformer, "sqlserver"),
    ):
        for value in [None, *numerics[target].values()]:
            add((cls, "postgresql", {"numeric_fallback": value}, {}))
    add((PostgreSQLToMariaDBTransformer, "postgresql", {"charset": "latin1"}, {}))


def transform_view(transformer: BaseTransformer, tables: list[CanonicalTable]) -> Any:
    result = transformer.transform(tables)
    return _jsonable({t.name: {"table": dataclasses.asdict(t), "columns": column_view(t)} for t in result})


def check_transformers(keys: dict[str, list[str]]) -> tuple[int, int]:
    _cases()
    cases = differences = 0
    for cls, family, ctor, text in TRANSFORMER_CASES:
        label = f"{cls.__name__}({ctor or ''}){f'.configure_oracle_text({text})' if text else ''}"
        views = []
        for own in (False, True):
            transformer = cls(**ctor)
            if text:
                transformer.configure_oracle_text(**text)  # type: ignore[attr-defined]
            if own:
                writer = transformer._own_type_writer()
                assert writer is not None, label
                transformer.use_type_writer(writer)
            views.append(transform_view(transformer, map_tables(family, keys[family])))
        cases += 1
        found = list(diff(views[0], views[1]))
        if found:
            differences += len(found)
            print(f"B {label}: {len(found)} diferencias")
            for line in found[:40]:
                print(f"    {line}")
    return cases, differences


# ─── C. Pruebas de transformers con el escritor propio ───────────────────────────────────────────────────────────────


def check_transformer_tests() -> tuple[int, int]:
    tests = sorted(str(p.relative_to(ROOT)) for p in (ROOT / "tests" / "unit" / "migrate").glob("test_transformer*.py"))
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).parent)}
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "barrido_forzar", *tests],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    print(f"C {len(tests)} ficheros test_transformer*.py con el escritor propio forzado:")
    for line in result.stdout.splitlines():
        if line.startswith(("FAILED", "ERROR")) or " passed" in line or " failed" in line:
            print(f"    {line}")
    return len(tests), 0 if result.returncode == 0 else 1


def main() -> int:
    start = time.perf_counter()
    keys = map_keys()
    columns = {f: sum(len(t.columns) for t in map_tables(f, k)) for f, k in keys.items()}
    print("Tipos origen de los mapas:", {f: len(k) for f, k in keys.items()}, f"; {len(VARIANTS)} variantes")
    print(f"Columnas por familia origen ({'todas las variantes' if ALL_VARIANTS else 'solo reales'}): {columns}")
    a_cases, a_diff = check_planner(keys)
    print(f"A planificador: {a_cases} casos (par x juego de opciones), {a_diff} diferencias")
    b_cases, b_diff = check_transformers(keys)
    print(f"B transformers sin planificador: {b_cases} casos, {b_diff} diferencias")
    c_files, c_fail = check_transformer_tests()
    print(f"C pruebas de transformers: {c_files} ficheros, {'FALLAN' if c_fail else 'pasan'}")
    total = a_diff + b_diff + c_fail
    print(f"RESULTADO: {'SIN DIFERENCIAS' if total == 0 else f'{total} DIFERENCIAS: R-5 SE DETIENE (D-6)'}")
    print(f"Tiempo: {time.perf_counter() - start:.0f} s")
    return 0 if total == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
