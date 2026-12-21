#!/bin/bash
# Construye la imagen y lanza los tests indicados contra util_bbdd_bench_oracle11 (usuario SYSTEM, SID XE).
# La clave sale del contenedor en tiempo de ejecución; la URL solo vive en el entorno del contenedor de pruebas.
set -e
cd /c/Desarrollo/python/libs/util_bbdd
D=.ai/sessions/2026-12-20-p09-oracle-tuplas/scripts/oracle11
docker build -q -t util_bbdd_oracle11_thick:local $D >/dev/null
PW=$(docker inspect util_bbdd_bench_oracle11 --format '{{range .Config.Env}}{{println .}}{{end}}' | sed -n 's/^ORACLE_PASSWORD=//p')
PQ=$(PW="$PW" venv/Scripts/python.exe -c "import os,urllib.parse as u;print(u.quote(os.environ['PW'],safe=''))")
MSYS_NO_PATHCONV=1 docker run --rm --network util_bbdd_bench_default \
  -v "$(pwd -W):/repo:ro" \
  -e UTIL_BBDD_TEST_ORACLE_URL="oracle+oracledb://system:${PQ}@util_bbdd_bench_oracle11:1521/?service_name=XE" \
  util_bbdd_oracle11_thick:local "$@"
