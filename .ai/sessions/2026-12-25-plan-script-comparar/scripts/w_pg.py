"""PostgreSQL: CMP-01, CMP-05, CMP-06, CMP-11, search_path, secuencias y vista sobre una tabla llamada como el schema."""

from __future__ import annotations

from common import A, B, case, open_bench, rt, show

b = open_bench("postgresql")
X, Y = "zz_b4_archivo", "zz_b4_ventas"


def fks(bench: rt.Bench) -> object:
    sql = f"SELECT confrelid::regclass::text FROM pg_constraint WHERE contype = 'f' AND connamespace = '{B}'::regnamespace"
    with bench.sides[B].connect() as conn:
        return [r[0] for r in conn.exec_driver_sql(sql)]


def admin(sql: list[str]) -> None:
    with b.admin.connect() as conn:
        for s in sql:
            conn.exec_driver_sql(s)


try:
    for u in (X, Y):
        admin([f"DROP SCHEMA IF EXISTS {u} CASCADE", f"CREATE SCHEMA {u}", f"CREATE TABLE {u}.clientes (id INT PRIMARY KEY)"])
    admin(["DROP TABLE IF EXISTS public.clientes", "CREATE TABLE public.clientes (id INT PRIMARY KEY)"])
    t = "CREATE TABLE t (id INT, h VARCHAR(80) DEFAULT '{h}', o VARCHAR(80) DEFAULT '{o}', CONSTRAINT ck CHECK (h <> '{c}'))"
    ix = "CREATE INDEX ix ON t (id) WHERE h <> '{c}'"
    s = dict(h=f"{A}.example.com", o="aviso on update A", c=f"{A}.a")
    d = dict(h="example.com", o="aviso on update B", c="a")
    case(b, "CMP-01 y CMP-06 literales", [t.format(**s), ix.format(**s)], [t.format(**d), ix.format(**d)])
    case(b, "CMP-01 y CMP-06 tabla nueva", [t.format(**s), ix.format(**s)], [])
    ruta = "CREATE TABLE t (r VARCHAR(80), h VARCHAR(80), CONSTRAINT ck CHECK (r <> 'C:\\' AND h <> '{v}'))"
    case(b, "CMP-11 barra invertida y mayúsculas", [ruta.format(v="Activo")], [ruta.format(v="ACTIVO")])
    seq = ["CREATE SEQUENCE sq", "CREATE TABLE t (id INT DEFAULT nextval('sq'))"]
    case(b, "CMP-01 secuencia (no debe cambiar)", seq, seq)
    v = [f"CREATE TABLE {A} (id INT, c INT)", "CREATE TABLE c (id INT)"]
    case(b, "NUEVO tabla llamada como el schema", [*v, f"CREATE VIEW v AS SELECT {A}.id, c.id AS c2 FROM {A} JOIN c ON c.id = {A}.c"],
         [*v, f"CREATE VIEW v AS SELECT {A}.id, c.id AS c2 FROM {A} JOIN c ON c.id = {A}.id"])
    base = ["CREATE TABLE clientes (id INT PRIMARY KEY)"]
    fk = "CREATE TABLE p (id INT PRIMARY KEY, c INT, CONSTRAINT fk_c FOREIGN KEY (c) REFERENCES {x} (id))"
    for a, c in ((f"{X}.clientes", "clientes"), (f"{X}.clientes", f"{Y}.clientes"), ("public.clientes", "clientes")):
        case(b, f"CMP-05 {a} frente a {c}", [*base, fk.format(x=a)], [*base, fk.format(x=c)], after=fks)
    case(b, "CMP-05 misma FK externa en los dos lados", [*base, fk.format(x="public.clientes")], [*base, fk.format(x="public.clientes")])
    case(b, "CMP-05 tabla nueva", [*base, fk.format(x=f"{X}.clientes")], base, after=fks)
    print("\n######## CMP-05 public en el search_path, leyendo ese schema")
    b.reset()
    url = b.url
    engines = {k: rt.create_engine(url, poolclass=rt.NullPool, connect_args={"options": f"-csearch_path={k},public"}) for k in (A, B)}
    for k, ref in ((A, "public.clientes"), (B, f"{B}.clientes")):
        with engines[k].connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            for q in (f"CREATE TABLE {k}.clientes (id INT PRIMARY KEY)", fk.format(x=ref)):
                conn.exec_driver_sql(q)
    ins = {k: rt.inspect(e) for k, e in engines.items()}
    print("Inspector:", {k: i.get_foreign_keys("p", schema=k)[0]["referred_schema"] for k, i in ins.items()},
          "| sin schema:", {k: i.get_foreign_keys("p")[0]["referred_schema"] for k, i in ins.items()})
    print("ANTES :", show(rt.SchemaComparator().compare(ins[A], ins[B], source_schema=A, target_schema=B)))
    for e in engines.values():
        e.dispose()
finally:
    admin([f"DROP SCHEMA IF EXISTS {u} CASCADE" for u in (X, Y, A, B)] + ["DROP TABLE IF EXISTS public.clientes"])
    b.drop()
