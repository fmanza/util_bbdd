"""Sonda de los 7 fallos de bulk en Oracle 11 (sesión 2026-12-21-oracle11-bulk).

Se lanza en el contenedor thick contra Oracle 11 o 23 (``o11.sh``); la URL viene del entorno y no se imprime.
"""

from __future__ import annotations

import os
import sys

import sqlalchemy as sa

if os.environ.get("THICK"):
    import oracledb

    oracledb.init_oracle_client(lib_dir=os.environ.get("ORACLE_CLIENT_LIB"))

from util_bbdd.metadata import facts

engine = sa.create_engine(os.environ["UTIL_BBDD_TEST_ORACLE_URL"])
T = "ZZ_O11_SONDA"
with engine.begin() as conn:
    print("versión:", conn.execute(sa.text("SELECT banner FROM v$version WHERE ROWNUM = 1")).scalar())
    print("usuario:", conn.execute(sa.text("SELECT USER FROM DUAL")).scalar())
    for stmt in (f"DROP TABLE {T} PURGE",):
        try:
            conn.execute(sa.text(stmt))
        except sa.exc.DatabaseError:
            pass
    conn.execute(sa.text(f"CREATE TABLE {T} (id NUMBER PRIMARY KEY, code VARCHAR2(20))"))
    conn.execute(sa.text(f"CREATE UNIQUE INDEX UX_{T} ON {T} (code)"))
with engine.connect() as conn:
    for f in facts.unique_indexes(conn, None, T):
        print("hecho:", f.name, f.kind, f.columns, "ddl:", (f.ddl or "")[:60], "error:", f.ddl_error)
    for sql in ("SELECT DBMS_METADATA.GET_DDL('INDEX', :n, USER) FROM DUAL",
                "SELECT DBMS_METADATA.GET_DDL('INDEX', :n, NVL(UPPER(:o), USER)) FROM DUAL"):
        try:
            v = conn.execute(sa.text(sql), {"n": f"UX_{T}", "o": None}).scalar()
            print("GET_DDL ok:", str(v.read() if hasattr(v, "read") else v).strip()[:70])
        except Exception as exc:  # noqa: BLE001
            print("GET_DDL error:", str(exc).splitlines()[0][:200])
with engine.begin() as conn:
    conn.execute(sa.text(f"DROP TABLE {T} PURGE"))
sys.exit(0)
