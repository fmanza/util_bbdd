from common import *
from util_bbdd import BulkCrud
from util_bbdd.bulk.options import ExecutionOptions
import sqlite3
for k,u in (("mysql",URL.create("mysql+pymysql","root",PW,"127.0.0.1",53307,"d")),("mariadb",URL.create("mariadb+mariadbconnector","root",PW,"127.0.0.1",53306,"d"))):
    e=create_engine(u)
    for key in ("1234abc","abc"):
        def pre(): sql(e,"drop table if exists ki","create table ki(id int primary key,v varchar(9))","insert into ki values(0,'x'),(1234,'x')")
        pre(); t(f"{k} DELETE {key!r} PK INT",lambda:(BulkCrud(e).bulk_delete_from_df(pd.DataFrame({"id":[key]}),"ki"),"quedan",q(e,"select id from ki"))[1:]); print("  quedan",q(e,"select id from ki"))
        for st in (True,False):
            pre(); t(f"{k} UPDATE {key!r} staging={st}",lambda:BulkCrud(e,execution=ExecutionOptions(update_via_staging=st)).bulk_update_from_df(pd.DataFrame({"id":[key],"v":["NEW"]}),"ki")); print("  cambiadas",q(e,"select id from ki where v='NEW'"))
# prototipo BK-04: clave como texto
for k,u in (("mysql",URL.create("mysql+pymysql","root",PW,"127.0.0.1",53307,"d")),("mssql",URL.create("mssql+pymssql","sa",PW,"127.0.0.1",51433,"master")),("oracle",URL.create("oracle+oracledb","app",PW,"127.0.0.1",51521,query={"service_name":"FREEPDB1"})),("postgresql",URL.create("postgresql+psycopg","postgres",PW,"127.0.0.1",55432,"postgres"))):
    e=create_engine(u)
    try: sql(e,"drop table kt")
    except Exception: pass
    sql(e,"create table kt(cod varchar(10) primary key,v varchar(9))",*[f"insert into kt values('{c}','x')" for c in ("1234","01234","1234.0","7")])
    d=pd.DataFrame({"cod":["1234"]})
    t(f"{k} preview texto",lambda:BulkCrud(e).preview(d,"kt",operation="delete").matches)
    t(f"{k} UPDATE fila a fila texto",lambda:BulkCrud(e,execution=ExecutionOptions(update_via_staging=False)).bulk_update_from_df(d.assign(v="NEW"),"kt")); print("  cambiadas",q(e,"select cod from kt where v='NEW'"))
    t(f"{k} DELETE texto",lambda:BulkCrud(e).bulk_delete_from_df(d,"kt")); print("  quedan",sorted(q(e,"select cod from kt")))
