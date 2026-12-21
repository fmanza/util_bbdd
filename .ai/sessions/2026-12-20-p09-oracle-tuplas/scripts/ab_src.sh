#!/bin/bash
# B-3 (P-09), P7: INSERT de 1M filas en Oracle 23 con el código real, oracle-sqlalchemy y baseline alternados (3 rondas).
cd /c/Desarrollo/python/libs/util_bbdd
source "$BENCH_ENV" >/dev/null 2>&1
D=.ai/sessions/2026-12-20-p09-oracle-tuplas/scripts
OUT=build/bench/p09_src; rm -rf $OUT; mkdir -p $OUT
for r in 1 2 3; do
  if [ $r = 2 ]; then order="baseline oracle-sqlalchemy"; else order="oracle-sqlalchemy baseline"; fi
  for v in $order; do
    venv/Scripts/python.exe $D/bench_src.py --engines oracle --variants $v --ops insert --sizes 1000000 --repeat 1 --out $OUT/r${r}_$v > $OUT/r${r}_$v.log 2>&1
    echo "r$r $v exit=$? $(grep '\[p09\]' $OUT/r${r}_$v.log)" >> $OUT/ab.log
  done
done
echo done
