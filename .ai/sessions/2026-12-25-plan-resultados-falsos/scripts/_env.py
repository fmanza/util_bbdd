"""Conexiones de los contenedores propios (plan-b3-*). Las contraseñas llegan por B3_PWD y B3_RO; aquí no hay ninguna."""

import os
import warnings

warnings.filterwarnings("ignore", category=DeprecationWarning)
PWD = os.environ["B3_PWD"]
RO = os.environ["B3_RO"]
MARIA = {"host": "127.0.0.1", "port": 57307, "user": "root", "password": PWD, "database": "b3"}
PG = {"host": "127.0.0.1", "port": 57432, "user": "postgres", "password": PWD, "database": "ventas.2023"}
MSSQL = {"host": "127.0.0.1", "port": 57433, "user": "sa", "password": PWD, "database": "master"}
ORA = {"host": "127.0.0.1", "port": 57521, "user": "b3", "password": PWD, "service_name": "FREEPDB1"}
