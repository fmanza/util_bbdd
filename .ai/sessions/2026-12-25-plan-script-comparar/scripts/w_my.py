"""MySQL y MariaDB: CMP-01, CMP-05, CMP-06 y vista sobre una tabla llamada como la base. Argumento: mysql o mariadb."""

from __future__ import annotations

import sys

from common import A, B, case, open_bench, rt

b = open_bench(sys.argv[1])
X, Y = "zz_b4_archivo", "zz_b4_ventas"


def fks(bench: rt.Bench) -> object:
    return [(f["referred_schema"], f["referred_table"]) for f in rt.inspect(bench.sides[B]).get_foreign_keys("p")]


def admin(sql: list[str]) -> None:
    with b.admin.connect() as conn:
        for s in sql:
            conn.exec_driver_sql(s)


try:
    for u in (X, Y):
        admin([f"DROP DATABASE IF EXISTS {u}", f"CREATE DATABASE {u}", f"CREATE TABLE {u}.clientes (id INT PRIMARY KEY)"])
    col = "CREATE TABLE t (id INT, h VARCHAR(80) DEFAULT '{h}' COMMENT '{m}')"
    case(b, "CMP-01 solo cambia el comentario", [col.format(h=f"{A}.example.com", m="nuevo")], [col.format(h=f"{A}.example.com", m="viejo")],
         after=lambda x: rt.inspect(x.sides[B]).get_columns("t")[1]["default"])
    t = ("CREATE TABLE t (id INT, h VARCHAR(80) DEFAULT '{h}', o VARCHAR(80) DEFAULT '{o}', "
         "g VARCHAR(99) GENERATED ALWAYS AS (concat(h, '{c}')) STORED, CONSTRAINT ck CHECK (h <> '{c}'))")
    s = dict(h=f"{A}.example.com", o="aviso on update A", c=f"{A}.a")
    d = dict(h="example.com", o="aviso on update B", c="a")
    case(b, "CMP-01 y CMP-06 literales", [t.format(**s)], [t.format(**d)])
    case(b, "CMP-01 y CMP-06 tabla nueva", [t.format(**s)], [])
    fn = "CREATE FUNCTION f() RETURNS VARCHAR(80) DETERMINISTIC RETURN \"{x}\""
    case(b, "CMP-01 literal con comillas dobles en una rutina", [fn.format(x=f"{A}.a")], [fn.format(x="a")], routines=True)
    ruta = "CREATE TABLE t (r VARCHAR(80), h VARCHAR(80), CONSTRAINT ck CHECK (r <> 'C:\\\\' AND h <> '{v}'))"
    case(b, "CMP-11 barra invertida y mayúsculas", [ruta.format(v="Activo")], [ruta.format(v="ACTIVO")])
    if sys.argv[1] == "mysql":
        ex = ("CREATE TABLE t (id INT, h VARCHAR(80), e VARCHAR(30) DEFAULT (concat('x','{v}''s')), "
              "g VARCHAR(99) GENERATED ALWAYS AS (concat(h, 'b\\\\{v}')) STORED, KEY ix ((concat(h, '{v}'))))")
        case(b, "META-6 MySQL: expresiones con literales", [ex.format(v="n")], [ex.format(v="m")])
    v = [f"CREATE TABLE {A} (id INT, c INT)", "CREATE TABLE c (id INT)"]
    case(b, "NUEVO tabla llamada como la base", [*v, f"CREATE VIEW v AS SELECT {A}.id, c.id AS c2 FROM {A} JOIN c ON c.id = {A}.c"],
         [*v, f"CREATE VIEW v AS SELECT {A}.id, c.id AS c2 FROM {A} JOIN c ON c.id = {A}.id"])
    base = ["CREATE TABLE clientes (id INT PRIMARY KEY)"]
    fk = "CREATE TABLE p (id INT PRIMARY KEY, c INT, CONSTRAINT fk_c FOREIGN KEY (c) REFERENCES {x} (id))"
    for a, c in ((f"{X}.clientes", "clientes"), (f"{X}.clientes", f"{Y}.clientes")):
        case(b, f"CMP-05 {a} frente a {c}", [*base, fk.format(x=a)], [*base, fk.format(x=c)], after=fks)
    case(b, "CMP-05 misma FK externa en los dos lados", [*base, fk.format(x=f"{X}.clientes")], [*base, fk.format(x=f"{X}.clientes")])
    case(b, "CMP-05 tabla nueva", [*base, fk.format(x=f"{X}.clientes")], base, after=fks)
finally:
    b.sides and b.close()
    admin([f"DROP DATABASE IF EXISTS {u}" for u in (A, B, X, Y)])
    b.admin.dispose()
