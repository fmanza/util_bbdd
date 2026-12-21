"""Marca de PK de los índices en el catálogo de Oracle (``Kind.INDEXES``), 11 frente a 23 (sesión 2026-12-21-oracle11-bulk)."""

import os

import sqlalchemy as sa

if os.environ.get("THICK"):
    import oracledb

    oracledb.init_oracle_client(lib_dir=os.environ.get("ORACLE_CLIENT_LIB"))
from util_bbdd.metadata.oracle.catalog import _SQL
from util_bbdd.metadata.model import Kind

engine = sa.create_engine(os.environ["UTIL_BBDD_TEST_ORACLE_URL"])
T = "ZZ_O11_CAT"
sql, _ = _SQL[Kind.INDEXES]
with engine.begin() as conn:
    try:
        conn.execute(sa.text(f"DROP TABLE {T} PURGE"))
    except sa.exc.DatabaseError:
        pass
    conn.execute(sa.text(f"CREATE TABLE {T} (id NUMBER PRIMARY KEY, code VARCHAR2(20) UNIQUE, a NUMBER)"))
    conn.execute(sa.text(f"CREATE INDEX IX_{T} ON {T} (a)"))
    schema = conn.execute(sa.text("SELECT USER FROM DUAL")).scalar()
    for row in conn.execute(sa.text(sql.format(filter=f" AND i.table_name = '{T}'")), {"schema": schema}):
        print("índice:", row[1], row[2], "columna:", row[4], "es_pk:", row[7])
    conn.execute(sa.text(f"DROP TABLE {T} PURGE"))
