"""B-2: bench_dump con _read_chunks construyendo el DataFrame desde tuplas (parche en proceso; src/ sin tocar).

NO FUNCIONA: ``run`` lanza un subproceso ``one`` por medición y el parche no llega a él. Corregido en
``../../2026-12-20-h1-dataframe-tuplas/scripts/bench_antes.py`` (envoltorio de ``one`` con contador).
"""
import sys
import pandas as pd
sys.path.insert(0, "scripts")
import bench_dump
import util_bbdd.dump.orchestrator as orch
from util_bbdd.dump._source_reader import _execute_read

def _read_chunks_tuplas(conn, sql, chunk_size, params=None):
    result = _execute_read(conn, sql, chunk_size, params)
    keys = list(result.keys())
    while rows := result.fetchmany(chunk_size):
        yield pd.DataFrame(list(map(tuple, rows)), columns=keys, dtype=object)

orch._read_chunks = _read_chunks_tuplas
sys.exit(bench_dump.main(sys.argv[1:]))
