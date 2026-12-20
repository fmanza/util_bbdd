#!/bin/bash
# H-1: antes (parche en el proceso de la medición) y después (código real), alternados por motor y repetición.
cd /c/Desarrollo/python/libs/util_bbdd
export UTIL_BBDD_BENCH_PASSWORD=$(docker inspect util_bbdd_bench_postgres --format '{{range .Config.Env}}{{println .}}{{end}}' | sed -n 's/^POSTGRES_PASSWORD=//p')
D=.ai/sessions/2026-12-20-h1-dataframe-tuplas/scripts
OUT=build/bench/h1_ab; rm -rf $OUT; mkdir -p $OUT/antes $OUT/despues
one() {  # $1 = antes|despues, $2 = motor
  local script=scripts/bench_dump.py; [ "$1" = antes ] && script=$D/bench_antes.py
  venv/Scripts/python.exe $script one --engine $2 --variant baseline --volume large > $OUT/$1/one.out 2> $OUT/$1/one.err
  grep '^{' $OUT/$1/one.out | tail -1 >> $OUT/$1/results.jsonl
  echo "$1 $2 $(grep -o '"total_s": [0-9.]*' $OUT/$1/one.out | tail -1) $(grep '^\[antes\]' $OUT/$1/one.err)" >> $OUT/ab.log
}
for rep in 1 2; do
  for eng in postgresql mariadb mysql mssql oracle; do
    if [ $rep = 1 ]; then one antes $eng; one despues $eng; else one despues $eng; one antes $eng; fi
  done
done
for v in antes despues; do venv/Scripts/python.exe scripts/bench_dump.py summarize $OUT/$v/results.jsonl > $OUT/$v/summary.md 2>&1; done
echo done
