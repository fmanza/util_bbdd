"""B-4 (P-04): ¿funciona el dialecto mssql+mssqlpython de SQLAlchemy 2.1 con el SQL Server del banco?

URL desde UTIL_BBDD_TEST_MSSQL_URL (pymssql) cambiando solo el driver; no se imprime.
"""

import os
import sys

import mssql_python
import sqlalchemy as sa
from sqlalchemy.engine import make_url

base = make_url(os.environ["UTIL_BBDD_TEST_MSSQL_URL"])
url = base.set(drivername="mssql+mssqlpython", query={"TrustServerCertificate": "yes", **dict(base.query)})
engine = sa.create_engine(url)
print("mssql_python", mssql_python.__version__ if hasattr(mssql_python, "__version__") else "?")
with engine.connect() as c:
    print("servidor", c.exec_driver_sql("SELECT CAST(SERVERPROPERTY('ProductVersion') AS nvarchar(50))").scalar())
    print("dialecto", engine.dialect.name, engine.dialect.driver, "server_version_info", engine.dialect.server_version_info)
with engine.begin() as c:
    c.exec_driver_sql("IF OBJECT_ID('zz_p04_probe') IS NOT NULL DROP TABLE zz_p04_probe")
    c.exec_driver_sql("CREATE TABLE zz_p04_probe (id INT PRIMARY KEY, txt NVARCHAR(50), amount DECIMAL(12,2), at DATETIME2)")
t = sa.Table("zz_p04_probe", sa.MetaData(), autoload_with=engine)
import datetime, decimal
rows = [{"id": i, "txt": f"ñ{i}€", "amount": decimal.Decimal("1.25"), "at": datetime.datetime(2026, 1, 2, 3, 4, 5, 123456)} for i in range(1000)]
with engine.begin() as c:
    c.execute(sa.insert(t), rows)
try:
    with engine.begin() as c:
        c.execute(sa.insert(t), [{"id": 5000, "txt": "x", "amount": 1, "at": None}])
        raise RuntimeError("rollback")
except RuntimeError:
    pass
with engine.connect() as c:
    got = c.execute(sa.select(t).order_by(t.c.id)).fetchall()
print("filas", len(got), "primera", tuple(got[0]), "rollback ok", all(r.id != 5000 for r in got))
raw = engine.raw_connection()
cur = raw.cursor()
print("bulkcopy en el cursor:", hasattr(cur, "bulkcopy"), [m for m in dir(cur) if "bulk" in m.lower()])
cur.close(); raw.close()
with engine.begin() as c:
    c.exec_driver_sql("DROP TABLE zz_p04_probe")
sys.exit(0)
