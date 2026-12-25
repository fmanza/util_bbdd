"""DC-1: un punto en el nombre de la base de datos o de ``fichero_salida`` comparte carpeta entre documentaciones."""

import logging
import sqlite3
import sys
import tempfile

from pathlib import Path

import util_bbdd

from util_bbdd import SyncDatabaseManager
from util_bbdd.doc import DatabaseDocumentation

logging.disable(logging.CRITICAL)
print(util_bbdd.__file__)
FORMATS = ["word", "excel", "html", "markdown"]


def tree(root):
    files = [p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()]
    print("   carpetas:", sorted({f.split("/")[0] for f in files}), "ficheros:", len(files))
    for f in sorted(files):
        if f.endswith((".docx", ".xlsx")) or "solo_" in f:
            print("     ", f)


def generate(manager, out, name=None):
    DatabaseDocumentation(manager, out, Path(name) if name else None, formatos=FORMATS).generate()


tmp = Path(tempfile.mkdtemp())
for year in ("2023", "2024"):
    con = sqlite3.connect(tmp / f"ventas.{year}.db")
    con.execute(f"CREATE TABLE solo_{year} (id INTEGER PRIMARY KEY)")
    con.commit()
    con.close()

print("SQLite, ventas.2023.db y ventas.2024.db sin fichero_salida")
for year in ("2023", "2024"):
    with SyncDatabaseManager("sqlite", {"database": str(tmp / f"ventas.{year}.db")}) as m:
        generate(m, tmp / "auto")
tree(tmp / "auto")
print("SQLite, fichero_salida «informe v1.2» y «informe v1.3»")
for year, name in (("2023", "informe v1.2"), ("2024", "informe v1.3")):
    with SyncDatabaseManager("sqlite", {"database": str(tmp / f"ventas.{year}.db")}) as m:
        generate(m, tmp / "explicito", name)
tree(tmp / "explicito")
print("Nombres que hoy valen: informe.docx, informe.HTML, informe")
for name in ("informe.docx", "informe.HTML", "informe"):
    with SyncDatabaseManager("sqlite", {"database": str(tmp / "ventas.2023.db")}) as m:
        generate(m, tmp / f"valido_{name}", name)
    tree(tmp / f"valido_{name}")
if "pg" in sys.argv:
    from _env import PG

    print("PostgreSQL, base ventas.2023, dos generaciones")
    for _ in range(2):
        with SyncDatabaseManager("postgresql", PG) as m:
            generate(m, tmp / "pg")
    tree(tmp / "pg")
