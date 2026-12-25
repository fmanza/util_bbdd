"""COR-02: qué hace cada driver de MariaDB con ``%`` y ``%%``, con y sin parámetros (para elegir el arreglo)."""

import asyncio

import aiomysql
import mariadb
import pymysql

from _env import MARIA

F = "DATE '2026-03-05'"
CASES = {
    "% sin params": (f"SELECT DATE_FORMAT({F}, '%Y-%m')", None),
    "%% sin params": (f"SELECT DATE_FORMAT({F}, '%%Y')", None),
    "% + pyformat": (f"SELECT DATE_FORMAT({F}, '%Y-%m'), %(id)s", {"id": 7}),
    "%% + pyformat": (f"SELECT DATE_FORMAT({F}, '%%Y-%%m'), %(id)s", {"id": 7}),
    "%% modulo + pyformat": ("SELECT 7 %% 4, %(id)s", {"id": 7}),
    "% modulo + pyformat": ("SELECT 7 % 4, %(id)s", {"id": 7}),
    "'%s' + pyformat": (f"SELECT DATE_FORMAT({F}, '%H:%i:%s'), %(id)s", {"id": 7}),
    "'%%s' + pyformat": (f"SELECT DATE_FORMAT({F}, '%%H:%%i:%%s'), %(id)s", {"id": 7}),
    "literal '%(id)s'": ("SELECT '%(id)s', %(id)s", {"id": 7}),
    "clave de mas": ("SELECT %(id)s", {"id": 7, "tabla": "t"}),
    "params sin marcador": (f"SELECT DATE_FORMAT({F}, '%Y')", {"tabla": "t"}),
    "%s con dict": ("SELECT %s", {"id": 7}),
    "'?' + pyformat": ("SELECT '?', %(id)s", {"id": 7}),
    "marcador repetido": ("SELECT %(id)s, %(id)s", {"id": 7}),
}


def ex(cur, sql, args):
    try:
        cur.execute(sql, args) if args else cur.execute(sql)
        return cur.fetchall()
    except Exception as exc:  # noqa: BLE001
        return f"ERROR {type(exc).__name__}: {str(exc)[:80]}"


async def aio():
    conn = await aiomysql.connect(host=MARIA["host"], port=MARIA["port"], user=MARIA["user"],
                                  password=MARIA["password"], db=MARIA["database"])  # fmt: skip
    out = {}
    async with conn.cursor() as cur:
        for k, (sql, args) in CASES.items():
            try:
                await (cur.execute(sql, args) if args else cur.execute(sql))
                out[k] = await cur.fetchall()
            except Exception as exc:  # noqa: BLE001
                out[k] = f"ERROR {type(exc).__name__}: {str(exc)[:80]}"
    conn.close()
    return out


out = {"aiomysql": asyncio.run(aio())}
for name, module in (("mariadb", mariadb), ("pymysql", pymysql)):
    conn = module.connect(**MARIA)
    cur = conn.cursor()
    out[name] = {k: ex(cur, *c) for k, c in CASES.items()}
    if name == "mariadb":
        cur = conn.cursor(binary=True)
        out["mariadb bin"] = {k: ex(cur, *c) for k, c in CASES.items()}
for k in CASES:
    print(k, "::", CASES[k][0])
    for who in out:
        print(f"   {who:12} {out[who][k]}")
