"""Activa el modo thick de python-oracledb (Instant Client 19c) y lanza pytest con los argumentos recibidos.

Con el modo thick activo en el proceso, todas las conexiones de oracledb lo usan, también las que crean los tests con
``create_engine("oracle+oracledb://...")``.
"""

import os
import sys

import oracledb
import pytest

oracledb.init_oracle_client(lib_dir=os.environ["ORACLE_CLIENT_LIB"])
print(f"[oracle11] thick={not oracledb.is_thin_mode()} cliente={oracledb.clientversion()}", flush=True)
sys.exit(pytest.main(["-p", "no:cacheprovider", *sys.argv[1:]]))
