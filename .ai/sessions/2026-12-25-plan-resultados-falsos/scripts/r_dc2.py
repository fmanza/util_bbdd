"""DC-2 en PostgreSQL: cambia el cuerpo de una sobrecarga y ``changes.md`` dice que no hay cambios."""

import json
import logging
import shutil
import sys
import tempfile

from pathlib import Path

from _env import PG

import util_bbdd

from util_bbdd import SyncDatabaseManager
from util_bbdd.doc import DatabaseDocumentation

logging.disable(logging.CRITICAL)
print(util_bbdd.__file__)
BODY = """
DROP SCHEMA IF EXISTS dc2 CASCADE; CREATE SCHEMA dc2; SET search_path = dc2;
CREATE FUNCTION f(a integer) RETURNS integer LANGUAGE sql AS 'SELECT a + {n}';
CREATE FUNCTION f(a text) RETURNS text LANGUAGE sql AS 'SELECT a';
CREATE FUNCTION sola(a integer) RETURNS integer LANGUAGE sql AS 'SELECT a';
CREATE FUNCTION "F"(a integer) RETURNS integer LANGUAGE sql AS 'SELECT a * 100';
CREATE TABLE t (id integer PRIMARY KEY);
"""
tmp = Path(tempfile.mkdtemp())


def catalog(root):
    return next(root.rglob("catalog.json"))


def run(n, previous=None):
    with SyncDatabaseManager("postgresql", PG) as m:
        conn = m.get_connection()
        cur = conn.cursor()
        cur.execute(BODY.replace("{n}", str(n)))
        conn.commit()
        m.release_connection(conn)
    with SyncDatabaseManager("postgresql", PG) as m:
        options = {"rutinas": {"imprimir_function": True}, "markdown": {"previous": str(previous)} if previous else {}}
        DatabaseDocumentation(m, tmp / str(n), Path("doc"), options, ["markdown"], schema="dc2").generate()
    return tmp / str(n)


first = run(1)
objects = json.loads(catalog(first).read_text(encoding="utf-8"))["objects"]
for o in objects:
    if o["kind"] == "function":
        print(o["id"], "| firmas", o["signatures"], "| hash", (o["definition_hash"] or "None")[:16])
if len(sys.argv) > 1:
    # Con un catalog.json de otra versión de la librería: guardar («guardar ruta») o comparar sin haber cambiado nada
    if sys.argv[1] == "guardar":
        shutil.copy(catalog(first), sys.argv[2])
        sys.exit()
    print("Mismo esquema; el catálogo anterior es de otra versión de la librería")
    first.rename(tmp / "primera")
    second = run(1, Path(sys.argv[2]))
else:
    second = run(2, catalog(first))
print(next(second.rglob("changes.md")).read_text(encoding="utf-8"))
