#!/bin/bash
# B-3 (P-09): INSERT de 1M filas en Oracle 23, baseline y p09 alternados (3 rondas), una medición por ejecución.
cd /c/Desarrollo/python/libs/util_bbdd
source "$BENCH_ENV" >/dev/null 2>&1
D=.ai/sessions/2026-12-20-p09-oracle-tuplas/scripts
OUT=build/bench/p09; rm -rf $OUT; mkdir -p $OUT
for r in 1 2 3; do
  if [ $r = 2 ]; then order="p09-oracle-tuples baseline"; else order="baseline p09-oracle-tuples"; fi
  for v in $order; do
    venv/Scripts/python.exe $D/bench_p09.py --engines oracle --variants $v --ops insert --sizes 1000000 --repeat 1 --out $OUT/r${r}_$v > $OUT/r${r}_$v.log 2>&1
    echo "r$r $v exit=$? $(grep '\[p09\]' $OUT/r${r}_$v.log)" >> $OUT/ab.log
  done
done
echo done
