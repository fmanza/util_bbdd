"""RCA: UPDATE y DELETE de BulkCrud con PK DATETIME (.000/.990/.997/.998999/.123456) con pymssql, pyodbc y mssql_python. Lee UTIL_BBDD_TEST_MSSQL_URL; PYTHONPATH=src."""
import datetime, os, pandas as pd
from sqlalchemy import create_engine, text, Table, Column, MetaData, Integer
from sqlalchemy.dialects.mssql import DATETIME
from sqlalchemy.engine import make_url
from util_bbdd.bulk import BulkCrud
u = make_url(os.environ["UTIL_BBDD_TEST_MSSQL_URL"])
B = datetime.datetime(2026, 1, 2, 3, 4, 5)
vals = [B.replace(second=i, microsecond=m) for i, m in enumerate((0, 990000, 997000, 998999, 123456))]
urls = {"pymssql": u.set(drivername="mssql+pymssql", query={}),
        "pyodbc": u.set(drivername="mssql+pyodbc", query={"driver": "ODBC Driver 18 for SQL Server", "TrustServerCertificate": "yes"}),
        "mssql_python": u.set(drivername="mssql+mssqlpython", query={"TrustServerCertificate": "yes"})}
for drv, url in urls.items():
    eng = create_engine(url)
    t = Table("zz_p04_deldt", MetaData(), Column("at", DATETIME, primary_key=True), Column("v", Integer))
    t.drop(eng, checkfirst=True); t.create(eng)
    BulkCrud(eng).bulk_insert_from_df(pd.DataFrame({"at": vals, "v": [0]*len(vals)}), t.name, generar_sql=False)
    BulkCrud(eng).bulk_update_from_df(pd.DataFrame({"at": vals, "v": [1]*len(vals)}), t.name, generar_sql=False)
    with eng.connect() as c: upd = [r[0] for r in c.execute(text("SELECT v FROM zz_p04_deldt ORDER BY at"))]
    BulkCrud(eng).bulk_delete_from_df(pd.DataFrame({"at": vals}), t.name, generar_sql=False)
    with eng.connect() as c: left = c.execute(text("SELECT COUNT(*) FROM zz_p04_deldt")).scalar()
    print(f"{drv:13} actualizadas {upd} | quedan tras DELETE {left}/5")
    t.drop(eng); eng.dispose()
