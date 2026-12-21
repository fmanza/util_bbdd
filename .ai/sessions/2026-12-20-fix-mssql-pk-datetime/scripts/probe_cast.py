"""Solución candidata: CAST(? AS DATETIME) con el valor tal cual o en ms, y OPENJSON en ms + CAST, con los tres drivers. Lee UTIL_BBDD_TEST_MSSQL_URL; PYTHONPATH=src."""
import datetime, os, json
from sqlalchemy import create_engine, text, bindparam, cast, Table, Column, MetaData, Integer, update, delete
from sqlalchemy.dialects.mssql import DATETIME
from sqlalchemy.engine import make_url
u = make_url(os.environ["UTIL_BBDD_TEST_MSSQL_URL"])
B = datetime.datetime(2026, 1, 2, 3, 4, 5)
vals = [B.replace(second=i, microsecond=m) for i, m in enumerate((0, 990000, 997000, 998999, 123456, 999999))]
ms = lambda v: v.replace(microsecond=v.microsecond // 1000 * 1000)
urls = {"pymssql": u.set(drivername="mssql+pymssql", query={}),
        "pyodbc": u.set(drivername="mssql+pyodbc", query={"driver": "ODBC Driver 18 for SQL Server", "TrustServerCertificate": "yes"}),
        "mssql_python": u.set(drivername="mssql+mssqlpython", query={"TrustServerCertificate": "yes"})}
t = Table("zz_p04_cast", MetaData(), Column("at", DATETIME, primary_key=True), Column("v", Integer))
def reset(c):
    c.exec_driver_sql("IF OBJECT_ID('zz_p04_cast') IS NOT NULL DROP TABLE zz_p04_cast")
    c.exec_driver_sql("CREATE TABLE zz_p04_cast (at DATETIME PRIMARY KEY, v INT)")
    c.execute(text("INSERT INTO zz_p04_cast SELECT CAST(a AS DATETIME), 0 FROM OPENJSON(:j) WITH (a DATETIME2(7) '$')"), {"j": json.dumps([ms(v).isoformat(timespec="milliseconds") for v in vals])})
for drv, url in urls.items():
    eng = create_engine(url); out = {}
    for name, conv in (("tal cual", lambda v: v), ("ms", ms)):
        with eng.begin() as c:
            reset(c)
            r = c.execute(update(t).where(t.c.at == cast(bindparam("p"), DATETIME)).values(v=1), [{"p": conv(v)} for v in vals])
            n_upd = c.execute(text("SELECT SUM(v) FROM zz_p04_cast")).scalar()
            c.execute(delete(t).where(t.c.at == cast(bindparam("p"), DATETIME)), [{"p": conv(v)} for v in vals])
            left = c.execute(text("SELECT COUNT(*) FROM zz_p04_cast")).scalar()
        out[name] = f"UPDATE {n_upd}/6, quedan {left}/6"
    with eng.begin() as c:
        reset(c)
        j = json.dumps([ms(v).isoformat(timespec="milliseconds") for v in vals])
        c.execute(text("UPDATE x SET v = 1 FROM zz_p04_cast AS x JOIN OPENJSON(:j) WITH (at DATETIME2(7) '$') AS s ON x.at = CAST(s.at AS DATETIME)"), {"j": j})
        n_upd = c.execute(text("SELECT SUM(v) FROM zz_p04_cast")).scalar()
        c.execute(text("DELETE FROM zz_p04_cast WHERE at IN (SELECT CAST([value] AS DATETIME) FROM OPENJSON(:j))"), {"j": j})
        left = c.execute(text("SELECT COUNT(*) FROM zz_p04_cast")).scalar()
        out["openjson"] = f"UPDATE {n_upd}/6, quedan {left}/6"
        c.exec_driver_sql("DROP TABLE zz_p04_cast")
    print(f"{drv:13}", out)
    eng.dispose()
