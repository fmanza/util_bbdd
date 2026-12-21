"""Qué da el catálogo para REAL en MariaDB, MySQL y Oracle (sonda; crea y borra una tabla temporal)."""
import os
from sqlalchemy import create_engine, text

def probe(env, ddl, query, drop):
    url = os.environ.get(env)
    if not url:
        print(env, "sin URL"); return
    eng = create_engine(url)
    try:
        with eng.begin() as c:
            c.execute(text(ddl))
        with eng.connect() as c:
            print(env, [tuple(r) for r in c.execute(text(query))])
    finally:
        with eng.begin() as c:
            c.execute(text(drop))
        eng.dispose()

for env in ("UTIL_BBDD_TEST_MARIADB_URL", "UTIL_BBDD_TEST_MYSQL_URL"):
    probe(env, "CREATE TABLE zz_real_probe (r REAL, tb TINYBLOB)",
          "SELECT column_name, data_type, column_type FROM information_schema.columns WHERE table_name='zz_real_probe' AND table_schema=DATABASE()",
          "DROP TABLE IF EXISTS zz_real_probe")
probe("UTIL_BBDD_TEST_ORACLE_URL", "CREATE TABLE zz_real_probe (r REAL, l LONG)",
      "SELECT column_name, data_type, data_precision, data_scale FROM user_tab_columns WHERE table_name='ZZ_REAL_PROBE'",
      "DROP TABLE zz_real_probe")
