"""H-1: una medición de bench_dump (subcomando ``one``) con la línea de antes de H-1 (DataFrame desde ``Row``).

El parche vive en este proceso: hay que llamar a ``one`` (``run`` lanza un subproceso por medición sin el parche,
el error de B-2). Al acabar escribe en stderr cuántos lotes pasaron por la función parcheada.
"""

import atexit
import sys

import pandas as pd

sys.path.insert(0, "scripts")
import bench_dump  # noqa: E402

import util_bbdd.dump.orchestrator as orch  # noqa: E402

from util_bbdd.dump._source_reader import _execute_read  # noqa: E402

calls = [0]


def _read_chunks_antes(conn, sql, chunk_size, params=None):
    result = _execute_read(conn, sql, chunk_size, params)
    keys = list(result.keys())
    while rows := result.fetchmany(chunk_size):
        calls[0] += 1
        yield pd.DataFrame(rows, columns=keys, dtype=object)


assert sys.argv[1] == "one", "solo el subcomando one: run lanza subprocesos sin el parche"
orch._read_chunks = _read_chunks_antes
atexit.register(lambda: print(f"[antes] lotes por la función parcheada: {calls[0]}", file=sys.stderr))
sys.exit(bench_dump.main(sys.argv[1:]))
