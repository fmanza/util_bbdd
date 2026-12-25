from common import *
import util_bbdd.dump._same_server as SS, util_bbdd.dump.orchestrator as O
from util_bbdd._core.exceptions import DumpError
a=create_engine(URL.create("mysql+pymysql","root",PW,"127.0.0.1",53306,"d")); b=create_engine(URL.create("mariadb+pymysql","root",PW,"127.0.0.1",53306,"d")); my=create_engine(URL.create("mysql+pymysql","root",PW,"127.0.0.1",53307,"d"))
def pre(): sql(b,"drop table if exists s1","create table s1(id int primary key)","insert into s1 values(1),(2)")
pre(); t("DP-3 hoy",lambda:dump(a,b,["s1"],truncate_target=True)); print("  filas",q(b,"select count(*) from s1"))
print("sonda _mysql mysql/mariadb mismo servidor:",SS._mysql(a,b)," servidores distintos:",SS._mysql(my,b))
la,lb=SS.location(a,None),SS.location(b,None); print("table_key iguales",la.table_key("s1")==lb.table_key("s1"))
m=create_engine(URL.create("mssql+pymssql","sa",PW,"127.0.0.1",51433,"a2"))
print("mssql reglas",q(m,"select object_name(parent_object_id),object_name(referenced_object_id),delete_referential_action_desc from sys.foreign_keys"))
s=create_engine("sqlite://"); 
with s.connect() as c:
    c.exec_driver_sql("create table p(id int primary key)"); c.exec_driver_sql("create table h(id int, p int references p(id) on delete set null)")
    print("sqlite PRAGMA",c.exec_driver_sql("pragma foreign_key_list(h)").fetchall(),"activas",c.exec_driver_sql("pragma foreign_keys").scalar())
