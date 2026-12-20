"""RCA ORA-24816: qué bind ligado por tipo puede ir detrás de un CLOB > 4000 (INSERT con el LOB delante)."""

import datetime
import os

import oracledb

if os.environ.get("THICK") == "1":
    oracledb.init_oracle_client(lib_dir=os.environ["ORACLE_CLIENT_LIB"])
from sqlalchemy.engine import make_url  # noqa: E402

u = make_url(os.environ["UTIL_BBDD_TEST_ORACLE_URL"])
conn = oracledb.connect(user=u.username, password=u.password, dsn=f"{u.host}:{u.port}/{u.query['service_name']}")
cur = conn.cursor()
cur.execute("BEGIN EXECUTE IMMEDIATE 'DROP TABLE zz_o11_typ PURGE'; EXCEPTION WHEN OTHERS THEN NULL; END;")
cur.execute("CREATE TABLE zz_o11_typ (txt CLOB, x_num NUMBER, x_date DATE, x_ts TIMESTAMP, x_char CHAR(3), x_nchar NCHAR(3), x_nv NVARCHAR2(10), x_v VARCHAR2(10))")
big = "x" * 5000
cases = {
    "x_num": (oracledb.DB_TYPE_NUMBER, 1), "x_num int": (int, 1),
    "x_date": (oracledb.DATETIME, datetime.datetime(2026, 1, 1)), "x_ts": (oracledb.TIMESTAMP, datetime.datetime(2026, 1, 1, 1, 1, 1, 5)),
    "x_char": (oracledb.FIXED_CHAR, "abc"), "x_nchar": (oracledb.FIXED_NCHAR, "abc"), "x_nv": (oracledb.DB_TYPE_NVARCHAR, "ñ"),
    "x_v": (oracledb.DB_TYPE_VARCHAR, "a"), "x_v sin tipo": (None, "a"),
}
res = []
for label, (dbtype, value) in cases.items():
    col = label.split()[0]
    c2 = conn.cursor()
    try:
        sizes = {"txt": oracledb.DB_TYPE_NVARCHAR}  # como SQLAlchemy con un CLOB
        if dbtype is not None:
            sizes[col] = dbtype
        c2.setinputsizes(**sizes)
        c2.executemany(f"INSERT INTO zz_o11_typ (txt, {col}) VALUES (:txt, :{col})", [{"txt": big, col: value}])
        conn.commit(); res.append(f"{label}=ok")
    except Exception as e:
        conn.rollback(); res.append(f"{label}={str(e).split(':')[0]}")
print(f"server={conn.version} thick={not oracledb.is_thin_mode()}:", " ".join(res))
cur.execute("DROP TABLE zz_o11_typ PURGE")
