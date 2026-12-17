"""Política común de los pools de python-oracledb (sync y async)."""

from __future__ import annotations

#: ``timeout`` de ``create_pool``/``create_pool_async`` (9.0.0): segundos que una sesión puede estar inactiva antes de
#: que el pool la cierre, solo por encima de ``min``. Cierra las sesiones de ``max_overflow`` tras un pico; el mismo
#: valor que el ``max_idle`` por defecto de PostgreSQL.
ORACLE_POOL_IDLE_TIMEOUT_SECONDS: int = 300
