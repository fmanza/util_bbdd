"""Prototipo del arreglo de ORA-24816: INSERT compilado con los LOB al final (copia de la tabla) y UPDATE con
``ordered_values`` (LOB al final del SET), con SQLAlchemy tal cual. CLOB, NCLOB y BLOB > 4000; PK NUMBER y NVARCHAR2."""

import datetime
import os

import oracledb

if os.environ.get("THICK") == "1":
    oracledb.init_oracle_client(lib_dir=os.environ["ORACLE_CLIENT_LIB"])
from sqlalchemy import BLOB, CLOB, DATE, Column, Integer, MetaData, NVARCHAR, Table, bindparam, create_engine, insert, select, update  # noqa: E402
from sqlalchemy.dialects.oracle import NCLOB  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

eng = create_engine(make_url(os.environ["UTIL_BBDD_TEST_ORACLE_URL"]).set(drivername="oracle+oracledb"))
LOB = (CLOB, NCLOB, BLOB)


def lobs_last(table: Table) -> Table:
    cols = sorted(table.c, key=lambda c: isinstance(c.type, LOB))
    return Table(table.name, MetaData(), *(c._copy() for c in cols), schema=table.schema)


big, nbig, bbig = "x" * 5000, "ñ€" * 3000, b"\x01" * 5000
for pk_type in (Integer, NVARCHAR(10)):
    name = "zz_o11_fix_n" if pk_type is Integer else "zz_o11_fix_s"
    t = Table(name, MetaData(), Column("id", pk_type, primary_key=True), Column("txt", CLOB), Column("nc", NCLOB),
              Column("b", BLOB), Column("nv", NVARCHAR(40)), Column("d", DATE))
    with eng.begin() as c:
        c.exec_driver_sql(f"BEGIN EXECUTE IMMEDIATE 'DROP TABLE {name} PURGE'; EXCEPTION WHEN OTHERS THEN NULL; END;")
    t.create(eng)
    pk = (lambda i: i) if pk_type is Integer else (lambda i: f"k{i}")
    def make(ids):
        return [{"id": pk(i), "txt": big, "nc": nbig, "b": bbig, "nv": "ñ€", "d": datetime.datetime(2026, 1, i)} for i in ids]
    rows = make((3, 4))
    out = []
    for label, fn in [
        ("insert tal cual", lambda c: c.execute(insert(t), make((1, 2)))),
        ("insert LOB al final", lambda c: c.execute(insert(lobs_last(t)), rows)),
        ("update LOB al final", lambda c: c.execute(
            update(t).where(t.c.id == bindparam("pk")).ordered_values(("nv", bindparam("v_nv")), ("d", bindparam("v_d")), ("txt", bindparam("v_txt")), ("b", bindparam("v_b"))),
            [{"pk": r["id"], "v_nv": "z", "v_d": r["d"], "v_txt": big + "y", "v_b": bbig + b"\x02"} for r in rows])),
    ]:
        try:
            with eng.begin() as c:
                fn(c)
            out.append(f"{label}: ok")
        except Exception as e:
            out.append(f"{label}: {str(getattr(e, 'orig', e)).split(':')[0]}")
    try:
        with eng.connect() as c:
            got = c.execute(select(t.c.id, t.c.txt, t.c.nc, t.c.b, t.c.nv).order_by(t.c.id)).fetchall()
        out.append("filas " + str([(r[0], len(r[1]), len(r[2]), len(r[3]), r[4]) for r in got]))
    except Exception as e:
        out.append(f"select: {str(getattr(e, 'orig', e)).splitlines()[0]} SQL={str(select(t).compile(eng))[:80]}")
    t.drop(eng)
    print(f"server={eng.dialect.server_version_info} thick={not oracledb.is_thin_mode()} pk={pk_type.__name__ if isinstance(pk_type, type) else 'NVARCHAR'}: " + " | ".join(out), flush=True)
