"""RCA ORA-24816 (Oracle 11, oracledb thick): INSERT/UPDATE con CLOB/NCLOB > 4000 seguido de otro bind.

Variantes: SQLAlchemy tal cual (CLOB ligado como DB_TYPE_NVARCHAR); con ``do_setinputsizes`` que liga los LOB como
DB_TYPE_CLOB/DB_TYPE_NCLOB. Con ``THICK=1`` activa el modo thick (Instant Client de ``ORACLE_CLIENT_LIB``). Lee
``UTIL_BBDD_TEST_ORACLE_URL``.
"""

import os
import sys

import oracledb

if os.environ.get("THICK") == "1":
    oracledb.init_oracle_client(lib_dir=os.environ["ORACLE_CLIENT_LIB"])

from sqlalchemy import CLOB, Column, Integer, MetaData, NVARCHAR, Table, create_engine, event, insert, select, update, bindparam  # noqa: E402
from sqlalchemy.dialects.oracle import NCLOB  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

LOBS = {oracledb.DB_TYPE_NVARCHAR}


def run(lob_bind: bool) -> str:
    eng = create_engine(make_url(os.environ["UTIL_BBDD_TEST_ORACLE_URL"]).set(drivername="oracle+oracledb"))
    if lob_bind:
        @event.listens_for(eng, "do_setinputsizes")
        def _lobs(inputsizes, cursor, statement, parameters, context):
            for bp, dbtype in list(inputsizes.items()):
                t = bp.type
                if isinstance(t, NCLOB):
                    inputsizes[bp] = oracledb.DB_TYPE_NCLOB
                elif isinstance(t, CLOB):
                    inputsizes[bp] = oracledb.DB_TYPE_CLOB
    t = Table("zz_o11_clob", MetaData(), Column("id", Integer, primary_key=True), Column("txt", CLOB), Column("nc", NCLOB), Column("nv", NVARCHAR(40)))
    out = []
    with eng.begin() as c:
        c.exec_driver_sql("BEGIN EXECUTE IMMEDIATE 'DROP TABLE zz_o11_clob PURGE'; EXCEPTION WHEN OTHERS THEN NULL; END;")
    t.create(eng)
    big, nbig = "x" * 5000, "ñ€" * 3000
    try:
        for label, fn in [
            ("insert many", lambda c: c.execute(insert(t), [{"id": i, "txt": big, "nc": nbig, "nv": "ñ"} for i in (1, 2)])),
            ("insert one", lambda c: c.execute(insert(t), {"id": 3, "txt": big, "nc": nbig, "nv": "ñ"})),
            ("insert small", lambda c: c.execute(insert(t), [{"id": 4, "txt": "a", "nc": "b", "nv": "c"}])),
            ("update many", lambda c: c.execute(update(t).where(t.c.id == bindparam("pk")).values(txt=bindparam("t2"), nv=bindparam("v2")), [{"pk": i, "t2": big + "y", "v2": "z"} for i in (1, 2)])),
        ]:
            try:
                with eng.begin() as c:
                    fn(c)
                out.append(f"{label}: ok")
            except Exception as e:
                out.append(f"{label}: {str(e.orig if hasattr(e, 'orig') else e).splitlines()[0][:60]}")
        with eng.connect() as c:
            rows = c.execute(select(t.c.id, t.c.txt, t.c.nc, t.c.nv).order_by(t.c.id)).fetchall()
            out.append("filas " + str([(r[0], len(r[1] or ""), len(r[2] or ""), r[3]) for r in rows]))
    finally:
        t.drop(eng)
        ver = eng.dialect.server_version_info
        eng.dispose()
    return f"server={ver} thick={not oracledb.is_thin_mode()} lob_bind={lob_bind}: " + " | ".join(out)


for lob in (False, True):
    print(run(lob), flush=True)
