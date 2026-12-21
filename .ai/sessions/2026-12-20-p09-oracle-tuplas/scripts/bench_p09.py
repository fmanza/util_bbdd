"""B-3 (P-09): scripts/bench_bulk.py con la variante ``p09-oracle-tuples`` (en proceso: bench_bulk no lanza subprocesos).

La estrategia cuenta sus lotes y lo escribe en stderr al acabar, para probar que la variante la usó.
"""

import atexit
import sys
from pathlib import Path

sys.path.insert(0, "scripts")
sys.path.insert(0, str(Path(__file__).parent))
import bench_bulk  # noqa: E402

from p09_strategy import OracleTuplesInsertStrategy  # noqa: E402
from util_bbdd.bulk._execution.insert_strategies import InsertStrategyResolver  # noqa: E402

calls = [0]
_orig = OracleTuplesInsertStrategy._insert_rows


def _counted(self, **kw):
    calls[0] += 1
    return _orig(self, **kw)


OracleTuplesInsertStrategy._insert_rows = _counted
bench_bulk.VARIANTS["p09-oracle-tuples"] = bench_bulk.Variant(
    name="p09-oracle-tuples",
    description="Oracle: executemany del driver con tuplas posicionales y setinputsizes",
    finding="P-09",
    dialects=frozenset({"oracle"}),
    crud_kwargs=lambda: {"insert_resolver": InsertStrategyResolver(default_strategy=OracleTuplesInsertStrategy())},
)
atexit.register(lambda: print(f"[p09] lotes por la estrategia: {calls[0]}", file=sys.stderr))
sys.exit(bench_bulk.main(sys.argv[1:]))
