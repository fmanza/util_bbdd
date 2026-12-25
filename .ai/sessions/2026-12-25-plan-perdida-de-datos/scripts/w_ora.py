from common import *
from sqlalchemy import inspect
e=create_engine(URL.create("oracle+oracledb","app",PW,"127.0.0.1",51521,query={"service_name":"FREEPDB1"}))
for _ in range(90):
    try:
        with e.connect(): break
    except Exception: time.sleep(1)
for x in ("ch","p","sp"):
    try: sql(e,f"drop table {x} cascade constraints purge")
    except Exception: pass
src=create_engine(f"sqlite:///{Path(tempfile.mkdtemp(dir='.'))/'s.db'}"); sql(src,"create table p(id int primary key,n text)","insert into p values(1,'a')")
sql(e,"create table p(id number(9) primary key,n varchar2(9))","create table ch(id number(9) primary key,p number(9) references p(id) on delete cascade)","insert into p values(1,'v')","insert into ch values(10,1)")
t("DP-1 oracle",lambda:dump(src,e,["p"],truncate_target=True)); print("  hija despues",q(e,"select count(*) from ch"),"regla",q(e,"select delete_rule,status from user_constraints where constraint_type='R'"))
