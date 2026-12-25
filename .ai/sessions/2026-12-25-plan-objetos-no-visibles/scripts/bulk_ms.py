import os, logging, pymssql, pandas as pd
from sqlalchemy import create_engine, URL
from util_bbdd import BulkCrud
logging.disable(logging.CRITICAL)
P, R = os.environ["RV_PWD"], os.environ["RV_RO"]
c = pymssql.connect("127.0.0.1", "sa", P, "nv", port="58433", autocommit=True); k = c.cursor()
k.execute(f"IF SUSER_ID('rw') IS NULL CREATE LOGIN rw WITH PASSWORD='{R}', CHECK_POLICY=OFF ELSE ALTER LOGIN rw WITH PASSWORD='{R}'")
k.execute("IF USER_ID('rw') IS NULL CREATE USER rw FOR LOGIN rw; ALTER ROLE db_datareader ADD MEMBER rw; ALTER ROLE db_datawriter ADD MEMBER rw")
for drv in ("mssql+pymssql", "mssql+pyodbc"):
    for u, p in (("sa", P), ("rw", R)):
        q = {"driver": "ODBC Driver 18 for SQL Server", "TrustServerCertificate": "yes"} if "odbc" in drv else {}
        crud = BulkCrud(create_engine(URL.create(drv, u, p, "127.0.0.1", 58433, "nv", query=q)))
        t = crud.reflect_table("app.t")
        print("==", drv, u, {x.name: (bool(x.computed), str(x.server_default.arg) if x.server_default is not None and hasattr(x.server_default, "arg") else x.server_default is not None) for x in t.columns})
        for cols in (["id", "x"], ["id", "x", "d", "e"]):
            df = pd.DataFrame({c_: [100 + len(cols)] for c_ in cols}); k.execute("DELETE app.t")
            pv = crud.preview(df, "app.t", operation="insert")
            print("   ", cols, "ok" if pv.ok else [(i.code, i.params) for i in pv.issues], "envía", pv.sent_columns)
            try:
                crud.bulk_insert_from_df(df, "app.t"); k.execute("SELECT id,n,d,e,x FROM app.t"); print("      INSERT ok", k.fetchall())
            except Exception as e: print("      INSERT", type(e).__name__, str(e).replace("\n", " ")[:170])
