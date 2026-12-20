"""RCA ORA-24816 (Oracle 11, thick): qué binds pueden ir detrás de un LOB y si el orden de las columnas lo evita."""

import os

import oracledb

if os.environ.get("THICK") == "1":
    oracledb.init_oracle_client(lib_dir=os.environ["ORACLE_CLIENT_LIB"])
from sqlalchemy.engine import make_url  # noqa: E402

u = make_url(os.environ["UTIL_BBDD_TEST_ORACLE_URL"])
conn = oracledb.connect(user=u.username, password=u.password, dsn=f"{u.host}:{u.port}/{u.query['service_name']}")
cur = conn.cursor()
big, nbig = "x" * 5000, "ñ€" * 3000
N, NV, CL, NCL, V = oracledb.DB_TYPE_NUMBER, oracledb.DB_TYPE_NVARCHAR, oracledb.DB_TYPE_CLOB, oracledb.DB_TYPE_NCLOB, oracledb.DB_TYPE_VARCHAR
cur.execute("BEGIN EXECUTE IMMEDIATE 'DROP TABLE zz_o11_ord PURGE'; EXCEPTION WHEN OTHERS THEN NULL; END;")
cur.execute("CREATE TABLE zz_o11_ord (id NUMBER(10) PRIMARY KEY, txt CLOB, nc NCLOB, nv NVARCHAR2(40), v VARCHAR2(40))")
row = {"id": 1, "txt": big, "nc": nbig, "nv": "ñ€", "v": "a"}
cases = [
    ("LOB detrás: (id, nv, v, txt, nc), todo NVARCHAR", "id, nv, v, txt, nc", {"txt": NV, "nc": NV, "nv": NV}),
    ("LOB detrás: (id, nv, v, txt, nc), LOB como LOB + nv NVARCHAR", "id, nv, v, txt, nc", {"txt": CL, "nc": NCL, "nv": NV}),
    ("LOB delante, nv con tamaño 40", "id, txt, nc, nv, v", {"txt": CL, "nc": NCL, "nv": 40}),
    ("LOB delante, solo LOB + int id", "id, txt, nc, nv, v", {"id": N, "txt": CL, "nc": NCL}),
    ("LOB delante, v VARCHAR por tipo", "id, txt, nc, v", {"txt": CL, "nc": NCL, "v": V}),
]
for label, cols, sizes in cases:
    cur.execute("DELETE FROM zz_o11_ord")
    names = [c.strip() for c in cols.split(",")]
    sql = f"INSERT INTO zz_o11_ord ({cols}) VALUES ({', '.join(':' + n for n in names)})"
    c2 = conn.cursor()
    try:
        c2.setinputsizes(**sizes)
        c2.executemany(sql, [{n: row[n] for n in names}, {n: (row[n] if n != "id" else 2) for n in names}])
        conn.commit()
        cur.execute("SELECT LENGTH(txt), LENGTH(nc), nv FROM zz_o11_ord WHERE id = 1")
        print(f"{label:62} ok {cur.fetchone()}", flush=True)
    except Exception as e:
        conn.rollback()
        print(f"{label:62} {str(e).split(':')[0]}", flush=True)
# UPDATE: SET de LOB y WHERE por PK
for label, sizes in [("UPDATE SET txt, nc (LOB) WHERE id", {"t": CL, "n": NCL}), ("UPDATE SET txt, nc (NVARCHAR) WHERE id", {"t": NV, "n": NV}),
                     ("UPDATE SET txt (LOB), nv (NVARCHAR) WHERE id", {"t": CL, "v2": NV})]:
    c2 = conn.cursor()
    try:
        c2.setinputsizes(**sizes)
        if "v2" in sizes:
            c2.executemany("UPDATE zz_o11_ord SET txt = :t, nv = :v2 WHERE id = :pk", [{"t": big + "y", "v2": "z", "pk": 1}])
        else:
            c2.executemany("UPDATE zz_o11_ord SET txt = :t, nc = :n WHERE id = :pk", [{"t": big + "y", "n": nbig, "pk": 1}])
        conn.commit(); print(f"{label:62} ok", flush=True)
    except Exception as e:
        conn.rollback(); print(f"{label:62} {str(e).split(':')[0]}", flush=True)
cur.execute("DROP TABLE zz_o11_ord PURGE")
