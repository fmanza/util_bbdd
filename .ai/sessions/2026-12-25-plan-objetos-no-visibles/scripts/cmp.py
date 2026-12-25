"""Mismo schema leído por el dueño y por otro usuario: toda diferencia es falsa."""
import os, sys, logging, tempfile, pathlib
from sqlalchemy import create_engine, inspect, URL
from util_bbdd import SchemaComparator
from util_bbdd.comparar.reporters import SqlDiffReporter
logging.disable(logging.CRITICAL)
P, R = os.environ["RV_PWD"], os.environ["RV_RO"]
E = {"mssql": ("mssql+pymssql", 58433, "sa", "nv", "app", "sqlserver", {}),
     "maria": ("mariadb+pymysql", 58307, "root", "app", "app", "mariadb", {}), "mysql": ("mysql+pymysql", 58306, "root", "app", "app", "mysql", {}),
     "oracle": ("oracle+oracledb", 58521, "app", None, "APP", "oracle", {"service_name": "FREEPDB1"})}
drv, port, owner, db, schema, dia, qs = E[sys.argv[1]]
def ins(u, p): return inspect(create_engine(URL.create(drv, u, p, "127.0.0.1", port, db, query=qs)))
def show(title, a, b):
    d = SchemaComparator().compare(a, b, source_schema=schema, target_schema=schema, include_routines=True)
    f = SqlDiffReporter(dia, a, schema).render(d, pathlib.Path(tempfile.mkdtemp()) / "x.sql")
    print(f"  {title}")
    print("    tablas ", [(t.table_name, t.status, [(x.fk_name, x.status) for x in t.fk_diffs]) for t in d.table_diffs])
    print("    vistas ", [(v.view_name, v.status) for v in d.view_diffs], " rutinas", [(r.routine_name, r.status) for r in d.routine_diffs])
    print("    not_compared", [(n.code, n.object_name) for n in d.not_compared])
    print("    script ", [l for l in f.read_text(encoding="utf-8").splitlines() if l.startswith(("DROP", "ALTER", "CREATE", "IF "))])
for u in sys.argv[2:]:
    print("==", sys.argv[1], u)
    show("origen=limitado, destino=dueño", ins(u, R), ins(owner, P))
    show("origen=dueño, destino=limitado", ins(owner, P), ins(u, R))
