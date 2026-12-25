from common import *
from util_bbdd import BulkCrud, SyncDatabaseManager
import util_bbdd.bulk._execution.maintenance as M
from sqlalchemy import inspect,MetaData,Table
pg=wait(create_engine(URL.create("postgresql+psycopg","postgres",PW,"127.0.0.1",55432,"postgres")))
# BK-03
def pre(): sql(pg,"drop table if exists h3","drop table if exists p3","create table p3(id int primary key)","insert into p3 values(1)","create table h3(id int primary key,p int references p3(id))")
orig=M.orphan_check_sql
def trig(): return q(pg,"select tgenabled,count(*) from pg_trigger where tgrelid='h3'::regclass group by 1")
import contextlib
class NP:  # prototipo: SAVEPOINT por consulta
    pass
real=BulkCrud._check_fk_orphans if hasattr(BulkCrud,"_check_fk_orphans") else None
def run(proto):
    pre(); M.orphan_check_sql=lambda *a,**k:"select pg_sleep(3)"
    b=BulkCrud(create_engine(pg.url,connect_args={"options":"-c statement_timeout=800"}))
    cls=next(c for c in vars(M).values() if isinstance(c,type) and "_check_fk_orphans" in c.__dict__); o=cls._check_fk_orphans
    if proto:
        class W:
            def __init__(s,c): s.c=c
            def execute(s,*a,**k):
                with s.c.begin_nested(): return s.c.execute(*a,**k)
            def __getattr__(s,n): return getattr(s.c,n)
        cls._check_fk_orphans=lambda s,conn,*a:o(s,W(conn),*a)
    try:
        with b.bulk_session():
            with b.maintenance_scope("h3") as ms: b.bulk_insert_from_df(pd.DataFrame({"id":[1,2],"p":[1,1]}),"h3")
        return "filas",q(pg,"select count(*) from h3"),"resultados",getattr(ms,"constraint_results",None),"triggers",trig()
    finally: cls._check_fk_orphans=o; M.orphan_check_sql=orig
t("BK-03 hoy",lambda:run(False)); t("BK-03 con SAVEPOINT",lambda:run(True))
