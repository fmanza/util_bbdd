"""Aviso de cambios sin confirmar tras ``execute_custom_*`` y ``execute_query_*`` (10.8.0).

Los ejecutores no confirman: un ``INSERT`` se pierde al devolver la conexión al pool o al cerrar el manager. Se avisa en el
log, una vez por transacción y sin el SQL ni sus parámetros. No se avisa en una transacción que ha abierto el propio usuario.
"""

from __future__ import annotations

import logging
import re

from typing import Any, Final

from ._transaction import driver_root, has_pending_changes, in_transaction

_COMMENTS: Final[str] = r"(?:\s+|--[^\n]*(?:\n|\Z)|/\*.*?\*/|\()*"
#: Sentencias que escriben datos, también dentro de un ``WITH``. ``CALL`` y ``EXEC`` pueden hacerlo.
_WRITES: Final[re.Pattern[str]] = re.compile(
    _COMMENTS + r"(?:(?:INSERT|UPDATE|DELETE|MERGE|REPLACE|CALL|EXEC|EXECUTE|LOAD|TRUNCATE)\b"
    r"|WITH\b.*?\b(?:INSERT|UPDATE|DELETE|MERGE)\b)",
    re.IGNORECASE | re.DOTALL,
)
#: ``BEGIN`` solo si abre una transacción: no un bloque (``BEGIN … END``, ``BEGIN TRY``, ``BEGIN NOT ATOMIC``).
_OPENS: Final[re.Pattern[str]] = re.compile(
    _COMMENTS + r"(?:START\s+TRANSACTION\b|BEGIN"
    r"(?:\s+(?:WORK|TRAN|TRANSACTION|DEFERRED|IMMEDIATE|EXCLUSIVE|ISOLATION|READ|NOT\s+DEFERRABLE|DEFERRABLE)\b[^;]*)?"
    r"\s*(?:;|\Z))",
    re.IGNORECASE | re.DOTALL,
)
_CLOSES: Final[re.Pattern[str]] = re.compile(
    _COMMENTS + r"(?:COMMIT\b|END\s*(?:;|\Z)|END\s+(?:WORK|TRANSACTION)\b"
    r"|ROLLBACK\b(?!\s+(?:(?:WORK|TRANSACTION)\s+)?TO\b))",
    re.IGNORECASE | re.DOTALL,
)
_SQLSERVER_ROOTS: Final[frozenset[str]] = frozenset({"pymssql", "pyodbc", "aioodbc", "mssql_python"})


def _autocommit(connection: Any) -> bool | None:
    """``autocommit`` de una conexión de SQL Server; ``None`` si no se sabe (en pymssql, ``autocommit`` es un método)."""
    for attribute in ("autocommit_state", "autocommit"):
        value = getattr(connection, attribute, None)
        if isinstance(value, (bool, int)):
            return bool(value)
    return None


def _leaves_changes(connection: Any, sql: str, has_rows: bool) -> bool:
    """Si ``sql``, ya ejecutada, ha dejado cambios sin confirmar en ``connection``.

    SQL Server y MariaDB Connector no dicen si la transacción ha escrito algo: cuenta la sentencia. En los demás,
    :func:`has_pending_changes`, que en PostgreSQL cuesta una consulta: no se hace tras una lectura.
    """
    root = driver_root(connection)
    writes = _WRITES.match(sql) is not None
    if root in _SQLSERVER_ROOTS:
        return writes and not has_rows and _autocommit(connection) is False
    if root == "mariadb":
        return writes and in_transaction(connection) is True
    return (writes or not has_rows) and has_pending_changes(connection)


class UnsavedChangesNotice:
    """Decide cuándo avisar.

    Args:
        logger: Logger del ejecutor.
        single_connection: Si todas las llamadas usan la misma conexión: la transacción sigue abierta de una a otra. Con
            pool, cada llamada tiene la suya, que se deshace al devolver la conexión.
    """

    def __init__(self, logger: logging.Logger, single_connection: bool) -> None:
        self._logger = logger
        self._single_connection = single_connection
        self._opened_by_user = False
        self._warned = False

    def _reset(self) -> None:
        self._opened_by_user = self._warned = False

    def before(self, connection: Any) -> None:
        """Olvida la transacción anterior si ya ha terminado (p. ej. con ``connection.commit()``)."""
        try:
            if in_transaction(connection) is False:
                self._reset()
        except Exception:
            self._logger.debug("No se pudo leer el estado de la transacción", exc_info=True)

    def after(self, connection: Any, sql: str, *, has_rows: bool) -> None:
        """Avisa si ``sql`` ha dejado cambios sin confirmar. Nunca hace fallar una consulta que ha terminado bien."""
        try:
            self._after(connection, sql, has_rows)
        except Exception:
            self._logger.debug("No se pudo comprobar si quedan cambios sin confirmar", exc_info=True)

    def _after(self, connection: Any, sql: str, has_rows: bool) -> None:
        if self._single_connection:
            # En Oracle, BEGIN empieza un bloque PL/SQL
            if _OPENS.match(sql) and driver_root(connection) != "oracledb":
                self._opened_by_user = True
                return
            if _CLOSES.match(sql):
                self._reset()
                return
            if self._opened_by_user or self._warned:
                return
        if _leaves_changes(connection, sql, has_rows):
            self._warned = self._single_connection
            self._logger.warning(
                "⚠️ La sentencia ha dejado cambios sin confirmar, que se pierden si nadie hace commit(). "
                + (
                    "Haz commit() en la conexión del manager (get_connection()) antes de cerrarlo"
                    if self._single_connection
                    else "Con pool se deshacen al terminar la llamada: usa BulkCrud, el Engine de SQLAlchemy o "
                    "use_pool=False con commit()"
                )
            )


__all__: list[str] = ["UnsavedChangesNotice"]
