"""R-0 de TY-11: ¿se reproduce sin BD el DDL dorado de ``tests/fixtures/metadata_golden/*_migrate_ir.json``?

Prototipo de la puerta de equivalencia v1 = v2 (solo lectura). Reconstruye el IR guardado en el dorado (lo que
devolvían los extractores contra el banco), sustituye los extractores del planificador por uno que lo devuelve y
compara ``plan.emit_ddl()`` y los avisos (``code:tabla:columna``) con la clave ``ddl`` del dorado, como hace
``tests/integration/metadata/characterization/test_migrate_ir_types.py::_ddl``, pero sin base de datos.

Uso (desde la raíz del repositorio)::

    venv\\Scripts\\python.exe .ai/sessions/2026-12-20-r0-inventario-tipos/scripts_r0/reproduce_ir_ddl.py
"""

from __future__ import annotations

import dataclasses
import json
import types
import typing

from pathlib import Path
from typing import Any

from util_bbdd.migrate import planner as planner_module
from util_bbdd.migrate.ir import models
from util_bbdd.migrate.planner import MigrationPlanner

ROOT = Path(__file__).resolve().parents[4]
GOLDEN_DIR = ROOT / "tests" / "fixtures" / "metadata_golden"
ENGINES = ("oracle", "mariadb", "mysql", "sqlserver", "postgresql")
EXTRACTORS = (
    "OracleSchemaExtractor",
    "MariaDBSchemaExtractor",
    "MariaDBFullTypeSchemaExtractor",
    "MySQLSchemaExtractor",
    "SQLServerSchemaExtractor",
    "PostgreSQLSchemaExtractor",
)


def build(cls: type, data: dict[str, Any]) -> Any:
    """Dataclass ``cls`` desde el ``dataclasses.asdict`` guardado (listas de dataclasses incluidas)."""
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
            value = [build(typing.get_args(hint)[0], v) for v in value]
        elif inner is not None and dataclasses.is_dataclass(inner) and value is not None:
            value = [build(inner, v) for v in value]
        kwargs[f.name] = value
    return cls(**kwargs)


class FakeExtractor:
    def __init__(self, ir: dict[str, Any]) -> None:
        self._ir = ir

    def extract(self, schema: str) -> list[Any]:
        return [build(models.CanonicalTable, t) for t in self._ir["tables"]]

    def extract_views(self, schema: str) -> list[Any]:
        return [build(models.CanonicalView, v) for v in self._ir["views"]]

    def extract_routines(self, schema: str) -> list[Any]:
        return [build(models.CanonicalRoutine, r) for r in self._ir["routines"]]


def main() -> None:
    total = same = same_tables = 0
    for engine in ENGINES:
        golden = json.loads((GOLDEN_DIR / f"{engine}_migrate_ir.json").read_text(encoding="utf-8"))
        for target, expected in golden["ddl"].items():
            # MariaDB → MySQL y MySQL → MariaDB leen el tipo completo (variante ``full_types``).
            variant = "full_types" if {engine, target} == {"mariadb", "mysql"} else "default"
            fake = FakeExtractor(golden[variant])
            schema = golden[variant]["tables"][0]["schema"]
            originals = {name: getattr(planner_module, name) for name in EXTRACTORS}
            try:
                for name in EXTRACTORS:
                    setattr(planner_module, name, lambda *a, _f=fake, **k: _f)
                plan = MigrationPlanner(source_engine=engine, target_engine=target).plan(
                    types.SimpleNamespace(), schema
                )
                ddl = plan.emit_ddl().splitlines()
                warnings = sorted({f"{w.code}:{w.table}:{w.column}" for w in plan.warnings})
            finally:
                for name, value in originals.items():
                    setattr(planner_module, name, value)
            ok_ddl = ddl == expected["ddl"]
            ok_w = warnings == expected["warnings"]
            # El dorado guarda las rutinas ordenadas por nombre (``_ir`` de la integración), no en el orden del
            # extractor: el DDL de tablas (hasta la primera vista o rutina) es lo que decide TY-11.
            ok_tables = _tables_part(ddl) == _tables_part(expected["ddl"])
            total += 1
            same += ok_ddl and ok_w
            same_tables += ok_tables
            print(
                f"{engine:10} → {target:10} DDL {'=' if ok_ddl else '≠'}  DDL de tablas {'=' if ok_tables else '≠'}"
                f"  avisos {'=' if ok_w else '≠'}"
            )
            if not ok_ddl:
                for a, b in zip(ddl, expected["ddl"], strict=False):
                    if a != b:
                        print(f"    hoy:    {a}\n    dorado: {b}")
                        break
                if len(ddl) != len(expected["ddl"]):
                    print(f"    líneas: hoy {len(ddl)}, dorado {len(expected['ddl'])}")
            if not ok_w:
                print(f"    avisos solo hoy: {sorted(set(warnings) - set(expected['warnings']))[:5]}")
                print(f"    avisos solo dorado: {sorted(set(expected['warnings']) - set(warnings))[:5]}")
    print(f"{same}/{total} pares reproducidos sin BD (todo); {same_tables}/{total} con el DDL de tablas idéntico")


def _tables_part(lines: list[str]) -> list[str]:
    """Líneas del DDL antes de la primera vista o rutina."""
    for i, line in enumerate(lines):
        if line.startswith(
            ("-- NOTE:", "-- FUNCTION", "-- PROCEDURE", "-- PACKAGE", "CREATE OR REPLACE VIEW", "CREATE VIEW")
        ):
            return lines[:i]
    return lines


if __name__ == "__main__":
    main()
