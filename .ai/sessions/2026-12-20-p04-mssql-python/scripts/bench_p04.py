"""B-4 (P-04): INSERT de N filas en SQL Server con BulkCrud por cuatro vías (un proceso por medición).

- ``pymssql-openjson``: lo de hoy (pymssql + MSSQLOpenJsonInsertStrategy, por defecto).
- ``mssqlpython-default``: mssql-python + DefaultInsertStrategy (``executemany`` de SQLAlchemy).
- ``mssqlpython-openjson``: mssql-python + MSSQLOpenJsonInsertStrategy (resolver propio).
- ``mssqlpython-bulkcopy``: prototipo con ``cursor.bulkcopy`` (OJO: otra conexión, fuera de la transacción).

Tabla y datos de ``scripts/bench_bulk.py``. Imprime una línea JSON con segundos, COUNT y SUM(id).
"""

import json
import sys
import time

from typing import Any, ClassVar

sys.path.insert(0, "scripts")
import bench_bulk as b  # noqa: E402

from sqlalchemy import create_engine, func, select  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

from util_bbdd.bulk import BulkCrud  # noqa: E402
from util_bbdd.bulk._execution.insert_strategies import InsertStrategyResolver, _RawInsertStrategy  # noqa: E402
from util_bbdd.bulk._execution.mssql_insert import MSSQLOpenJsonInsertStrategy  # noqa: E402
from util_bbdd.bulk.options import BatchOptions, ExecutionOptions  # noqa: E402


class BulkCopyInsertStrategy(_RawInsertStrategy):
    supports_columns: ClassVar[bool] = True
    calls: ClassVar[int] = 0

    def _insert_rows(self, *, connection: Any, rows: list[tuple[Any, ...]], quoted_table: str, quoted_cols: str) -> None:
        BulkCopyInsertStrategy.calls += 1
        cols = [c.strip().strip("[]") for c in quoted_cols.split(",")]
        cursor = connection.connection.cursor()
        try:
            cursor.bulkcopy(quoted_table, rows, column_mappings=cols, keep_nulls=True, timeout=0)
        finally:
            cursor.close()


def main(variant: str, rows: int) -> None:
    base = make_url(b.resolve_engine_url("mssql"))
    if variant.startswith("mssqlpython"):
        url = base.set(drivername="mssql+mssqlpython", query={"TrustServerCertificate": "yes"})
    else:
        url = base
    engine = create_engine(url)
    resolver = {
        "pymssql-openjson": None,
        "mssqlpython-default": None,
        "mssqlpython-openjson": InsertStrategyResolver(default_strategy=MSSQLOpenJsonInsertStrategy()),
        "mssqlpython-bulkcopy": InsertStrategyResolver(default_strategy=BulkCopyInsertStrategy()),
    }[variant]
    table = b.build_table("mssql")
    b.reset_table(engine, table)
    crud = BulkCrud(engine, batch=BatchOptions(), execution=ExecutionOptions(insert_resolver=resolver))
    crud.reflect_table(table.name)
    strategy = type(crud._batch_statement_executor.insert_strategy).__name__
    df = b.make_dataframe(rows, "mssql")
    start = time.perf_counter()
    crud.bulk_insert_from_df(df, table.name, generar_sql=False)
    seconds = time.perf_counter() - start
    with engine.connect() as c:
        count = c.execute(select(func.count()).select_from(table)).scalar()
        total = c.execute(select(func.sum(table.c.id.cast(__import__("sqlalchemy").BigInteger)))).scalar()
    print(json.dumps({"variant": variant, "rows": rows, "seconds": round(seconds, 3), "count": count,
                      "sum_ok": int(total or 0) == rows * (rows + 1) // 2, "strategy": strategy,
                      "bulkcopy_calls": BulkCopyInsertStrategy.calls}))
    b.drop_table(engine, table)
    engine.dispose()


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]))
