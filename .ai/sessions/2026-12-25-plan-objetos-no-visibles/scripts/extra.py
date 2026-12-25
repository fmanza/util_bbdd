import os, sys, time, statistics, logging
from sqlalchemy import create_engine, inspect, URL, text
from util_bbdd import SchemaComparator
from util_bbdd.metadata.source import CatalogSource
from util_bbdd.metadata.model import Kind
from util_bbdd.metadata.visibility import schema_visibility
logging.disable(logging.CRITICAL)
P,R=os.environ["RV_PWD"],os.environ["RV_RO"]
drv,port,owner,db,users=sys.argv[1],int(sys.argv[2]),sys.argv[3],sys.argv[4],sys.argv[5:]
eng=lambda u,p: create_engine(URL.create(drv,u,p,"127.0.0.1",port,db))
for u in [owner,*users]:
    e=eng(u,P if u==owner else R); s=CatalogSource.from_engine(e).snapshot("app",kinds={Kind.TRIGGERS,Kind.OBJECT_COUNTS,Kind.ROUTINES}|({Kind.SEQUENCES} if "mysql+" not in drv else set()))
    print(drv,u,"triggers",len(s.triggers()),"rutinas",len(s.routines()),"recuentos",{o.code:o.count for o in s.object_counts() if o.code in("TRIGGERS","EVENTS","SEQUENCES","USER_TYPES")}, "| secuencias", len(s.data.get(Kind.SEQUENCES,())))
i=inspect(eng(owner,P)); schema_visibility(i,"app"); t=[]
for _ in range(20):
    a=time.perf_counter(); schema_visibility(i,"app"); t.append(time.perf_counter()-a)
print("  coste por lado (mediana ms):",round(statistics.median(t)*1000,1))
# diferencias reales: dueño frente a dueño, con otra base/schema
e=eng(owner,P)
with e.connect() as c:
    c=c.execution_options(isolation_level="AUTOCOMMIT")
    if "mssql" in drv:
        c.execute(text("IF OBJECT_ID('otro.solo') IS NULL EXEC('CREATE PROCEDURE otro.solo AS SELECT 1')")); c.execute(text("DROP TABLE IF EXISTS otro.extra; CREATE TABLE otro.extra (id INT PRIMARY KEY)")); o="otro"
        c.execute(text("DROP PROCEDURE IF EXISTS otro.p2"))
    else:
        c.execute(text("DROP DATABASE IF EXISTS otro")); c.execute(text("CREATE DATABASE otro")); c.execute(text("CREATE TABLE otro.extra (id INT PRIMARY KEY)")); c.execute(text("CREATE PROCEDURE otro.solo() SELECT 1")); o="otro"
d=SchemaComparator().compare(inspect(e),inspect(eng(owner,P)),source_schema="app",target_schema=o,include_routines=True)
print("  dueño/dueño:",[(x.table_name,x.status) for x in d.table_diffs],[(x.view_name,x.status) for x in d.view_diffs],[(x.routine_name,x.status) for x in d.routine_diffs],d.not_compared)
