from common import *
from util_bbdd import SyncDatabaseManager
import util_bbdd.connection.mariadb.pool_connection_mariadb as P
wait(create_engine(URL.create("mysql+pymysql","root",PW,"127.0.0.1",53307,"d"))); wait(create_engine(URL.create("mariadb+pymysql","root",PW,"127.0.0.1",53306,"d"))); wait(create_engine(URL.create("postgresql+psycopg","postgres",PW,"127.0.0.1",55432,"postgres")))
C={"mysql":("root",53307,"d"),"mariadb":("root",53306,"d"),"postgresql":("postgres",55432,"postgres"),"sqlserver":("sa",51433,"master")}
def mk(db,pool,**k):
    u,p,d=C[db]; return SyncDatabaseManager(db_type=db,use_pool=pool,conn_params=dict(host="127.0.0.1",port=p,user=u,password=PW,database=d,**({"pool_size":1} if pool else {}),**k))
adm={"mysql":"mysql+pymysql","mariadb":"mariadb+pymysql","postgresql":"postgresql+psycopg","sqlserver":"mssql+pymssql"}
def persist(db,pool,**k):
    u,p,d=C[db]; e=create_engine(URL.create(adm[db],u,PW,"127.0.0.1",p,d))
    try: sql(e,"drop table wm")
    except Exception: pass
    sql(e,"create table wm(id int)")
    m=mk(db,pool,**k)
    try: m.execute_custom_many("insert into wm values(1)")
    except Exception as x: err=type(x).__name__
    else: err="sin error"
    m.close(); return err,"filas que persisten",q(e,"select count(*) from wm")[0][0]
for db in C:
    for pool in (True,False): t(f"escritura por el manager {db} pool={pool}",lambda:persist(db,pool))
t("mariadb pool autocommit=True",lambda:persist("mariadb",True,autocommit=True)); t("mysql pool autocommit=True",lambda:persist("mysql",True,autocommit=True))
# prototipo CON-6
def ac(m):
    r=[]
    for _ in range(3):
        c=m.get_connection(); before=c.autocommit; c.autocommit=False; cur=c.cursor(); cur.execute("select @@autocommit"); r.append(("driver cree",before,"servidor",cur.fetchone()[0])); cur.close(); m.release_connection(c)
    return r
m=mk("mariadb",True); t("CON-6 fijar por propiedad",lambda:ac(m))
def ac2(m):
    r=[]
    for _ in range(3):
        c=m.get_connection(); cur=c.cursor(); cur.execute("SET autocommit=0"); cur.execute("select @@autocommit"); s=cur.fetchone()[0]; cur.execute("insert into wm values(9)"); c.rollback(); cur.execute("select count(*) from wm where id=9"); r.append((s,"tras rollback",cur.fetchone()[0])); cur.close(); m.release_connection(c)
    return r
t("CON-6 fijar por SQL",lambda:ac2(m)); m.close()
