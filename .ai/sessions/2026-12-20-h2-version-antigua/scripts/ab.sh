#!/bin/bash
# H-2: volcado del banco large con v0.16.1 (worktree) y develop, alternados por motor y repetición, en la misma tanda.
cd /c/Desarrollo/python/libs/util_bbdd
export UTIL_BBDD_BENCH_PASSWORD=$(docker inspect util_bbdd_bench_postgres --format '{{range .Config.Env}}{{println .}}{{end}}' | sed -n 's/^POSTGRES_PASSWORD=//p')
OLD=$(pwd)/build/h2/v0.16.1
OUT=build/bench/h2_ab; rm -rf $OUT; mkdir -p $OUT/v0.16.1 $OUT/develop
one() {  # $1 = v0.16.1|develop, $2 = motor
  if [ "$1" = v0.16.1 ]; then
    PYTHONPATH="$OLD/src" venv/Scripts/python.exe -c "import util_bbdd; print('[h2]', util_bbdd.__file__)" > $OUT/$1/where_$2.txt
    PYTHONPATH="$OLD/src" venv/Scripts/python.exe $OLD/scripts/bench_dump.py one --engine $2 --variant baseline --volume large > $OUT/$1/one.out 2> $OUT/$1/one.err
  else
    venv/Scripts/python.exe -c "import util_bbdd; print('[h2]', util_bbdd.__file__)" > $OUT/$1/where_$2.txt
    venv/Scripts/python.exe scripts/bench_dump.py one --engine $2 --variant baseline --volume large > $OUT/$1/one.out 2> $OUT/$1/one.err
  fi
  local rc=$?
  grep '^{' $OUT/$1/one.out | tail -1 >> $OUT/$1/results.jsonl
  echo "$1 $2 exit=$rc $(grep -o '"total_s": [0-9.]*' $OUT/$1/one.out | tail -1) $(grep -o '"verify": {"ok": [a-z]*' $OUT/$1/one.out | tail -1)" >> $OUT/ab.log
  cp $OUT/$1/one.err $OUT/$1/err_$2_$rc.txt
}
for rep in 1 2; do
  for eng in postgresql mariadb mysql mssql oracle; do
    if [ $rep = 1 ]; then one v0.16.1 $eng; one develop $eng; else one develop $eng; one v0.16.1 $eng; fi
  done
done
venv/Scripts/python.exe scripts/bench_dump.py summarize $OUT/develop/results.jsonl > $OUT/develop/summary.md 2>&1
echo done
