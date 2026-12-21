#!/bin/bash
# Lanza un script en el contenedor thick contra Oracle 23 (URL del banco con el host de la red de Docker).
cd /c/Desarrollo/python/libs/util_bbdd
source "$BENCH_ENV" >/dev/null 2>&1
URL="${UTIL_BBDD_TEST_ORACLE_URL/127.0.0.1:51521/util_bbdd_bench_oracle:1521}"
MSYS_NO_PATHCONV=1 docker run --rm --network util_bbdd_bench_default -v "$(pwd -W):/repo:ro" -e THICK="${THICK:-1}" \
  -e UTIL_BBDD_TEST_ORACLE_URL="$URL" --entrypoint python util_bbdd_oracle11_thick:local "$@" 2>&1 | sed -E 's#//[^@ ]*@#//***@#g'
