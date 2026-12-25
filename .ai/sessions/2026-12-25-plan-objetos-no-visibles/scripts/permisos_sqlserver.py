import os,secrets
from sqlalchemy import create_engine,inspect
from sqlalchemy.engine import make_url
from util_bbdd.metadata.visibility import schema_visibility
u=make_url(os.environ["UTIL_BBDD_TEST_MSSQL_URL"]); a=create_engine(u,isolation_level="AUTOCOMMIT"); p="Aa1!"+secrets.token_hex(8)
R="ALTER ROLE db_datareader ADD MEMBER {u}"
G={x.lower()[:4]:[f"GRANT {x} ON SCHEMA::zz_pb TO {{u}}"] for x in("EXECUTE","VIEW DEFINITION")}
G|={"dbdeny":[R,"DENY VIEW DEFINITION TO {u}"],"srvdeny":[R,"@DENY VIEW ANY DEFINITION TO {u}"],"dbdenyx":["GRANT EXECUTE ON SCHEMA::zz_pb TO {u}","DENY VIEW DEFINITION TO {u}"],"schdeny":[R,"DENY VIEW DEFINITION ON SCHEMA::zz_pb TO {u}"],"objdeny":[R,"DENY VIEW DEFINITION ON zz_pb.t TO {u}"],"objsel":[R,"DENY SELECT ON zz_pb.t TO {u}"],"vdselx":["GRANT VIEW DEFINITION ON SCHEMA::zz_pb TO {u}","DENY SELECT ON zz_pb.t TO {u}"],"colsel":["GRANT SELECT(id) ON zz_pb.t TO {u}"]}
m=create_engine(u.set(database="master"),isolation_level="AUTOCOMMIT")
def ex(e,s):
    with e.connect() as c: c.exec_driver_sql(s)
for s in("CREATE SCHEMA zz_pb","CREATE TABLE zz_pb.t(id INT PRIMARY KEY,n INT)","CREATE VIEW zz_pb.v AS SELECT id FROM zz_pb.t","CREATE PROCEDURE zz_pb.p AS SELECT 1","CREATE FUNCTION zz_pb.fs(@a INT) RETURNS INT AS BEGIN RETURN @a END","CREATE FUNCTION zz_pb.fi(@a INT) RETURNS TABLE AS RETURN SELECT @a x","CREATE FUNCTION zz_pb.ft(@a INT) RETURNS @r TABLE(x INT) AS BEGIN RETURN END"): ex(a,s)
try:
    for k,gs in G.items():
        w=f"zz_pb_{k}"; ex(m,f"CREATE LOGIN {w} WITH PASSWORD='{p}'"); ex(a,f"CREATE USER {w} FOR LOGIN {w}")
        for g in gs: ex(m if g[0]=="@" else a,g.lstrip("@").format(u=w))
        e=create_engine(u.set(username=w,password=p))
        with e.connect() as c: o=sorted(r[0] for r in c.exec_driver_sql("SELECT name FROM sys.objects WHERE schema_id=SCHEMA_ID('zz_pb') AND type IN('U','V','P','FN','IF','TF')"))
        v=schema_visibility(inspect(e),"zz_pb"); T={"t","v"}<=set(o); X={"p","fs","fi","ft"}<=set(o)
        print(f"{k:9}",o,"tablas",v.tables,"rutinas",v.routines,"" if (v.tables<=T and v.routines<=X) else "<<< MAL"); e.dispose()
finally:
    for k in G:
        w=f"zz_pb_{k}"
        with a.connect() as c:
            for r in c.exec_driver_sql(f"SELECT session_id FROM sys.dm_exec_sessions WHERE login_name='{w}'").all(): c.exec_driver_sql(f"KILL {r[0]}")
        for s in(f"DROP USER {w}",f"DROP LOGIN {w}"):
            try: ex(a,s)
            except Exception as x: print("!",s,str(x)[:90])
    for s in("DROP VIEW zz_pb.v","DROP TABLE zz_pb.t","DROP PROCEDURE zz_pb.p","DROP FUNCTION zz_pb.fs","DROP FUNCTION zz_pb.fi","DROP FUNCTION zz_pb.ft","DROP SCHEMA zz_pb"): ex(a,s)
