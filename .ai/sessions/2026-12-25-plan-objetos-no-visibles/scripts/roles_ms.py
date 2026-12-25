import os,pymssql
from sqlalchemy import create_engine, inspect, URL
from util_bbdd.metadata.visibility import schema_visibility
P,R=os.environ["RV_PWD"],os.environ["RV_RO"]
c=pymssql.connect("127.0.0.1","sa",P,"nv",port="58433",autocommit=True);k=c.cursor()
for q in (f"IF SUSER_ID('rol_u') IS NULL CREATE LOGIN rol_u WITH PASSWORD='{R}', CHECK_POLICY=OFF","IF USER_ID('rol_u') IS NULL BEGIN CREATE USER rol_u FOR LOGIN rol_u; CREATE ROLE rr; ALTER ROLE rr ADD MEMBER rol_u; GRANT VIEW DEFINITION ON SCHEMA::app TO rr; DENY VIEW DEFINITION ON app.p1 TO rr END"): k.execute(q)
for u in ("sa","dbo_ow","reader","rd_exec","rd_exec1","rd_vdsch","rd_vddb","rd_vd_deny","rd_alter","rd_refs","rd_ddl","one_tab","one_t2","rd_deny","rol_u"):
    e=create_engine(URL.create("mssql+pymssql",u,P if u=="sa" else R,"127.0.0.1",58433,"nv")); print(f"{u:11}",schema_visibility(inspect(e),"app"))
