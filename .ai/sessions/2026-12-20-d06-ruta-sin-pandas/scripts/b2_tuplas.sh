#!/bin/bash
cd /c/Desarrollo/python/libs/util_bbdd
export UTIL_BBDD_BENCH_PASSWORD=$(docker inspect util_bbdd_bench_postgres --format '{{range .Config.Env}}{{println .}}{{end}}' | sed -n 's/^POSTGRES_PASSWORD=//p')
S=.ai/sessions/2026-12-20-d06-ruta-sin-pandas/scripts
OUT=build/bench/b2_d06_tuplas; mkdir -p $OUT
venv/Scripts/python.exe "$S/bench_tuplas.py" run --engines postgresql,mariadb,mysql,mssql,oracle --variants baseline --volume large --repeat 2 --out $OUT > $OUT/run.log 2>&1; echo "run exit=$?"
venv/Scripts/python.exe scripts/bench_dump.py summarize $OUT/results.jsonl > $OUT/summary.md 2>&1; echo "summarize exit=$?"
