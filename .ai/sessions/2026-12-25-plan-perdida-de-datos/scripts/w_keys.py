import sys
from common import *
from util_bbdd import BulkCrud
from util_bbdd.bulk.options import ExecutionOptions
k=sys.argv[1]
url={"mysql":URL.create("mysql+pymysql","root",PW,"127.0.0.1",53307,"d"),"mariadb":URL.create("mariadb+mariadbconnector","root",PW,"127.0.0.1",53306,"d"),
"mssql":URL.create("mssql+pymssql","sa",PW,"127.0.0.1",51433,"master"),"oracle":URL.create("oracle+oracledb","app",PW,"127.0.0.1",51521,query={"service_name":"FREEPDB1"}),
"postgresql":URL.create("postgresql+psycopg","postgres",PW,"127.0.0.1",55432,"postgres"),"sqlite":"sqlite://"}[k]
e=create_engine(url)
if k!="sqlite":
    for _ in range(90):
        try:
            with e.connect(): break
        except Exception: time.sleep(1)
def reset(comp=False):
    try: sql(e,"drop table kt")
    except Exception: pass
    pk="primary key (cod,b)" if comp else "primary key (cod)"
    sql(e,f"create table kt(cod varchar(10) not null, b int not null, v varchar(9), {pk})",*[f"insert into kt values('{c}',1,'x')" for c in ("1234","01234","1234.0","7")])
rows=lambda:sorted(q(e,"select cod,v from kt"))
for val,name in ((1234,"int"),(1234.0,"float")):
  for comp in (False,True):
    reset(comp)
    d=pd.DataFrame({"cod":[val],"b":[1]})
    def f():
        BulkCrud(e).bulk_delete_from_df(d if comp else d[["cod"]],"kt"); return "quedan",[r[0] for r in rows()]
    t(f"{k} DELETE {name} comp={comp}",f)
    for st in (True,False):
        reset(comp)
        def g():
            BulkCrud(e,execution=ExecutionOptions(update_via_staging=st)).bulk_update_from_df(d.assign(v="NEW") if comp else pd.DataFrame({"cod":[val],"v":["NEW"]}),"kt"); return "cambiadas",[r[0] for r in rows() if r[1]=="NEW"]
        t(f"{k} UPDATE {name} comp={comp} staging={st}",g)
    reset(comp)
    if not comp: t(f"{k} preview {name}",lambda:("matches",BulkCrud(e).preview(d[["cod"]],"kt",operation="delete").matches))
reset()
def ins():
    BulkCrud(e).bulk_insert_from_df(pd.DataFrame({"cod":[55,66.0],"b":[1,1],"v":["i","i"]}).astype({"cod":object}),"kt"); return [r[0] for r in rows() if r[1]=="i"]
t(f"{k} INSERT int 55 y float 66.0",ins)
