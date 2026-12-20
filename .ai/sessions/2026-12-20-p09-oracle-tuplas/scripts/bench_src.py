"""B-3 (P-09), P7: A/B con el código real de ``src/``: ``baseline`` (tuplas, por defecto) frente a ``oracle-sqlalchemy``
(``ExecutionOptions(insert_via_tuples_oracle=False)``, la vía anterior). En proceso: bench_bulk no lanza subprocesos.

Cuenta los envíos de ``OracleTuplesInsertStrategy`` y los escribe en stderr al acabar, para probar qué vía se midió.
"""

import atexit
import sys

sys.path.insert(0, "scripts")
import bench_bulk  # noqa: E402

from util_bbdd.bulk._execution.insert_strategies import OracleTuplesInsertStrategy  # noqa: E402

calls = [0]
_orig = OracleTuplesInsertStrategy._executemany


def _counted(*args):
    calls[0] += 1
    return _orig(*args)


OracleTuplesInsertStrategy._executemany = staticmethod(_counted)
bench_bulk.VARIANTS["oracle-sqlalchemy"] = bench_bulk.Variant(
    name="oracle-sqlalchemy",
    description="Oracle: executemany de SQLAlchemy (vía anterior a P-09)",
    finding="P-09",
    dialects=frozenset({"oracle"}),
    crud_kwargs=lambda: {"insert_via_tuples_oracle": False},
)
atexit.register(lambda: print(f"[p09] lotes por la estrategia: {calls[0]}", file=sys.stderr))
sys.exit(bench_bulk.main(sys.argv[1:]))
