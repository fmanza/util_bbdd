import os,secrets
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
u=make_url(os.environ["UTIL_BBDD_TEST_MSSQL_URL"]); a=create_engine(u,isolation_level="AUTOCOMMIT"); p="Aa1!"+secrets.token_hex(8)
R="ALTER ROLE db_datareader ADD MEMBER {u}"; D="GRANT SELECT ON SCHEMA::zz_p2 TO {u}"
G={"normal":[D],"role":[R],"noperm":[],"db":[D,"DENY VIEW DEFINITION TO {u}"],"dbrole":[R,"DENY VIEW DEFINITION TO {u}"],"viarole":[D,"CREATE ROLE zz_r2","ALTER ROLE zz_r2 ADD MEMBER {u}","DENY VIEW DEFINITION TO zz_r2"],"srv":[D,"EXEC master.sys.sp_executesql N'DENY VIEW ANY DEFINITION TO {u}'"],"public":[D,"DENY VIEW DEFINITION TO public"]}
Q={"schema":"SELECT SCHEMA_ID('zz_p2')","objs":"SELECT COUNT(*) FROM sys.objects WHERE schema_id=SCHEMA_ID('zz_p2')","perms c0":"SELECT COUNT(*) FROM sys.database_permissions WHERE class=0","deny":"SELECT COUNT(*) FROM sys.database_permissions WHERE state='D'","connect":"SELECT COUNT(*) FROM sys.database_permissions WHERE class=0 AND grantee_principal_id=DATABASE_PRINCIPAL_ID() AND permission_name='CONNECT'",
"srvdeny":"SELECT COUNT(*) FROM sys.server_permissions WHERE state='D'","srv_n":"SELECT COUNT(*) FROM sys.server_permissions","me":"SELECT COUNT(*) FROM sys.database_principals WHERE principal_id=DATABASE_PRINCIPAL_ID()","login":"SELECT COUNT(*) FROM sys.server_principals WHERE sid=SUSER_SID()","schemas":"SELECT COUNT(*) FROM sys.schemas","dbo":"SELECT COUNT(*) FROM sys.schemas WHERE name IN('dbo','sys')","myperm":"SELECT COUNT(*) FROM fn_my_permissions(NULL,'DATABASE')"}
def ex(s):
    with a.connect() as c: return c.exec_driver_sql(s)
ex("CREATE SCHEMA zz_p2"); ex("CREATE TABLE zz_p2.t(id INT)")
try:
    for k,gs in G.items():
        w=f"zz_q_{k}"; ex(f"CREATE LOGIN {w} WITH PASSWORD='{p}'"); ex(f"CREATE USER {w} FOR LOGIN {w}")
        for g in gs: ex(g.format(u=w))
        e=create_engine(u.set(username=w,password=p))
        with e.connect() as c: print(f"{k:8}",{n:c.exec_driver_sql(q).scalar() for n,q in Q.items()})
        e.dispose()
finally:
    ex("REVOKE VIEW DEFINITION TO public")
    for k in G:
        w=f"zz_q_{k}"
        with a.connect() as c:
            for r in c.exec_driver_sql(f"SELECT session_id FROM sys.dm_exec_sessions WHERE login_name='{w}'").all(): c.exec_driver_sql(f"KILL {r[0]}")
        for s in (f"DROP USER {w}",f"DROP LOGIN {w}"):
            try: ex(s)
            except Exception as x: print("!",str(x)[:120])
    for s in("DROP ROLE zz_r2","DROP TABLE zz_p2.t","DROP SCHEMA zz_p2"):
        try: ex(s)
        except Exception as x: print("!",str(x)[:120])
