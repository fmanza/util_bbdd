"""Banco del plan: crea dos esquemas, compara, aplica el script al destino y vuelve a comparar.

Uso: PYTHONPATH=<src>;tests python <script>. La URL va en B4_URL y no se imprime.
Reutiliza el banco de tests/integration/test_comparar_roundtrip.py (mismos nombres de base, borrados al final).
"""

from __future__ import annotations

import os
import sys
import tempfile

from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

import util_bbdd  # noqa: E402

from sqlalchemy.pool import QueuePool  # noqa: E402

from tests.integration import test_comparar_roundtrip as rt  # noqa: E402

A, B = rt.A, rt.B
rt.NullPool = QueuePool  # type: ignore[misc]  # una conexión por lado en lugar de una por sentencia


def open_bench(engine: str) -> rt.Bench:
    os.environ[rt.ENGINES[engine]] = os.environ["B4_URL"]
    print("código:", Path(util_bbdd.__file__).parent)
    return rt.Bench(engine)


_CLEAN_MSSQL = """DECLARE @s nvarchar(max) = N'';
SELECT @s += N'ALTER TABLE ' + QUOTENAME(OBJECT_SCHEMA_NAME(parent_object_id)) + '.' + QUOTENAME(OBJECT_NAME(parent_object_id))
  + ' DROP CONSTRAINT ' + QUOTENAME(name) + ';' FROM sys.foreign_keys;
SELECT @s += N'DROP ' + CASE type WHEN 'V' THEN 'VIEW ' WHEN 'P' THEN 'PROCEDURE ' WHEN 'U' THEN 'TABLE ' ELSE 'FUNCTION ' END
  + QUOTENAME(SCHEMA_NAME(schema_id)) + '.' + QUOTENAME(name) + ';' FROM sys.objects
  WHERE type IN ('V','P','U','FN','IF','TF') AND is_ms_shipped = 0
  ORDER BY CASE type WHEN 'V' THEN 1 WHEN 'P' THEN 2 WHEN 'U' THEN 3 ELSE 4 END;
SELECT @s += N'DROP SCHEMA ' + QUOTENAME(name) + ';' FROM sys.schemas WHERE name IN ('archivo','ventas');
EXEC(@s);"""
_CLEAN_ORACLE = """BEGIN FOR o IN (SELECT object_type t, object_name n FROM user_objects
  WHERE object_type IN ('VIEW','TABLE','FUNCTION','PROCEDURE') AND object_name NOT LIKE 'BIN$%') LOOP
  EXECUTE IMMEDIATE 'DROP ' || o.t || ' "' || o.n || '"' || CASE o.t WHEN 'TABLE' THEN ' CASCADE CONSTRAINTS PURGE' END;
END LOOP; END;"""


def clean(bench: rt.Bench) -> None:
    """Deja los dos lados vacíos; las bases solo se recrean la primera vez en SQL Server y Oracle (es lo lento)."""
    sql = {"sqlserver": _CLEAN_MSSQL, "oracle": _CLEAN_ORACLE}.get(bench.engine)
    if sql is None or not bench.sides:
        bench.reset()
        return
    for space in (A, B):
        bench.run(space, [sql])


def split(engine: str, script: str) -> list[str]:
    """Como el banco de las pruebas, pero en SQL Server sin quitar los comentarios de la definición."""
    if engine != "sqlserver":
        return rt.split_script(engine, script)
    batches = "\n".join(script.splitlines()).split("\nGO\n")
    return [b for b in batches if any(x.strip() and not x.startswith("--") for x in b.splitlines())]


def show(diff: Any) -> str:
    if not diff.has_differences:
        return "SIN DIFERENCIAS"
    out = []
    for t in diff.table_diffs:
        leaves = [*t.column_diffs, *t.constraint_diffs, *t.index_diffs, *t.fk_diffs, *t.comment_diffs]
        out.append(f"{t.table_name}:{t.status} " + "; ".join(_leaf(x) for x in leaves))
    out += [f"vista {v.view_name}:{v.status}" for v in diff.view_diffs]
    out += [f"rutina {r.routine_name}:{r.status}" for r in diff.routine_diffs]
    return " | ".join(out)


def _leaf(x: Any) -> str:
    skip = ("table_name", "object_name")
    return type(x).__name__ + str({k: v for k, v in vars(x).items() if v and k not in skip})


def body(script: str) -> str:
    return "\n".join(line for line in script.splitlines() if line.strip() and not line.startswith("-- ---"))


def case(bench: rt.Bench, name: str, source: list[str], target: list[str], *, routines: bool = False,
         after: Any = None, schemas: tuple[str, str] | None = None) -> None:
    """Un caso: DDL del origen y del destino; imprime el diff, el script, qué falla al aplicarlo y qué queda."""
    if os.environ.get("B4_CASE", "") not in name:
        return
    print(f"\n######## {name}")
    clean(bench)
    bench.run(A, source)
    bench.run(B, target)

    def compare() -> Any:
        pg = {"source_schema": A, "target_schema": B} if bench.engine == "postgresql" else {}
        if schemas:
            pg = {"source_schema": schemas[0], "target_schema": schemas[1]}
        return rt.SchemaComparator().compare(
            rt.inspect(bench.sides[A]), rt.inspect(bench.sides[B]), include_routines=routines, **pg
        )

    diff = compare()
    print("ANTES :", show(diff), "| no comparado:", [(n.code, n.object_name) for n in diff.not_compared])
    path = Path(tempfile.gettempdir()) / f"b4_{os.getpid()}.sql"
    if schemas:
        rt.SqlDiffReporter(bench.engine, rt.inspect(bench.sides[A]), schemas[0]).render(diff, path)
        script = path.read_text(encoding="utf-8")
    else:
        script = bench.script(diff, path)
    path.unlink()
    text = body(script).split("matching", 1)[-1]
    lines = [line for line in text.splitlines() if not line.startswith("-- ")]
    print("SCRIPT:\n   " + "\n   ".join(lines))
    failed = 0
    for sql in split(bench.engine, script):
        try:
            bench.run(B, [sql])
        except AssertionError as exc:
            failed += 1
            print("FALLA :", str(exc).splitlines()[0][:260])
    print("fallos al aplicar:", failed)
    print("DESPUÉS:", show(compare()))
    if after:
        print("COMPROBACIÓN:", after(bench))
