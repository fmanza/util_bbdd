"""Collation de una columna con CHARACTER SET explícito y tabla con COLLATE propio (sonda; crea y borra una tabla)."""
import os
from sqlalchemy import create_engine, text

for env in ("UTIL_BBDD_TEST_MARIADB_URL", "UTIL_BBDD_TEST_MYSQL_URL"):
    eng = create_engine(os.environ[env])
    try:
        with eng.begin() as c:
            c.execute(text(
                "CREATE TABLE zz_coll_probe (a LONGTEXT, b LONGTEXT CHARACTER SET utf8mb4, "
                "c VARCHAR(10) CHARACTER SET utf8mb4, d LONGTEXT CHARACTER SET latin1) "
                "DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_spanish_ci"))
        with eng.connect() as c:
            rows = c.execute(text(
                "SELECT column_name, character_set_name, collation_name FROM information_schema.columns "
                "WHERE table_name='zz_coll_probe' AND table_schema=DATABASE() ORDER BY ordinal_position"))
            print(env, [tuple(r) for r in rows])
    finally:
        with eng.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS zz_coll_probe"))
        eng.dispose()
