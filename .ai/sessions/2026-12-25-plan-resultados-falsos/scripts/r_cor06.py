"""COR-06 en Oracle: un LOB que no se puede leer (``BFILE`` sin fichero) llega como ``""``, igual que uno vacío."""

import asyncio
import logging

import oracledb

from _env import ORA, PWD

import util_bbdd

from util_bbdd import AsyncDatabaseManager, SyncDatabaseManager

logging.disable(logging.CRITICAL)
print(util_bbdd.__file__)
with oracledb.connect(user="b3", password=PWD, dsn=f"{ORA['host']}:{ORA['port']}/{ORA['service_name']}") as con:
    con.cursor().execute("CREATE OR REPLACE DIRECTORY dir_b3 AS '/tmp'")
SQL = "SELECT 1 AS id, BFILENAME('DIR_B3', 'no_existe.txt') AS doc FROM dual"


async def main():
    async with AsyncDatabaseManager("oracle", ORA) as m:
        try:
            print("async:", await m.execute_custom_many(SQL))
        except Exception as exc:  # noqa: BLE001
            print("async:", type(exc).__name__, str(exc)[:120])


with SyncDatabaseManager("oracle", ORA) as m:
    try:
        print("sync: ", m.execute_custom_many(SQL))
    except Exception as exc:  # noqa: BLE001
        print("sync: ", type(exc).__name__, str(exc)[:120])
asyncio.run(main())
