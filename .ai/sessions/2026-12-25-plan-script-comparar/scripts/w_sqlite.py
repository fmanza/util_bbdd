"""SQLite: CMP-01, CMP-02, CMP-06 y CMP-11, con dos ficheros temporales. Sin contenedor."""

from __future__ import annotations

import tempfile

from pathlib import Path

import util_bbdd

from common import show, split
from sqlalchemy import create_engine, inspect
from sqlalchemy.pool import NullPool
from util_bbdd import SchemaComparator
from util_bbdd.comparar.reporters.sql_reporter import SqlDiffReporter

print("código:", Path(util_bbdd.__file__).parent)


def case(name: str, source: list[str], target: list[str]) -> None:
    print(f"\n######## {name}")
    with tempfile.TemporaryDirectory() as tmp:
        eng = [create_engine(f"sqlite:///{tmp}/{x}.db", poolclass=NullPool) for x in "ab"]
        for e, ddl in zip(eng, (source, target), strict=True):
            with e.begin() as conn:
                for q in ddl:
                    conn.exec_driver_sql(q)
        for schemas in ({}, {"source_schema": "main", "target_schema": "main"}):
            diff = SchemaComparator().compare(inspect(eng[0]), inspect(eng[1]), **schemas)
            print("ANTES ", schemas and "main" or "sin schema", ":", show(diff))
        path = Path(tmp) / "s.sql"
        SqlDiffReporter("sqlite", inspect(eng[0]), "main").render(diff, path)
        script = path.read_text(encoding="utf-8")
        print("SCRIPT:\n   " + "\n   ".join(x for x in script.splitlines() if x.strip() and not x.startswith("--")))
        for q in split("sqlite", script):
            try:
                with eng[1].begin() as conn:
                    conn.exec_driver_sql(q)
            except Exception as exc:  # noqa: BLE001
                print("FALLA :", str(exc).splitlines()[0][:200])
        print("DESPUÉS:", show(SchemaComparator().compare(inspect(eng[0]), inspect(eng[1]), source_schema="main", target_schema="main")))


t = "CREATE TABLE t (id INTEGER, h TEXT DEFAULT '{h}', o TEXT DEFAULT '{o}', CONSTRAINT ck CHECK (h <> '{h}'))"
case("CMP-01 y CMP-06 tabla nueva", [t.format(h="main.example.com", o="aviso on update A")], [])
case("CMP-01 vista con literal", ["CREATE TABLE t (id INT)", "CREATE VIEW v AS SELECT 'main.a' AS x FROM t"],
     ["CREATE TABLE t (id INT)", "CREATE VIEW v AS SELECT 'a' AS x FROM t"])
case("CMP-02 vista con comentario en la cabecera",
     ["CREATE TABLE t (id INT)", "CREATE VIEW v /* total as calculado */ AS SELECT id FROM t"],
     ["CREATE TABLE t (id INT)", "CREATE VIEW v AS SELECT 1 AS id"])
case("CMP-11 barra invertida y mayúsculas",
     ["CREATE TABLE t (id INT)", "CREATE VIEW v AS SELECT 'C:\\' AS r, 'Activo' AS h FROM t"],
     ["CREATE TABLE t (id INT)", "CREATE VIEW v AS SELECT 'C:\\' AS r, 'ACTIVO' AS h FROM t"])
