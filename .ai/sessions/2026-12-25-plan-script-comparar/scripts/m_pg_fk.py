"""PostgreSQL: coste de leer también las claves foráneas del catálogo. 1.000 tablas con una clave cada una."""

from __future__ import annotations

import statistics
import time

from common import A, open_bench, rt

from util_bbdd.comparar._sides import Side

b = open_bench("postgresql")
N = 1000
new = Side.detail_kinds
old = lambda self, kinds, *, foreign_keys: list(kinds)  # noqa: E731
times: dict[str, list[float]] = {"con la consulta": [], "sin la consulta": []}
try:
    b.reset()
    b.run(A, ["CREATE TABLE t0 (id INT PRIMARY KEY, a INT)"])
    with b.sides[A].connect() as conn:
        for i in range(1, N):
            conn.exec_driver_sql(
                f"CREATE TABLE t{i} (id INT PRIMARY KEY, a INT, CONSTRAINT fk{i} FOREIGN KEY (a) REFERENCES t{i - 1} (id))"
            )
        conn.commit()
    for _ in range(4):
        for name, method in (("con la consulta", new), ("sin la consulta", old)):
            Side.detail_kinds = method
            left, right = (rt.inspect(b.sides[A]) for _ in range(2))
            start = time.perf_counter()
            diff = rt.SchemaComparator().compare(left, right, source_schema=A, target_schema=A)
            times[name].append(time.perf_counter() - start)
            assert not diff.has_differences
    print({k: [round(x, 2) for x in v] for k, v in times.items()})
    print({k: round(statistics.median(v[1:]), 3) for k, v in times.items()})
finally:
    b.drop()
