import os,sys,secrets
from sqlalchemy import create_engine,inspect
from sqlalchemy.engine import make_url
from util_bbdd.metadata.visibility import schema_visibility
eng=sys.argv[1]; u=make_url(os.environ[f"UTIL_BBDD_TEST_{eng}_URL"]); a=create_engine(u,isolation_level="AUTOCOMMIT"); p="Aa1"+secrets.token_hex(8)
if eng=="MARIADB": u=u.set(drivername="mysql+pymysql")
X="zzpq"; Y="zzp_r"
G={"exec%+all":(X,["GRANT EXECUTE ON `zzp%`.* TO {u}","GRANT ALL ON `zzpq`.* TO {u}"]),"all%+exec":(X,["GRANT ALL ON `zzp%`.* TO {u}","GRANT EXECUTE ON `zzpq`.* TO {u}"]),
"all%+sel":(X,["GRANT ALL ON `zzp%`.* TO {u}","GRANT SELECT ON `zzpq`.* TO {u}"]),"dos%":(X,["GRANT EXECUTE ON `zz%`.* TO {u}","GRANT SELECT ON `zzp%`.* TO {u}"]),
"esc+%":(Y,["GRANT SELECT ON `zzp\\_r`.* TO {u}","GRANT ALL ON `zzp%`.* TO {u}"]),"esc+_":(Y,["GRANT SELECT ON `zzp\\_r`.* TO {u}","GRANT ALL ON `zzp_r`.* TO {u}"]),"_":(Y,["GRANT SELECT ON `zzp_r`.* TO {u}"])}
if eng=="MYSQL": G|={"revall":(X,["GRANT ALL ON *.* TO {u}","REVOKE ALL ON `zzpq`.* FROM {u}"]),"revesc":(Y,["GRANT SELECT,INSERT,EXECUTE ON *.* TO {u}","REVOKE SELECT,INSERT,EXECUTE ON `zzp\\_r`.* FROM {u}"]),"revsel":(X,["GRANT SELECT,INSERT ON *.* TO {u}","REVOKE SELECT ON `zzpq`.* FROM {u}"])}
with a.connect() as c:
    q=lambda s:c.exec_driver_sql(s.replace("%","%%"))
    try:
        for d in(X,Y):
            for s in(f"CREATE DATABASE {d}",f"CREATE TABLE {d}.t(id INT PRIMARY KEY,b INT)",f"CREATE PROCEDURE {d}.p() SELECT 1"): q(s)
        for i,(k,(d,gs)) in enumerate(G.items()):
            w=f"zz_g{i}"; q(f"CREATE USER {w} IDENTIFIED BY '{p}'")
            if k=="revall": q("SET GLOBAL partial_revokes=ON")
            for g in gs: q(g.format(u=w))
            e=create_engine(u.set(username=w,password=p,database="information_schema"))
            with e.connect() as z:
                n=lambda t,col,x="":z.exec_driver_sql(f"SELECT COUNT(*) FROM information_schema.{t} WHERE {col}='{d}'").scalar()
                real=(n("TABLES","TABLE_SCHEMA")==1,n("ROUTINES","ROUTINE_SCHEMA")==1,n("COLUMNS","TABLE_SCHEMA")==2)
                gr=[r[0] for r in z.exec_driver_sql("SHOW GRANTS")] if k.startswith("rev") else ""
            v=schema_visibility(inspect(e),d); calc=(v.tables,v.routines,v.columns); e.dispose()
            print(eng,f"{k:10} real {real} calculado {calc}","<<< MAL" if any(c and not r for c,r in zip(calc,real)) else "prudente" if calc!=real else "",gr)
    finally:
        if eng=="MYSQL":
            for i,k in enumerate(G):
                if k.startswith("rev"): q(f"DROP USER IF EXISTS zz_g{i}")
            q("SET GLOBAL partial_revokes=OFF")
        for i in range(len(G)): q(f"DROP USER IF EXISTS zz_g{i}")
        for d in(X,Y): q(f"DROP DATABASE IF EXISTS {d}")
