"""B-3 (P-09): la tabla queda igual con la estrategia por defecto y con la de tuplas (filas leídas y comparadas)."""

import sys
from pathlib import Path

import sqlalchemy as sa

sys.path.insert(0, "scripts")
sys.path.insert(0, str(Path(__file__).parent))
import bench_bulk as b  # noqa: E402

from p09_strategy import OracleTuplesInsertStrategy  # noqa: E402
from util_bbdd import BulkCrud  # noqa: E402
from util_bbdd.bulk.options import BatchOptions, ExecutionOptions  # noqa: E402
from util_bbdd.bulk._execution.insert_strategies import InsertStrategyResolver  # noqa: E402

ROWS = int(sys.argv[1]) if len(sys.argv) > 1 else 20_000
engine = sa.create_engine(b.resolve_engine_url("oracle"))
table = b.build_table("oracle", b.TableShape())
df = b.make_dataframe(ROWS, "oracle")


def load(resolver):
    b.reset_table(engine, table)
    crud = BulkCrud(engine, batch=BatchOptions(chunk_size=5000), execution=ExecutionOptions(insert_resolver=resolver))
    crud.reflect_table(table.name)
    crud.bulk_insert_from_df(df, table.name)
    with engine.connect() as conn:
        return conn.execute(sa.select(table).order_by(table.c[b.physical_column("id", "oracle")])).fetchall()


base = load(None)
tup = load(InsertStrategyResolver(default_strategy=OracleTuplesInsertStrategy()))
b.drop_table(engine, table)
same = len(base) == len(tup) == ROWS and all(tuple(x) == tuple(y) for x, y in zip(base, tup))
types = all(type(u) is type(v) for x, y in zip(base, tup) for u, v in zip(x, y))
print(f"filas={len(base)}/{len(tup)} iguales={same} tipos_iguales={types}")
diff = next((i for i, (x, y) in enumerate(zip(base, tup)) if tuple(x) != tuple(y)), None)
if diff is not None:
    print("primera diferencia:", diff, tuple(base[diff]), tuple(tup[diff]))
sys.exit(0 if same and types else 1)
