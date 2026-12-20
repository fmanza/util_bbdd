"""B-2: DataFrame desde filas Row de SQLAlchemy frente a tuplas (lote de 5000, 400 lotes = 2M filas)."""
from time import perf_counter
import pandas as pd, sqlalchemy as sa
from util_bbdd.bulk.normalize import dataframe_to_sql_records
eng = sa.create_engine("sqlite://")
with eng.begin() as c:
    c.exec_driver_sql("CREATE TABLE t (item_id INTEGER, order_id INTEGER, product_name TEXT, quantity INTEGER, unit_price NUMERIC(10,2))")
    c.exec_driver_sql("INSERT INTO t VALUES " + ",".join(f"({i},{i//2},'product {i%977}',{i%10},12.34)" for i in range(5000)))
with eng.connect() as c:
    res = c.execute(sa.text("SELECT * FROM t")); keys = list(res.keys()); rows = res.fetchall()
print(type(rows[0]).__mro__[:3], sa.__version__, pd.__version__)
N = 400
def t(fn):
    s = perf_counter()
    for _ in range(N): fn()
    return perf_counter() - s
a = pd.DataFrame(rows, columns=keys, dtype=object); b = pd.DataFrame([tuple(r) for r in rows], columns=keys, dtype=object)
assert a.equals(b) and dataframe_to_sql_records(a, strip_strings=False) == dataframe_to_sql_records(b, strip_strings=False)
for name, fn in {
    "DataFrame(rows Row, dtype=object)  [hoy]": lambda: pd.DataFrame(rows, columns=keys, dtype=object),
    "tuple(r) por fila + DataFrame(dtype=object)": lambda: pd.DataFrame([tuple(r) for r in rows], columns=keys, dtype=object),
    "list(map(tuple, rows)) + DataFrame": lambda: pd.DataFrame(list(map(tuple, rows)), columns=keys, dtype=object),
    "solo list(map(tuple, rows))": lambda: list(map(tuple, rows)),
}.items():
    print(f"  {name:46} {t(fn):6.2f}")
