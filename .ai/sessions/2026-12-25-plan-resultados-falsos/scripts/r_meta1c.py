"""META-1, documentación Markdown de una base que lee un ``db_datareader`` (tras ``r_meta1.py``)."""

import logging
import tempfile

from pathlib import Path

from _env import MSSQL, RO

import util_bbdd

from util_bbdd import SyncDatabaseManager
from util_bbdd.doc import DatabaseDocumentation

logging.disable(logging.CRITICAL)
print(util_bbdd.__file__)
with SyncDatabaseManager("sqlserver", {**MSSQL, "database": "b3", "user": "lector", "password": RO}) as ro:
    out = Path(tempfile.mkdtemp())
    DatabaseDocumentation(ro, out, Path("doc"), {"tablas": {"imprimir_tablas": True, "columnas": True, "indices": True, "checks": True, "ddl": True}}, ["markdown"], schema="dbo").generate()
    for page in sorted(out.rglob("*")):
        if page.is_file():
            print(page.relative_to(out))
            if page.suffix == ".md":
                if page.name != "pedido.md":
                    continue
                text = page.read_text(encoding="utf-8")
                print("\n".join("     " + x[:200] for x in text.splitlines()[:75]))
