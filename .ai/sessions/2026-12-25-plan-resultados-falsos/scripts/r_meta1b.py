"""META-1, segunda parte (tras ``r_meta1.py``, sin recrear nada): avisos de migrate, índices, documentación y ``DEFAULT`` enlazado."""

import logging
import tempfile

from pathlib import Path

import pymssql

from _env import MSSQL, PWD, RO
from sqlalchemy import inspect

import util_bbdd

from util_bbdd import MigrationPlanner, SchemaComparator, SyncDatabaseManager
from util_bbdd.doc import DatabaseDocumentation
from util_bbdd.metadata.model import Kind

logging.disable(logging.CRITICAL)
print(util_bbdd.__file__)
SA = {**MSSQL, "database": "b3"}
READER = {**SA, "user": "lector", "password": RO}
con = pymssql.connect(server=MSSQL["host"], port=str(MSSQL["port"]), user="sa", password=PWD, database="b3", autocommit=True)
cur = con.cursor()
for statement in ("DROP TABLE IF EXISTS viejo", "DROP DEFAULT IF EXISTS d_viejo", "CREATE DEFAULT d_viejo AS 7",
                  "CREATE TABLE viejo (id INT NOT NULL)", "EXEC sp_bindefault 'd_viejo', 'viejo.id'"):  # fmt: skip
    cur.execute(statement)
with SyncDatabaseManager("sqlserver", SA) as sa, SyncDatabaseManager("sqlserver", READER) as ro:
    for who, m in (("sa", sa), ("lector", ro)):
        s = m.get_schema_metadata(kinds=frozenset({Kind.TABLES, Kind.COLUMNS}))
        print(f"\n== {who}: DEFAULT enlazado:", s.columns("viejo")[0].default, "|", m.get_ddl("viejo").replace("\n", " "))
        for target in ("postgresql", "mariadb"):
            plan = MigrationPlanner("sqlserver", target).plan(m, "dbo")
            print(f"-- migrate a {target}")
            for w in plan.warnings:
                print("   ", str(w)[:330])
            print("    ¿marca en el DDL?", "<expresión>" in plan.emit_ddl())
    diff = SchemaComparator().compare(inspect(ro.get_sqlalchemy_engine()), inspect(sa.get_sqlalchemy_engine()))
    print("\n== índices, lector contra sa")
    for t in diff.table_diffs:
        print("  ", t.table_name, [(i.index_name, i.status, i.source_definition, i.target_definition) for i in t.index_diffs])
    out = Path(tempfile.mkdtemp())
    DatabaseDocumentation(ro, out, Path("doc"), {"tablas": {"imprimir": True}}, ["markdown"], schema="dbo").generate()
    for page in out.rglob("*.md"):
        text = page.read_text(encoding="utf-8")
        if "ck_precio" in text:
            print("\n== doc", page.relative_to(out))
            print("\n".join(x for x in text.splitlines() if any(k in x for k in ("precio", "total", "fijo", "ix_f", "alta"))))
