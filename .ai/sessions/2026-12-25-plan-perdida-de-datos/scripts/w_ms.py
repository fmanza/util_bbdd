from common import *
from sqlalchemy import inspect
m=create_engine(URL.create("mssql+pymssql","sa",PW,"127.0.0.1",51433,"master"),isolation_level="AUTOCOMMIT")
for d in ("a1","a2"):
    with m.connect() as c: c.exec_driver_sql(f"if db_id('{d}') is null create database {d}")
s,e=[create_engine(URL.create("mssql+pymssql","sa",PW,"127.0.0.1",51433,d)) for d in ("a1","a2")]
def pre(rule,rows=True):
    for x in (s,e): sql(x,"drop view if exists vw","drop table if exists vw","drop table if exists h","drop table if exists p","create table p(id int primary key,n varchar(9))")
    sql(s,"insert into p values(1,'a')"); sql(e,f"create table h(id int primary key,p_id int default 9 references p(id) on delete {rule})","insert into p values(1,'old'),(9,'nueve')",*(["insert into h values(10,1)"] if rows else []))
for r in ("cascade","set null","no action"):
    pre(r); t(f"DP-1 mssql {r}",lambda:dump(s,e,["p"],truncate_target=True)); print("  hija",q(e,"select id,p_id from h"))
print("regla en catalogo",q(e,"select delete_referential_action_desc from sys.foreign_keys"))
pre("cascade"); t("otra caja",lambda:dump(s,e,["P"],truncate_target=True))
with s.begin() as c: c.exec_driver_sql("create view vw as select id,n from p")
sql(e,"create table vw(id int,n varchar(9))"); t("vista como origen",lambda:dump(s,e,["vw"],truncate_target=True))
