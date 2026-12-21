"""Spike B-5: cota con solape (un hilo serializa el lote siguiente mientras el servidor carga el actual)."""

import os
import queue
import sys
import threading
import time

import pandas as pd

sys.path.insert(0, "scripts")
sys.path.insert(0, os.path.dirname(__file__))
import bench_bulk as b  # noqa: E402

from sqlalchemy import create_engine, func, select  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

from p06_loader import BufferLoadConnection, load_sql  # noqa: E402

ESC = (("\\", "\\\\"), ("\t", "\\t"), ("\n", "\\n"), ("\r", "\\r"), ("\0", "\\0"))


def fast(df: pd.DataFrame) -> bytes:
    cols = []
    for _, col in df.items():
        mask = col.isna().to_numpy()
        if col.dtype == object or pd.api.types.is_string_dtype(col):
            s = col.astype(str).str.strip()
            for r, e in ESC:
                s = s.str.replace(r, e, regex=False)
            arr = s.to_numpy(dtype=object)
        elif pd.api.types.is_datetime64_any_dtype(col):
            arr = col.astype(str).to_numpy(dtype=object)
        else:
            arr = col.to_numpy().astype(str).astype(object)
        if mask.any():
            arr[mask] = "\\N"
        cols.append(arr)
    return ("\n".join(map("\t".join, zip(*cols))) + "\n").encode()


def main(rows: int, batch: int) -> None:
    url = make_url(b.resolve_engine_url("mariadb_connector"))
    engine = create_engine(url)
    table = b.build_table("mariadb")
    b.reset_table(engine, table)
    df = b.make_dataframe(rows, "mariadb")
    q: queue.Queue = queue.Queue(maxsize=2)
    start = time.perf_counter()

    def produce() -> None:
        for lo in range(0, rows, batch):
            q.put(fast(df.iloc[lo : lo + batch]))
        q.put(None)

    threading.Thread(target=produce, daemon=True).start()
    conn = BufferLoadConnection(host=url.host, port=url.port, user=url.username, password=url.password,
                                database=url.database, charset="utf8mb4")
    sql = load_sql(table.name, list(df.columns), engine.dialect.identifier_preparer.quote)
    while (payload := q.get()) is not None:
        conn.load(sql, payload)
    conn.commit()
    conn.close()
    seconds = time.perf_counter() - start
    with engine.connect() as c:
        count = c.execute(select(func.count()).select_from(table)).scalar()
    print(f"solape: {seconds:.2f} s, filas={count}, lote={batch}")
    b.drop_table(engine, table)


if __name__ == "__main__":
    main(int(sys.argv[1]), int(sys.argv[2]))
