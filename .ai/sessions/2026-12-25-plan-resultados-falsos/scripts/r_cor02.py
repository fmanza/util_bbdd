"""COR-02: consultas con nombre en MariaDB con ``%`` literal y con parámetros de enlace, sync y async."""

import asyncio
import json
import logging
import tempfile

from pathlib import Path

from _env import MARIA

import util_bbdd

from util_bbdd import AsyncDatabaseManager, SyncDatabaseManager

logging.disable(logging.CRITICAL)
print(util_bbdd.__file__)
F = "DATE '2026-03-05'"
Q = {
    "formato": (f"SELECT DATE_FORMAT({F}, '%Y-%m')", {}),
    "formato_y_interpolado": (f"SELECT DATE_FORMAT({F}, '%Y-%m') FROM {{tabla}}", {"tabla": "t"}),
    "enlace_pyformat": ("SELECT id FROM t WHERE id = %(id)s", {"id": 7}),
    "formato_y_enlace": (f"SELECT DATE_FORMAT({F}, '%Y-%m'), id FROM t WHERE id = %(id)s", {"id": 7}),
    "like_y_enlace": ("SELECT id FROM t WHERE n LIKE 'a%' AND id = %(id)s", {"id": 7}),
    "ya_escapado_y_enlace": (f"SELECT DATE_FORMAT({F}, '%%Y'), id FROM t WHERE id = %(id)s", {"id": 7}),
    "ya_escapado_sin_enlace": (f"SELECT DATE_FORMAT({F}, '%%Y')", {}),
    "segundos_sin_enlace": (f"SELECT DATE_FORMAT({F}, '%H:%i:%s')", {}),
    "segundos_e_interpolado": (f"SELECT DATE_FORMAT({F}, '%H:%i:%s') FROM {{tabla}}", {"tabla": "t"}),
    "modulo": ("SELECT 7 % 4", {}),
    "modulo_y_enlace": ("SELECT id % 4 FROM t WHERE id = %(id)s", {"id": 7}),
    "acentos_y_formato": (f"SELECT n, DATE_FORMAT({F}, '%Y') FROM t", {}),
}


def shown(call):
    try:
        return repr(call())
    except Exception as exc:  # noqa: BLE001
        return f"ERROR {type(exc).__name__}: {str(exc.__cause__ or exc)[:90]}"


async def ashown(coro):
    try:
        return repr(await coro)
    except Exception as exc:  # noqa: BLE001
        return f"ERROR {type(exc).__name__}: {str(exc.__cause__ or exc)[:90]}"


async def run_async(db, path):
    async with AsyncDatabaseManager(db, MARIA, queries_file=path) as m:
        return {k: await ashown(m.execute_query_many(k, **p)) for k, (_, p) in Q.items()}


with SyncDatabaseManager("mariadb", MARIA) as m:
    conn = m.get_connection()
    cur = conn.cursor()
    cur.execute("DROP TABLE IF EXISTS t")
    cur.execute("CREATE TABLE t (id INT PRIMARY KEY, n VARCHAR(20))")
    cur.execute("INSERT INTO t VALUES (7, 'año')")
    conn.commit()
    m.release_connection(conn)

path = Path(tempfile.mkdtemp()) / "q.json"
path.write_text(json.dumps({db: {k: s for k, (s, _) in Q.items()} for db in ("mariadb", "mysql")}), encoding="utf-8")
out = {}
for db in ("mariadb", "mysql"):
    with SyncDatabaseManager(db, MARIA, queries_file=path) as m:
        out[f"{db} sync"] = {k: shown(lambda k=k, p=p: m.execute_query_many(k, **p)) for k, (_, p) in Q.items()}
    out[f"{db} async"] = asyncio.run(run_async(db, path))
for k in Q:
    print(f"\n{k}: {Q[k][0]}")
    for who, res in out.items():
        print(f"  {who:14} {res[k]}")
