"""Política común de los pools de python-oracledb (sync y async)."""

from __future__ import annotations

#: ``timeout`` de ``create_pool``/``create_pool_async`` (9.0.0): segundos que una sesión puede estar inactiva antes de
#: que el pool la cierre, solo por encima de ``min``. Cierra las sesiones de ``max_overflow`` tras un pico; el mismo
#: valor que el ``max_idle`` por defecto de PostgreSQL.
ORACLE_POOL_IDLE_TIMEOUT_SECONDS: int = 300

#: Código de python-oracledb cuando vence ``wait_timeout`` con ``POOL_GETMODE_TIMEDWAIT`` («timed out waiting for the
#: connection pool to return a connection», ``ERR_POOL_NO_CONNECTION_AVAILABLE``).
_POOL_WAIT_TIMEOUT_CODE: str = "DPY-4005"


def is_pool_wait_timeout(error: BaseException) -> bool:
    """Indica si ``error`` es el de python-oracledb al vencer la espera de una conexión del pool (hotfix B2)."""
    detail = error.args[0] if error.args else None
    return getattr(detail, "full_code", None) == _POOL_WAIT_TIMEOUT_CODE
