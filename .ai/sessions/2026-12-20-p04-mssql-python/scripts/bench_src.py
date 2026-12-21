"""B-4 (P-04), P8: INSERT de N filas en SQL Server con el código real, ``BulkCrud`` sin opciones (un proceso por medición).

Variantes: ``pymssql`` y ``mssql_python`` (las dos por ``MSSQLOpenJsonInsertStrategy``, que elige el resolver por
defecto). Tabla y datos de ``scripts/bench_bulk.py``. Imprime una línea JSON con segundos, COUNT, SUM(id) y estrategia.
"""

import json
import sys
import time

sys.path.insert(0, "scripts")
import bench_bulk as b  # noqa: E402

from sqlalchemy import BigInteger, create_engine, func, select  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

from util_bbdd.bulk import BulkCrud  # noqa: E402


def main(variant: str, rows: int) -> None:
    base = make_url(b.resolve_engine_url("mssql"))
    if variant == "mssql_python":
        base = base.set(drivername="mssql+mssqlpython", query={"TrustServerCertificate": "yes"})
    engine = create_engine(base)
    table = b.build_table("mssql")
    b.reset_table(engine, table)
    crud = BulkCrud(engine)
    crud.reflect_table(table.name)
    strategy = type(crud._batch_statement_executor.insert_strategy).__name__
    df = b.make_dataframe(rows, "mssql")
    start = time.perf_counter()
    crud.bulk_insert_from_df(df, table.name, generar_sql=False)
    seconds = time.perf_counter() - start
    with engine.connect() as c:
        count = c.execute(select(func.count()).select_from(table)).scalar()
        total = c.execute(select(func.sum(table.c.id.cast(BigInteger)))).scalar()
    print(json.dumps({"variant": variant, "rows": rows, "seconds": round(seconds, 3), "count": count,
                      "sum_ok": int(total or 0) == rows * (rows + 1) // 2, "strategy": strategy,
                      "db_info": crud.db_info}))
    b.drop_table(engine, table)
    engine.dispose()


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]))
