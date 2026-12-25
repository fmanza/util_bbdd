from common import *
import asyncio
from decimal import Decimal
from util_bbdd import BulkCrud, AsyncDatabaseManager
from util_bbdd.bulk.options import ExecutionOptions
U={"postgresql":URL.create("postgresql+psycopg","postgres",PW,"127.0.0.1",55432,"postgres"),"mysql":URL.create("mysql+pymysql","root",PW,"127.0.0.1",53307,"d"),"mariadb":URL.create("mariadb+mariadbconnector","root",PW,"127.0.0.1",53306,"d"),"mssql":URL.create("mssql+pymssql","sa",PW,"127.0.0.1",51433,"master"),"oracle":URL.create("oracle+oracledb","app",PW,"127.0.0.1",51521,query={"service_name":"FREEPDB1"})}
for k,u in U.items():
    e=create_engine(u)
    for typ,row,key in (("numeric(6,2)",Decimal("1.23"),Decimal("1.234")),("varchar(5)","abcde","abcdeXYZ")):
        lit=f"'{row}'" if isinstance(row,str) else str(row)
        def pre():
            try: sql(e,"drop table kd")
            except Exception: pass
            sql(e,f"create table kd(c {typ} primary key,v varchar(9))",f"insert into kd values({lit},'x')")
        for st in (True,False):
            pre(); 
            try: BulkCrud(e,execution=ExecutionOptions(update_via_staging=st)).bulk_update_from_df(pd.DataFrame({"c":[key],"v":["NEW"]}),"kd"); r="sin error"
            except Exception as x: r=type(x).__name__
            print(k,typ,f"UPDATE clave {key} staging={st}:",r,"| filas cambiadas",q(e,"select count(*) from kd where v='NEW'")[0][0])
        pre()
        try: BulkCrud(e).bulk_delete_from_df(pd.DataFrame({"c":[key]}),"kd"); r="sin error"
        except Exception as x: r=type(x).__name__
        print(k,typ,f"DELETE clave {key}:",r,"| filas que quedan",q(e,"select count(*) from kd")[0][0])
async def main():
    m=AsyncDatabaseManager(db_type="mariadb",conn_params=dict(host="127.0.0.1",port=53306,user="root",password=PW,database="d",pool_size=1)); await m.init()
    for _ in range(3): print("async mariadb @@autocommit",await m.execute_custom_many("select @@autocommit"))
    await m.close()
try: asyncio.run(main())
except Exception as x: print("async EXC",type(x).__name__,str(x)[:200])
