"""MA-4 en PostgreSQL real: el search_path del plan se queda en la conexión del pool del Engine recibido."""
import logging; logging.disable(logging.CRITICAL)
from sqlalchemy import create_engine
from banco import PORT, PW, run, engine
from sqlalchemy import URL
from util_bbdd.migrate import MigrationPlanner
from util_bbdd.migrate.ir.models import CanonicalColumn, CanonicalTable
import pickle
from util_bbdd.migrate.emitters.postgresql import PostgreSQLDDLEmitter
from pathlib import Path
(a, k) = pickle.loads(Path("build/logs/b5/src_mysql.pkl").read_bytes())["postgresql"]
run(engine("postgresql"), ["DROP DATABASE IF EXISTS b5ma4", "CREATE DATABASE b5ma4"]); run(engine("postgresql", "b5ma4"), ["CREATE SCHEMA hr"])
eng = create_engine(URL.create("postgresql+psycopg", "postgres", PW, "127.0.0.1", PORT["postgresql"], "b5ma4"), pool_size=1)
def show():
    with eng.connect() as c: return c.exec_driver_sql("SHOW search_path").scalar()
def plan(schema):
    p = MigrationPlanner(source_engine="mysql", target_engine="postgresql", view_strategy="transpile", pg_schema=schema)._build_plan(a[0], PostgreSQLDDLEmitter(pg_schema=schema), *a[2:], **k)
    p.tables = [t for t in p.tables if t.name in ("e",)]; p.views = []
    return p
print("antes:", show()); plan("hr").execute(eng); print("después del plan con pg_schema=hr:", show())
plan(None).execute(eng, stop_on_error=False) if False else None
try: plan(None).execute(eng); print("segundo plan aplicado")
except Exception as x: print("segundo plan:", str(x).splitlines()[0][:200])
with eng.connect() as c: print(c.exec_driver_sql("SELECT schemaname, tablename FROM pg_tables WHERE tablename='e'").fetchall())
