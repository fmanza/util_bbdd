"""COR-01 en Oracle: ``get_ddl()`` síncrono y asíncrono, y el resto de lecturas de catálogo async que pueden dar LOB."""

import asyncio
import logging
import warnings

import oracledb

from _env import ORA, PWD

import util_bbdd

from util_bbdd import AsyncDatabaseManager, SyncDatabaseManager
from util_bbdd.metadata.model import Kind

logging.disable(logging.CRITICAL)
warnings.simplefilter("ignore", RuntimeWarning)
print(util_bbdd.__file__)
with oracledb.connect(user="system", password=PWD, dsn=f"{ORA['host']}:{ORA['port']}/{ORA['service_name']}") as con:
    con.cursor().execute("GRANT DBA TO b3")
with oracledb.connect(user="b3", password=PWD, dsn=f"{ORA['host']}:{ORA['port']}/{ORA['service_name']}") as con:
    cur = con.cursor()
    for sql in (
        "DROP TABLE IF EXISTS cor01 CASCADE CONSTRAINTS",
        "CREATE TABLE cor01 (id INT PRIMARY KEY, n VARCHAR2(20) DEFAULT 'x', d INT AS (id * 2), CONSTRAINT ck01 CHECK (id > 0))",
        "CREATE OR REPLACE VIEW v01 AS SELECT id FROM cor01",
        "CREATE OR REPLACE FUNCTION f01(a INT) RETURN INT AS BEGIN RETURN a; END;",
        "CREATE OR REPLACE TRIGGER t01 BEFORE INSERT ON cor01 FOR EACH ROW BEGIN NULL; END;",
    ):
        cur.execute(sql)


def bad(snapshot):
    """Textos del snapshot que son la representación de una corrutina o de un LOB."""
    text = repr(vars(snapshot) if hasattr(snapshot, "__dict__") else [getattr(snapshot, s) for s in snapshot.__slots__])
    return "coroutine" in text or "LOB object" in text


async def main():
    async with AsyncDatabaseManager("oracle", ORA) as m:
        ddl = await m.get_table_ddl("COR01", schema="B3")
        print("async:", ddl.origin, repr(ddl.text[:90]))
        for kind in Kind:
            try:
                snapshot = await m.get_schema_metadata("B3", kinds=frozenset({kind}))
            except Exception as exc:  # noqa: BLE001
                print("  ", kind.value, type(exc).__name__, str(exc)[:80])
                continue
            if bad(snapshot):
                print("  ", kind.value, "CONTIENE UNA CORRUTINA")


with SyncDatabaseManager("oracle", ORA) as m:
    ddl = m.get_table_ddl("COR01", schema="B3")
    print("sync: ", ddl.origin, repr(ddl.text[:90]))
asyncio.run(main())
