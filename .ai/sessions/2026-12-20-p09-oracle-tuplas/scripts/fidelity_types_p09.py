"""B-3 (P-09): fidelidad con más tipos (tabla ancha) y con un CLOB (debe ir por la vía de hoy), contra Oracle real."""

import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pandas as pd
import sqlalchemy as sa
from sqlalchemy.dialects import oracle

sys.path.insert(0, "scripts")
sys.path.insert(0, str(Path(__file__).parent))
import bench_bulk as b  # noqa: E402

import p09_strategy as p  # noqa: E402
from util_bbdd import BulkCrud  # noqa: E402
from util_bbdd.bulk._execution.insert_strategies import InsertStrategyResolver  # noqa: E402
from util_bbdd.bulk.options import BatchOptions, ExecutionOptions  # noqa: E402

engine = sa.create_engine(b.resolve_engine_url("oracle"))
N = 3000
floats = [2.675, 0.1 + 0.2, 1.005, -0.125, 1e-7, 12345678.995]
df = pd.DataFrame(
    {
        "id": range(1, N + 1),
        "n102": [floats[i % len(floats)] if i % 9 else None for i in range(N)],
        "dec": [Decimal("123.456789") if i % 5 else None for i in range(N)],
        "flag": [bool(i % 2) if i % 7 else None for i in range(N)],
        "ch": [("ab" if i % 3 else None) for i in range(N)],
        "nv": [f"ñandú {i} €" if i % 4 else None for i in range(N)],
        "rw": [bytes([i % 256, 0, 255]) if i % 6 else None for i in range(N)],
        "dt": [date(2026, 1, 1 + i % 28) if i % 8 else None for i in range(N)],
        "ts": [datetime(2026, 1, 1, 12, 30, 15, 123456) if i % 10 else None for i in range(N)],
        "bd": [1.5 + i if i % 3 else None for i in range(N)],
    }
)
wide = (
    "CREATE TABLE zz_p09_wide (id NUMBER(10) PRIMARY KEY, n102 NUMBER(10,2), dec NUMBER(12,6), flag NUMBER(1), "
    "ch CHAR(3), nv NVARCHAR2(40), rw RAW(10), dt DATE, ts TIMESTAMP(6), bd BINARY_DOUBLE)"
)
clob = "CREATE TABLE zz_p09_clob (id NUMBER(10) PRIMARY KEY, txt CLOB, nv NVARCHAR2(40))"


def load(ddl, name, frame, resolver):
    with engine.begin() as c:
        c.exec_driver_sql(f"BEGIN EXECUTE IMMEDIATE 'DROP TABLE {name}'; EXCEPTION WHEN OTHERS THEN NULL; END;")
        c.exec_driver_sql(ddl)
    crud = BulkCrud(engine, batch=BatchOptions(chunk_size=1000), execution=ExecutionOptions(insert_resolver=resolver))
    crud.reflect_table(name)
    crud.bulk_insert_from_df(frame, name)
    with engine.connect() as c:
        rows = c.exec_driver_sql(f"SELECT * FROM {name} ORDER BY id").fetchall()
    with engine.begin() as c:
        c.exec_driver_sql(f"DROP TABLE {name}")
    return rows


def compare(label, ddl, name, frame):
    calls = [0]
    orig = p.OracleTuplesInsertStrategy._insert_rows

    def counted(self, **kw):
        calls[0] += 1
        return orig(self, **kw)

    p.OracleTuplesInsertStrategy._insert_rows = counted
    base = load(ddl, name, frame, None)
    tup = load(ddl, name, frame, InsertStrategyResolver(default_strategy=p.OracleTuplesInsertStrategy()))
    p.OracleTuplesInsertStrategy._insert_rows = orig
    same = len(base) == len(tup) == len(frame) and all(tuple(x) == tuple(y) for x, y in zip(base, tup))
    types = all(type(u) is type(v) for x, y in zip(base, tup) for u, v in zip(x, y))
    diff = next((i for i, (x, y) in enumerate(zip(base, tup)) if tuple(x) != tuple(y)), None)
    print(f"{label}: filas={len(base)}/{len(tup)} iguales={same} tipos={types} lotes_por_tuplas={calls[0]}")
    if diff is not None:
        print("  primera diferencia:", tuple(base[diff]), "|", tuple(tup[diff]))
    return same and types, calls[0]


ok1, c1 = compare("ancha", wide, "zz_p09_wide", df)
cdf = pd.DataFrame({"id": range(1, 501), "txt": ["x" * (5000 + i) for i in range(500)], "nv": ["é"] * 500})
ok2, c2 = compare("clob", clob, "zz_p09_clob", cdf)
print("vía de hoy con CLOB:", c2 == 0)
sys.exit(0 if ok1 and ok2 and c1 > 0 and c2 == 0 else 1)
