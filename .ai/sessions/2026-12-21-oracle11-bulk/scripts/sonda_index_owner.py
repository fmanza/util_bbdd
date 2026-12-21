"""¿Rellena Oracle ALL_CONSTRAINTS.INDEX_OWNER? (sesión 2026-12-21-oracle11-bulk)."""

import os

import sqlalchemy as sa

if os.environ.get("THICK"):
    import oracledb

    oracledb.init_oracle_client(lib_dir=os.environ.get("ORACLE_CLIENT_LIB"))
engine = sa.create_engine(os.environ["UTIL_BBDD_TEST_ORACLE_URL"])
T = "ZZ_O11_IOWN"
with engine.begin() as conn:
    try:
        conn.execute(sa.text(f"DROP TABLE {T} PURGE"))
    except sa.exc.DatabaseError:
        pass
    conn.execute(sa.text(f"CREATE TABLE {T} (id NUMBER PRIMARY KEY, code VARCHAR2(20) UNIQUE)"))
    for row in conn.execute(sa.text(
        "SELECT constraint_name, constraint_type, owner, index_owner, index_name FROM all_constraints "
        f"WHERE table_name = '{T}' AND constraint_type IN ('P','U')"
    )):
        print(tuple(row))
    conn.execute(sa.text(f"DROP TABLE {T} PURGE"))
