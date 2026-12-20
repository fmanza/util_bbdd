#!/bin/bash
# B-2 (D-06): repetir Q8 sobre util_bbdd 9.2.0 (develop). Mismo método que .ai/sessions/2026-09-26z-q8-medicion/NOTAS.md
cd /c/Desarrollo/python/libs/util_bbdd
export UTIL_BBDD_BENCH_PASSWORD=$(docker inspect util_bbdd_bench_postgres --format '{{range .Config.Env}}{{println .}}{{end}}' | sed -n 's/^POSTGRES_PASSWORD=//p')
OUT=build/bench/b2_d06
mkdir -p $OUT
ENG=postgresql,mariadb,mysql,mssql,oracle
venv/Scripts/python.exe scripts/bench_dump.py setup --engines mssql,oracle --volume large > $OUT/setup2.log 2>&1 || { echo "setup exit=$?"; exit 1; }; echo "setup ok"
venv/Scripts/python.exe scripts/bench_dump.py run --engines $ENG --variants baseline --volume large --repeat 2 --out $OUT > $OUT/run.log 2>&1; echo "run exit=$?"
venv/Scripts/python.exe scripts/bench_dump.py summarize $OUT/results.jsonl > $OUT/summary.md 2>&1; echo "summarize exit=$?"
PYTHONPATH=scripts venv/Scripts/python.exe .ai/sessions/2026-09-26z-q8-medicion/q8_pandas_cost.py $ENG > $OUT/q8_pandas_cost.txt 2>&1; echo "q8 exit=$?"
