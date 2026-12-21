"""Spike B-5 (P-06): INSERT de N filas en MariaDB, un proceso por medición.

Variantes:
- ``connector``: vía actual, ``BulkCrud`` sin opciones con ``mariadb+mariadbconnector`` (``executemany`` del conector).
- ``load_local``: ``LOAD DATA LOCAL`` por lotes de 100 000 filas desde un búfer en memoria (``p06_loader``), una
  transacción; el tiempo incluye serializar el DataFrame.
- ``load_local_1lote``: igual, en un solo lote.
Tabla y datos de ``scripts/bench_bulk.py``. Imprime una línea JSON con segundos, COUNT y SUM(id).
"""

import json
import os
import sys
import time

sys.path.insert(0, "scripts")
sys.path.insert(0, os.path.dirname(__file__))
import bench_bulk as b  # noqa: E402

from sqlalchemy import BigInteger, create_engine, func, select  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

from util_bbdd.bulk import BulkCrud  # noqa: E402


def main(variant: str, rows: int) -> None:
    url = make_url(b.resolve_engine_url("mariadb_connector"))
    engine = create_engine(url)
    table = b.build_table("mariadb")
    b.reset_table(engine, table)
    df = b.make_dataframe(rows, "mariadb")
    strategy = "LOAD DATA LOCAL (búfer)"
    if variant == "connector":
        crud = BulkCrud(engine)
        crud.reflect_table(table.name)
        strategy = type(crud._batch_statement_executor.insert_strategy).__name__
        start = time.perf_counter()
        crud.bulk_insert_from_df(df, table.name, generar_sql=False)
        seconds = time.perf_counter() - start
    else:
        from p06_loader import BufferLoadConnection, load_sql, serialize

        quote = engine.dialect.identifier_preparer.quote
        batch = rows if variant == "load_local_1lote" else 100_000
        start = time.perf_counter()
        conn = BufferLoadConnection(host=url.host, port=url.port, user=url.username, password=url.password,
                                    database=url.database, charset="utf8mb4")
        sql = load_sql(table.name, list(df.columns), quote)
        for lo in range(0, rows, batch):
            conn.load(sql, serialize(df.iloc[lo : lo + batch]))
        with conn.cursor() as cur:
            cur.execute("SHOW WARNINGS")
            warnings = len(cur.fetchall())
        conn.commit()
        conn.close()
        seconds = time.perf_counter() - start
        strategy += f", avisos={warnings}"
    with engine.connect() as c:
        count = c.execute(select(func.count()).select_from(table)).scalar()
        total = c.execute(select(func.sum(table.c.id.cast(BigInteger)))).scalar()
    print(json.dumps({"variant": variant, "rows": rows, "seconds": round(seconds, 3), "count": count,
                      "sum_ok": int(total or 0) == rows * (rows + 1) // 2, "strategy": strategy}))
    b.drop_table(engine, table)
    engine.dispose()


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]))
