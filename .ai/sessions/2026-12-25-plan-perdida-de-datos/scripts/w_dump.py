import sys
from common import *
from pathlib import Path
from sqlalchemy import event,inspect
d=Path(tempfile.mkdtemp(dir=".")); a=create_engine(f"sqlite:///{d/'a.db'}"); b=create_engine(f"sqlite:///{d/'b.db'}")
@event.listens_for(b,"connect")
def _(c,r): c.execute("PRAGMA foreign_keys=ON")
def pre():
    sql(a,"drop view if exists vw"); sql(b,"drop table if exists vw")
    for e in (a,b): sql(e,"drop table if exists T1","create table T1(id int primary key,n text)")
    sql(a,"insert into T1 values(1,'a')","create view vw as select id,n from T1"); sql(b,"insert into T1 values(5,'viejo')","create table vw(id int,n text)","insert into vw values(7,'viejo')")
pre(); t("tabla con otra caja ('t1')",lambda:dump(a,b,["t1"],truncate_target=True)); print("  destino",q(b,"select * from T1"))
pre(); t("vista como origen",lambda:dump(a,b,["vw"],truncate_target=True)); print("  destino",q(b,"select * from vw"))
print("has_table vista",inspect(a).has_table("vw"),"caja",inspect(a).has_table("t1"),"inexistente",inspect(a).has_table("zz"))
sql(b,"create table ch(id int primary key, p int references T1(id) on delete cascade)"); print("ondelete por Inspector",inspect(b).get_foreign_keys("ch")[0]["options"])
