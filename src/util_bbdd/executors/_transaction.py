"""Estado de la transacción de una conexión nativa, para no deshacer lo que el usuario tiene pendiente (COR-07).

Lo usan los ejecutores de consultas (``read_only=True``) y el del catálogo (``managers/_catalog_executor.py``).
"""

from __future__ import annotations

from typing import Any, Final

from .._core.exceptions import DatabaseOperationError

_SERVER_STATUS_IN_TRANS: Final[int] = 0x0001  # protocolo MySQL/MariaDB: SERVER_STATUS_IN_TRANS
_PG_IN_TRANSACTION: Final[int] = 2  # TransactionStatus.INTRANS de psycopg (3 es una transacción abortada)
#: Solo hay transacción asignada si se ha escrito o bloqueado algo: leer no la asigna. Una fila, o ninguna.
_PG_HAS_WRITTEN: Final[str] = "SELECT 1 WHERE txid_current_if_assigned() IS NOT NULL"

_PG_10: Final[int] = 100000  # primera versión con txid_current_if_assigned()

PENDING_CHANGES_CODE: Final[str] = "READ_ONLY_PENDING_CHANGES"


def driver_root(connection: Any) -> str:
    """Módulo raíz del driver de ``connection``, desenvolviendo el proxy de un pool de SQLAlchemy (MySQL con pool)."""
    root = type(connection).__module__.split(".")[0]
    if root == "sqlalchemy":
        wrapped = getattr(connection, "dbapi_connection", None)
        if wrapped is not None and wrapped is not connection:
            return driver_root(wrapped)
    return root


def in_transaction(connection: Any) -> bool | None:
    """Si la conexión tiene una transacción abierta; ``None`` si el driver no permite saberlo.

    psycopg 3 (``info.transaction_status``), psycopg2 (``get_transaction_status()``), python-oracledb
    (``transaction_in_progress``), sqlite3/aiosqlite (``in_transaction``), asyncpg (``is_in_transaction()``) y
    PyMySQL/aiomysql (``server_status``). El resto (pyodbc, pymssql, jaydebeapi…) devuelve ``None``.

    SQL Server (H1-MS, v0.42.1): pymssql, pyodbc, aioodbc y mssql-python tienen ``@@TRANCOUNT = 1`` desde que
    conectan, así que ``@@TRANCOUNT`` tampoco distingue una transacción del usuario; no se hace ``rollback``. Con READ
    COMMITTED la lectura no retiene bloqueos y el DDL de otra sesión se ve tras ``clear_cache()``
    (``test_catalog_transaction_end.py``).
    """
    # Solo valores int/bool reales: un atributo con otro tipo (p. ej. un Mock) no informa del estado.
    status = getattr(getattr(connection, "info", None), "transaction_status", None)
    if isinstance(status, int):
        return status != 0  # TransactionStatus.IDLE (IntEnum)
    get_status = getattr(connection, "get_transaction_status", None)
    if callable(get_status):
        value = get_status()
        if isinstance(value, int):
            return value != 0  # TRANSACTION_STATUS_IDLE
    for attribute in ("transaction_in_progress", "in_transaction"):
        value = getattr(connection, attribute, None)
        if isinstance(value, bool):
            return value
    is_in_transaction = getattr(connection, "is_in_transaction", None)
    if callable(is_in_transaction):
        value = is_in_transaction()
        if isinstance(value, bool):
            return value
    server_status = getattr(connection, "server_status", None)
    if isinstance(server_status, int):
        return bool(server_status & _SERVER_STATUS_IN_TRANS)
    return None


def is_aborted(connection: Any) -> bool:
    """Si PostgreSQL ya ha anulado la transacción abierta por un error: solo admite ``rollback()``."""
    return getattr(getattr(connection, "info", None), "transaction_status", None) == _PG_IN_TRANSACTION + 1


def has_pending_changes(connection: Any) -> bool:
    """Si consta que la conexión tiene una transacción con cambios que un ``rollback()`` perdería.

    No basta con que haya transacción: en PostgreSQL y MariaDB la abre un simple ``SELECT``. PostgreSQL dice si se ha
    escrito algo; los drivers de SQLite, Oracle y MySQL (PyMySQL, aiomysql) solo la marcan con una escritura o si se abre
    a mano, y asyncpg, si se abre a mano. Devuelve ``False`` cuando no se puede saber: MariaDB Connector no distingue leer
    de escribir, SQL Server no informa, PostgreSQL 9.6 no tiene la función, y PyMySQL y aiomysql no se enteran de una
    escritura que devuelve filas (``INSERT … RETURNING``).
    """
    if in_transaction(connection) is not True:
        return False
    root = driver_root(connection)
    if root == "mariadb":
        return False
    if root not in ("psycopg", "psycopg2"):
        return True
    info = getattr(connection, "info", None)
    if getattr(info, "transaction_status", None) != _PG_IN_TRANSACTION:
        return False
    if getattr(info, "server_version", _PG_10) < _PG_10:
        return False
    cursor = connection.cursor()
    try:
        cursor.execute(_PG_HAS_WRITTEN)
        return cursor.fetchone() is not None
    finally:
        cursor.close()


def reject_pending_changes(connection: Any) -> None:
    """``read_only=True`` empieza y termina con un ``rollback()``: no se ejecuta si se llevaría cambios del usuario.

    Raises:
        DatabaseOperationError: ``READ_ONLY_PENDING_CHANGES`` si :func:`has_pending_changes`. No se toca la conexión.
    """
    if has_pending_changes(connection):
        raise DatabaseOperationError(
            "read_only=True no se puede usar con una transacción abierta que tiene cambios sin confirmar: se perderían. "
            "Haz commit() o rollback() antes, o lanza la consulta con otro manager",
            "CUSTOM",
            code="READ_ONLY_PENDING_CHANGES",
        )
