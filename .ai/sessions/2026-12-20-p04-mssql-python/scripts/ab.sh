#!/bin/bash
# B-4 (P-04): INSERT de 1M filas en SQL Server 2022, tres vías alternadas (orden rotado por ronda), 3 rondas.
cd /c/Desarrollo/python/libs/util_bbdd
source "$BENCH_ENV" >/dev/null 2>&1
PY="$VENV_MSSQLPY/Scripts/python.exe"
OUT=build/bench/p04; rm -rf $OUT; mkdir -p $OUT
V=(pymssql-openjson mssqlpython-openjson mssqlpython-bulkcopy)
for r in 0 1 2; do
  for k in 0 1 2; do
    v=${V[$(( (k + r) % 3 ))]}
    PYTHONPATH=src "$PY" .ai/sessions/2026-12-20-p04-mssql-python/scripts/bench_p04.py $v 1000000 2> $OUT/r${r}_$v.err | grep '^{' >> $OUT/results.jsonl
  done
done
echo done
