"""PostgreSQL: el catálogo se ve entero sin ningún permiso sobre el schema."""
import os, time, psycopg, logging
from sqlalchemy import create_engine, inspect, URL
from util_bbdd import SchemaComparator
logging.disable(logging.CRITICAL)
P, R = os.environ["RV_PWD"], os.environ["RV_RO"]
for _ in range(60):
    try: c = psycopg.connect(host="127.0.0.1", port=58432, user="postgres", password=P, autocommit=True); break
    except Exception: time.sleep(0.5)
for q in ("DROP SCHEMA IF EXISTS app CASCADE", "CREATE SCHEMA app", "CREATE TABLE app.t (id INT PRIMARY KEY, n INT DEFAULT 5)", "CREATE TABLE app.t2 (id INT PRIMARY KEY, t_id INT CONSTRAINT fk1 REFERENCES app.t(id))",
          "CREATE VIEW app.v AS SELECT id FROM app.t", "CREATE FUNCTION app.f(a INT) RETURNS INT LANGUAGE sql AS 'SELECT a'", "CREATE PROCEDURE app.p() LANGUAGE sql AS 'SELECT 1'",
          "REVOKE ALL ON FUNCTION app.f(INT) FROM PUBLIC", "REVOKE ALL ON PROCEDURE app.p() FROM PUBLIC", f"CREATE ROLE lector LOGIN PASSWORD '{R}'"): c.execute(q)
i = lambda u, p: inspect(create_engine(URL.create("postgresql+psycopg", u, p, "127.0.0.1", 58432, "postgres")))
d = SchemaComparator().compare(i("lector", R), i("postgres", P), source_schema="app", target_schema="app", include_routines=True)
print("lector sin permisos / dueño:", d.table_diffs, d.view_diffs, d.routine_diffs, d.not_compared)
