#!/bin/bash
# Lanza un script de Python en el contenedor thick contra Oracle 11 (clave del contenedor, sin imprimirla).
cd /c/Desarrollo/python/libs/util_bbdd
PW=$(docker inspect util_bbdd_bench_oracle11 --format '{{range .Config.Env}}{{println .}}{{end}}' | sed -n 's/^ORACLE_PASSWORD=//p')
PQ=$(PW="$PW" venv/Scripts/python.exe -c "import os,urllib.parse as u;print(u.quote(os.environ['PW'],safe=''))")
MSYS_NO_PATHCONV=1 docker run --rm --network util_bbdd_bench_default -v "$(pwd -W):/repo:ro" -e THICK=1 \
  -e UTIL_BBDD_TEST_ORACLE_URL="oracle+oracledb://system:${PQ}@util_bbdd_bench_oracle11:1521/?service_name=XE" \
  --entrypoint python util_bbdd_oracle11_thick:local "$@" 2>&1 | sed -E 's#//[^@ ]*@#//***@#g'
