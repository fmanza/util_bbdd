"""B-4: API de mssql-python que condiciona la integración (paramstyle, connect, timeouts, pooling, excepciones, DECIMAL(38))."""

import decimal
import inspect
import os

import mssql_python as m
from sqlalchemy.engine import make_url

print("paramstyle", m.paramstyle, "| version", getattr(m, "__version__", "?"))
print("connect", inspect.signature(m.connect))
print("pooling", inspect.signature(m.pooling) if hasattr(m, "pooling") else "sin pooling()")
u = make_url(os.environ["UTIL_BBDD_TEST_MSSQL_URL"])
cs = f"Server={u.host},{u.port};Database={u.database};UID={u.username};PWD={{{u.password}}};Encrypt=yes;TrustServerCertificate=yes"
conn = m.connect(cs)
print("Connection.timeout", hasattr(conn, "timeout"), getattr(conn, "timeout", None), "| autocommit", conn.autocommit)
cur = conn.cursor()
cur.execute("SELECT @@TRANCOUNT"); print("@@TRANCOUNT al conectar", cur.fetchone()[0])
cur.execute("CREATE TABLE #d (v DECIMAL(38,10))")
big = decimal.Decimal("1234567890123456789012345678.1234567891")
cur.execute("INSERT INTO #d VALUES (?)", (big,)); cur.execute("SELECT v FROM #d"); got = cur.fetchone()[0]
print("DECIMAL(38,10)", got == big, got)
try:
    cur.execute("SELECT * FROM zz_no_existe")
except Exception as e:
    print("excepción", type(e).__mro__[:3], "| args", [str(a)[:60] for a in e.args][:3])
    print("  atributos", {k: str(getattr(e, k))[:70] for k in ("driver_error", "ddbc_error", "sqlstate", "number") if hasattr(e, k)})
conn.rollback(); conn.close()
for extra in ("Driver={ODBC Driver 18 for SQL Server};", "MARS_Connection=yes;", "Connect Timeout=5;", "LoginTimeout=5;"):
    try:
        c = m.connect(extra + cs); c.close(); print("acepta", extra)
    except Exception as e:
        print("rechaza", extra, "→", str(e).splitlines()[0][:100])
try:
    c = m.connect(cs, timeout=3); print("connect(timeout=3) OK; conn.timeout =", getattr(c, "timeout", None)); c.close()
except Exception as e:
    print("connect(timeout=)", str(e)[:120])
