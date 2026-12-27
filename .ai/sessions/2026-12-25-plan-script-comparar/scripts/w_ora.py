"""Oracle: CMP-01, CMP-04, CMP-05, CMP-06 y CMP-11. ``archivo`` y ``ventas`` son otros dos usuarios."""

from __future__ import annotations

import sys

from pathlib import Path

from sqlalchemy import create_engine, inspect

from common import A, B, case, open_bench, rt, show

b = open_bench("oracle")
X, Y = "zz_b4_archivo", "zz_b4_ventas"


def admin(sql: list[str]) -> None:
    with b.admin.connect() as conn:
        for s in sql:
            conn.exec_driver_sql(s)


def fks(bench: rt.Bench) -> object:
    return [(f["referred_schema"], f["referred_table"]) for f in inspect(bench.sides[B]).get_foreign_keys("p")]


try:
    b.reset()
    for u in (X, Y):
        admin([rt._drop("oracle", u), f'CREATE USER {u} IDENTIFIED BY "{b.url.password}" QUOTA UNLIMITED ON USERS',
               f"CREATE TABLE {u}.clientes (id NUMBER(10) PRIMARY KEY)",
               f"GRANT REFERENCES, SELECT ON {u}.clientes TO {A}", f"GRANT REFERENCES, SELECT ON {u}.clientes TO {B}"])
    # CMP-01, CMP-06, CMP-11
    t = "CREATE TABLE t (id NUMBER(10), h VARCHAR2(80) DEFAULT '{h}', o VARCHAR2(80) DEFAULT '{o}', CONSTRAINT ck CHECK (h <> '{c}'))"
    case(b, "CMP-01 y CMP-06 literales", [t.format(h=f"{A}.example.com", o="aviso on update A", c=f"{A}.a")],
         [t.format(h="example.com", o="aviso on update B", c="a")])
    case(b, "CMP-01 y CMP-06 tabla nueva", [t.format(h=f"{A}.example.com", o="x on update y", c=f"{A}.a")], [])
    ruta = "CREATE TABLE t (r VARCHAR2(80), h VARCHAR2(80), CONSTRAINT ck CHECK (r <> 'C:\\' AND h <> '{v}'))"
    case(b, "CMP-11 barra invertida y mayúsculas", [ruta.format(v="Activo")], [ruta.format(v="ACTIVO")])
    # CMP-04, mismo motor: se compara el tipo nativo
    case(b, "CMP-04 mismo motor", ["CREATE TABLE t (n NUMBER(10,2))"], ["CREATE TABLE t (n NUMBER(10))"])
    # CMP-05
    base = ["CREATE TABLE clientes (id NUMBER(10) PRIMARY KEY)"]
    fk = "CREATE TABLE p (id NUMBER(10) PRIMARY KEY, c NUMBER(10), CONSTRAINT fk_c FOREIGN KEY (c) REFERENCES {x} (id))"
    for s, d in ((f"{X}.clientes", "clientes"), (f"{X}.clientes", f"{Y}.clientes")):
        case(b, f"CMP-05 {s} frente a {d}", [*base, fk.format(x=s)], [*base, fk.format(x=d)], after=fks)
    case(b, "CMP-05 misma FK externa en los dos lados", [*base, fk.format(x=f"{X}.clientes")], [*base, fk.format(x=f"{X}.clientes")])
    case(b, "CMP-05 tabla nueva", [*base, fk.format(x=f"{X}.clientes")], base, after=fks)
    # CMP-04 entre motores: Oracle frente a SQLite; el script se guarda para probarlo en PostgreSQL
    lite = create_engine("sqlite://")
    cols = {"a": ("NUMBER(10,2)", "INTEGER"), "b": ("NUMBER(10,2)", "NUMERIC(10,2)"), "c": ("NUMBER(10,2)", "NUMERIC(10,3)"),
            "d": ("NUMBER(10)", "INTEGER"), "e": ("NUMBER(10)", "NUMERIC(10,0)"), "f": ("NUMBER(1)", "BOOLEAN"),
            "g": ("NUMBER(1)", "SMALLINT"), "h": ("NUMBER", "NUMERIC"), "i": ("NUMBER", "INTEGER"), "j": ("INTEGER", "INTEGER"),
            "k": ("NUMBER(5,-2)", "INTEGER"), "l": ("FLOAT", "FLOAT")}
    b.run(A, ["DROP TABLE p", "CREATE TABLE tipos (" + ", ".join(f"{c} {o}" for c, (o, _) in cols.items()) + ")"])
    with lite.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE tipos (" + ", ".join(f"{c} {s}" for c, (_, s) in cols.items()) + ")")
    print("\n######## CMP-04 Oracle frente a SQLite")
    diff = rt.SchemaComparator().compare(inspect(b.sides[A]), inspect(lite))
    found = {c.column_name: (c.source_value, c.target_value) for t_ in diff.table_diffs for c in t_.column_diffs}
    for c, pair in cols.items():
        print(f"   {pair[0]:14} {pair[1]:14} ->", "distinto " + str(found[c]) if c in found else "igual")
    if len(sys.argv) > 1:
        out = Path(sys.argv[1])
        rt.SqlDiffReporter("postgresql", inspect(b.sides[A])).render(diff, out)
        print("   script para PostgreSQL:", [x for x in out.read_text(encoding="utf-8").splitlines() if x and not x.startswith("--")])
finally:
    for u in (X, Y):
        admin([rt._drop("oracle", u)])
    b.drop()
