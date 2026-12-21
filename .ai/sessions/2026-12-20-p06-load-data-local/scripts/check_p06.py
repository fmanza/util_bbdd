"""Spike B-5: seguridad (servidor falso) y fidelidad (valores hostiles) de ``p06_loader``.

Uso:
    python check_p06.py rogue <puerto>   # contra scripts/rogue_server.py: SELECT 1 y LOAD no deben entregar el señuelo
    python check_p06.py fidelity         # contra UTIL_BBDD_TEST_MARIADB_URL: ida y vuelta de valores hostiles
"""

from __future__ import annotations

import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
from p06_loader import BufferLoadConnection, load_sql, serialize  # noqa: E402


def quote(name: str) -> str:
    return "`" + name.replace("`", "``") + "`"


def rogue(port: int) -> None:
    conn = BufferLoadConnection(host="127.0.0.1", port=port, user="u", password="p", database="d", ssl_disabled=True)
    with conn.cursor() as cur:
        cur.execute("SELECT 1")
    print("cliente: SELECT 1 terminado")


def fidelity() -> None:
    from sqlalchemy.engine import make_url

    u = make_url(os.environ["UTIL_BBDD_TEST_MARIADB_URL"])
    conn = BufferLoadConnection(host=u.host, port=u.port, user=u.username, password=u.password, database=u.database,
                                charset="utf8mb4")
    hostile = ["tab\there", "nl\nhere", "cr\rhere", "back\\slash", "\\N", "N", "nul\0here", "ñandú €𝄞", "", "  pad  ",
               "a\\tb", "fin\\", None]
    df = pd.DataFrame({
        "id": range(1, len(hostile) + 1),
        "s": hostile,
        "f": [1.5, float("nan"), 1e-300, -0.0, 3.141592653589793, None, 2.0, 7.25, 0.1, 1e300, 5.0, 6.0, 8.0],
        "d": pd.to_datetime(["2026-01-01 00:00:00.123456"] * len(hostile)),
    })
    with conn.cursor() as cur:
        cur.execute("DROP TABLE IF EXISTS zz_p06_fid")
        cur.execute("CREATE TABLE zz_p06_fid (id INT PRIMARY KEY, s VARCHAR(50), f DOUBLE, d DATETIME(6))"
                    " CHARACTER SET utf8mb4")
    n = conn.load(load_sql("zz_p06_fid", list(df.columns), quote), serialize(df))
    with conn.cursor() as cur:
        cur.execute("SHOW WARNINGS")
        warnings = cur.fetchall()
        cur.execute("SELECT id, s, f, d FROM zz_p06_fid ORDER BY id")
        rows = cur.fetchall()
        cur.execute("DROP TABLE zz_p06_fid")
    conn.commit()
    conn.close()
    bad = 0
    for (rid, s, f, d), exp_s, exp_f in zip(rows, hostile, df["f"], strict=True):
        exp_s = None if exp_s is None else exp_s.strip()
        exp_f = None if pd.isna(exp_f) else exp_f
        if s != exp_s or f != exp_f or d != df["d"][0].to_pydatetime():
            bad += 1
            print("DIFERENCIA", rid, repr(s), repr(exp_s), f, exp_f, d)
    print(f"filas={n} leídas={len(rows)} diferencias={bad} avisos={list(warnings)}")


if __name__ == "__main__":
    rogue(int(sys.argv[2])) if sys.argv[1] == "rogue" else fidelity()
