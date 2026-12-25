import os,sys
from sqlalchemy import create_engine, inspect, URL
from util_bbdd.metadata.visibility import schema_visibility
for u in ("root","u_sel","u_selg","u_exec","u_exec1","u_trg","u_altr","u_crer","u_show","u_all","u_tab","u_rol"):
    e=create_engine(URL.create(sys.argv[1]+"+pymysql",u,os.environ["RV_PWD" if u=="root" else "RV_RO"],"127.0.0.1",int(sys.argv[2]),"app")); v=schema_visibility(inspect(e),"app"); print(sys.argv[1],f"{u:8} tablas={v.tables} rutinas={v.routines}")
