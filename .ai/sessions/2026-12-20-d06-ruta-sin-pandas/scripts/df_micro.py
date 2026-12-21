"""B-2: coste de construir el DataFrame de un lote de 5000 filas (order_items) con pandas 3.x, varias formas."""
from decimal import Decimal
from time import perf_counter
import numpy as np, pandas as pd
from util_bbdd.bulk.normalize import dataframe_to_sql_records
keys = ["item_id", "order_id", "product_name", "quantity", "unit_price"]
rows = [(i, i // 2, f"product {i % 977}", i % 10, Decimal("12.34")) for i in range(5000)]
N = 400  # 400 lotes = 2M filas
def t(fn):
    s = perf_counter()
    for _ in range(N): fn()
    return perf_counter() - s
def cols_obj():
    return pd.DataFrame({k: np.array(c, dtype=object) for k, c in zip(keys, zip(*rows))}, dtype=object, copy=False)
def cols_list():
    return pd.DataFrame(dict(zip(keys, map(list, zip(*rows)))), dtype=object)
res = {
 "DataFrame(rows, dtype=object)  [hoy]": t(lambda: pd.DataFrame(rows, columns=keys, dtype=object)),
 "DataFrame(rows) sin dtype": t(lambda: pd.DataFrame(rows, columns=keys)),
 "from_records(rows) + astype(object)": t(lambda: pd.DataFrame.from_records(rows, columns=keys).astype(object)),
 "dict de listas, dtype=object": t(cols_list),
 "dict de np.array(object), dtype=object, copy=False": t(cols_obj),
 "tuplas → dict(zip) (sin pandas)": t(lambda: [dict(zip(keys, r)) for r in rows]),
}
df_today = pd.DataFrame(rows, columns=keys, dtype=object); df_cols = cols_obj()
assert df_today.equals(df_cols) and list(df_today.dtypes) == list(df_cols.dtypes)
assert dataframe_to_sql_records(df_today, strip_strings=False) == dataframe_to_sql_records(df_cols, strip_strings=False)
res["records sobre DataFrame de hoy"] = t(lambda: dataframe_to_sql_records(df_today, strip_strings=False))
res["records sobre DataFrame por columnas"] = t(lambda: dataframe_to_sql_records(df_cols, strip_strings=False))
print(f"pandas {pd.__version__}, numpy {np.__version__}; 2M filas (400 lotes de 5000), segundos:")
for k, v in res.items(): print(f"  {k:42} {v:6.2f}")
