#!/bin/bash
# B-4 (P-04), P8: INSERT de 1M filas en SQL Server 2022 con el código real, pymssql y mssql_python alternados (3 rondas).
cd /c/Desarrollo/python/libs/util_bbdd
source "$BENCH_ENV" >/dev/null 2>&1
OUT=build/bench/p04_src; rm -rf $OUT; mkdir -p $OUT
for r in 0 1 2; do
  if [ $r = 1 ]; then order="mssql_python pymssql"; else order="pymssql mssql_python"; fi
  for v in $order; do
    PYTHONPATH=src venv/Scripts/python.exe .ai/sessions/2026-12-20-p04-mssql-python/scripts/bench_src.py $v 1000000 2> $OUT/r${r}_$v.err | grep '^{' >> $OUT/results.jsonl
  done
done
echo done
