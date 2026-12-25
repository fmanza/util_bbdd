import os,sys,secrets
from sqlalchemy import create_engine,inspect
from sqlalchemy.engine import make_url
from util_bbdd.metadata.visibility import schema_visibility
eng=sys.argv[1]; u=make_url(os.environ[f"UTIL_BBDD_TEST_{eng}_URL"]); a=create_engine(u,isolation_level="AUTOCOMMIT"); p="Aa1"+secrets.token_hex(8)
G={"cols":["GRANT SELECT (id,n) ON zz_pb.t2 TO {u}"],"del":["GRANT DELETE ON zz_pb.* TO {u}"],"idx":["GRANT INDEX ON zz_pb.* TO {u}"],"alter":["GRANT ALTER ON zz_pb.* TO {u}"],"create":["GRANT CREATE ON zz_pb.* TO {u}"],"drop":["GRANT DROP ON zz_pb.* TO {u}"],
"ins":["GRANT INSERT ON zz_pb.* TO {u}"],"upd":["GRANT UPDATE ON zz_pb.* TO {u}"],"ref":["GRANT REFERENCES ON zz_pb.* TO {u}"],"sel":["GRANT SELECT ON zz_pb.* TO {u}"]}
q=lambda c,s:[tuple(r) for r in c.exec_driver_sql(s)]
with a.connect() as c:
    for s in ["DROP DATABASE IF EXISTS zz_pb","CREATE DATABASE zz_pb","CREATE TABLE zz_pb.t(id INT PRIMARY KEY)","CREATE TABLE zz_pb.t2(id INT PRIMARY KEY,n INT,secreto INT,KEY ix(secreto),CONSTRAINT fkc FOREIGN KEY(n) REFERENCES zz_pb.t(id) ON DELETE CASCADE, CONSTRAINT ck CHECK (secreto>0))"]: c.exec_driver_sql(s)
    for k,gs in G.items():
        c.exec_driver_sql(f"CREATE USER zz_pb_{k} IDENTIFIED BY '{p}'")
        for g in gs: c.exec_driver_sql(g.format(u=f"zz_pb_{k}"))
try:
    for k in G:
        e=create_engine(u.set(username=f"zz_pb_{k}",password=p,database="zz_pb"))
        with e.connect() as c:
            W="WHERE TABLE_SCHEMA='zz_pb'"
            print(eng,k,"tablas",len(q(c,f"SELECT 1 FROM information_schema.TABLES {W}")),"cols",[r[0] for r in q(c,f"SELECT COLUMN_NAME FROM information_schema.COLUMNS {W} AND TABLE_NAME='t2'")],
              "idx",[r[0] for r in q(c,f"SELECT INDEX_NAME FROM information_schema.STATISTICS {W} AND TABLE_NAME='t2'")],"refc",q(c,"SELECT CONSTRAINT_NAME,DELETE_RULE FROM information_schema.REFERENTIAL_CONSTRAINTS WHERE CONSTRAINT_SCHEMA='zz_pb'"),
              "tc",[r[0] for r in q(c,f"SELECT CONSTRAINT_NAME FROM information_schema.TABLE_CONSTRAINTS {W} AND TABLE_NAME='t2'")],"chk",len(q(c,"SELECT 1 FROM information_schema.CHECK_CONSTRAINTS WHERE CONSTRAINT_SCHEMA='zz_pb'")))
        v=schema_visibility(inspect(e),"zz_pb"); print("    ve:",v.tables,v.routines); e.dispose()
finally:
    with a.connect() as c:
        for k in G: c.exec_driver_sql(f"DROP USER zz_pb_{k}")
        c.exec_driver_sql("DROP DATABASE zz_pb")
        if eng=="MYSQL":
            c.exec_driver_sql("CREATE DATABASE `zz_p_x`"); c.exec_driver_sql("SET GLOBAL partial_revokes=ON")
            for s in (f"CREATE USER zz_pr IDENTIFIED BY '{p}'",f"CREATE USER zz_pr2 IDENTIFIED BY '{p}'","GRANT SELECT ON *.* TO zz_pr","REVOKE SELECT ON `zz_p_x`.* FROM zz_pr","GRANT ALL ON `zz_p\\_x`.* TO zz_pr2","GRANT ALL ON `zz_p_x`.* TO zz_pr2"): 
                try: c.exec_driver_sql(s)
                except Exception as x: print("!",s,str(x)[:150])
            for w in("zz_pr","zz_pr2"): print(w,[r[0] for r in q(c,f"SHOW GRANTS FOR {w}")])
            for s in ("DROP USER zz_pr","DROP USER zz_pr2","SET GLOBAL partial_revokes=OFF","DROP DATABASE `zz_p_x`"): c.exec_driver_sql(s)
