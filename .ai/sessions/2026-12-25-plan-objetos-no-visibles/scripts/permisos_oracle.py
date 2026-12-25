import os,secrets
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
u=make_url(os.environ["UTIL_BBDD_TEST_ORACLE_URL"]); a=create_engine(u,isolation_level="AUTOCOMMIT"); p="Aa1"+secrets.token_hex(8)
with a.connect() as c:
    for s in(f'CREATE USER zz_pb IDENTIFIED BY "{p}"',"CREATE PROCEDURE zz_pb.p1 AS BEGIN NULL; END;"): c.exec_driver_sql(s)
    for v in("EXECUTE","CREATE","ALTER","DROP","DEBUG"):
        w=f"zz_pb_{v}"; c.exec_driver_sql(f'CREATE USER {w} IDENTIFIED BY "{p}"'); c.exec_driver_sql(f"GRANT CREATE SESSION, {v} ANY PROCEDURE TO {w}")
        e=create_engine(u.set(username=w,password=p))
        with e.connect() as d: print(v,[r[0] for r in d.exec_driver_sql("SELECT object_name FROM all_objects WHERE owner='ZZ_PB'")])
        e.dispose(); c.exec_driver_sql(f"DROP USER {w}")
    c.exec_driver_sql("DROP USER zz_pb CASCADE")
