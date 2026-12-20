"""RCA ORA-24816 con oracledb directo (sin SQLAlchemy): qué ligado de CLOB/NCLOB > 4000 admite Oracle 11 en thick."""

import os

import oracledb

if os.environ.get("THICK") == "1":
    oracledb.init_oracle_client(lib_dir=os.environ["ORACLE_CLIENT_LIB"])
from sqlalchemy.engine import make_url  # noqa: E402

u = make_url(os.environ["UTIL_BBDD_TEST_ORACLE_URL"])
conn = oracledb.connect(user=u.username, password=u.password, dsn=f"{u.host}:{u.port}/{u.query['service_name']}")
cur = conn.cursor()
big, nbig = "x" * 5000, "ñ€" * 3000
SQL = "INSERT INTO zz_o11_raw (id, txt, nc, nv) VALUES (:id, :txt, :nc, :nv)"


def reset():
    cur.execute("BEGIN EXECUTE IMMEDIATE 'DROP TABLE zz_o11_raw PURGE'; EXCEPTION WHEN OTHERS THEN NULL; END;")
    cur.execute("CREATE TABLE zz_o11_raw (id NUMBER(10) PRIMARY KEY, txt CLOB, nc NCLOB, nv NVARCHAR2(40))")


cases = {
    "sin setinputsizes": {},
    "NVARCHAR (como SQLAlchemy)": {"txt": oracledb.DB_TYPE_NVARCHAR, "nc": oracledb.DB_TYPE_NVARCHAR, "nv": oracledb.DB_TYPE_NVARCHAR},
    "CLOB/NCLOB": {"txt": oracledb.DB_TYPE_CLOB, "nc": oracledb.DB_TYPE_NCLOB},
    "CLOB/NCLOB + nv NVARCHAR": {"txt": oracledb.DB_TYPE_CLOB, "nc": oracledb.DB_TYPE_NCLOB, "nv": oracledb.DB_TYPE_NVARCHAR},
    "LONG (DB_TYPE_LONG)": {"txt": oracledb.DB_TYPE_LONG, "nc": oracledb.DB_TYPE_LONG_NVARCHAR},
}
for label, sizes in cases.items():
    reset()
    res = []
    for many, rows in (("many", [{"id": 1, "txt": big, "nc": nbig, "nv": "ñ"}, {"id": 2, "txt": "a", "nc": "b", "nv": "c"}]),
                       ("one", [{"id": 3, "txt": big, "nc": nbig, "nv": "ñ"}])):
        c2 = conn.cursor()
        try:
            if sizes:
                c2.setinputsizes(**sizes)
            if many == "many":
                c2.executemany(SQL, rows)
            else:
                c2.execute(SQL, rows[0])
            conn.commit()
            res.append(f"{many} ok")
        except Exception as e:
            conn.rollback()
            res.append(f"{many} {str(e).split(':')[0]}")
    cur.execute("SELECT id, LENGTH(txt), LENGTH(nc), nv FROM zz_o11_raw ORDER BY id")
    print(f"{label:28} {' | '.join(res)} | filas {cur.fetchall()}", flush=True)
cur.execute("DROP TABLE zz_o11_raw PURGE")
print("server", conn.version, "thick", not oracledb.is_thin_mode())
