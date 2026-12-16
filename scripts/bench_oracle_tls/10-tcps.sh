#!/bin/bash
# Listener TCPS del Oracle 23 del banco (docker-compose.bench-oracle-tls.yml). Lo ejecuta la imagen gvenzl en cada
# arranque (/container-entrypoint-startdb.d): reescribe listener.ora y sqlnet.ora con el wallet montado en
# /opt/oracle/bench-wallet y reinicia el listener. TCP sigue en 1521; TCPS, en 2484 (sin certificado de cliente).
set -e
WALLET=/opt/oracle/bench-wallet
ADMIN="${ORACLE_HOME}/network/admin"
cat > "${ADMIN}/listener.ora" <<EOT
LISTENER =
  (DESCRIPTION_LIST =
    (DESCRIPTION =
      (ADDRESS = (PROTOCOL = IPC)(KEY = EXTPROC_FOR_FREE))
      (ADDRESS = (PROTOCOL = TCP)(HOST=)(PORT = 1521))
      (ADDRESS = (PROTOCOL = TCPS)(HOST=)(PORT = 2484))
    )
  )

DEFAULT_SERVICE_LISTENER = FREE
WALLET_LOCATION = (SOURCE = (METHOD = FILE)(METHOD_DATA = (DIRECTORY = ${WALLET})))
SSL_CLIENT_AUTHENTICATION = FALSE
EOT
cat > "${ADMIN}/sqlnet.ora" <<EOT
NAMES.DIRECTORY_PATH = (EZCONNECT, TNSNAMES)
# See https://github.com/gvenzl/oci-oracle-xe/issues/43
DISABLE_OOB=ON
BREAK_POLL_SKIP=1000
WALLET_LOCATION = (SOURCE = (METHOD = FILE)(METHOD_DATA = (DIRECTORY = ${WALLET})))
SSL_CLIENT_AUTHENTICATION = FALSE
EOT
lsnrctl stop > /dev/null 2>&1 || true
lsnrctl start
echo "alter system register;" | sqlplus -s / as sysdba
