"""Qué errores de una carga masiva son transitorios y merecen reintento (B-13, performance-audit de bulk 2026-10-01).

Antes ``ParallelBulkLoader`` reintentaba por clase de excepción (``OperationalError``, ``TimeoutError``). Cada driver
mapea a esa clase cosas distintas: PyMySQL mete ahí errores permanentes (1045 acceso denegado, 1054 columna desconocida,
1292 valor incorrecto) y oracledb deja fuera el deadlock (ORA-00060 es ``DatabaseError``). Ahora se decide por el código
del servidor o del driver:

- Siempre: ``TimeoutError`` y los errores con los que SQLAlchemy invalidó la conexión (desconexión).
- PostgreSQL (``sqlstate``/``pgcode``): serialización ``40001``, deadlock ``40P01``, lock no disponible ``55P03``,
  apagado o reinicio del servidor ``57P01``–``57P03`` y la clase de conexión ``08``.
- MySQL/MariaDB (errno): lock wait timeout 1205, deadlock 1213, servidor desaparecido 2006, conexión perdida 2013.
- SQL Server: pyodbc por SQLSTATE (timeout ``HYT00``/``HYT01``, enlace ``08S01``…) o el error nativo 1205 (víctima de
  deadlock) en el mensaje; pymssql por número (1205); mssql-python (9.3.0) con los SQLSTATE de pyodbc (atributo
  ``sqlstate``) o el 1205 en ``ddbc_error``.
- Oracle (``code``): deadlock 60, fin de canal 3113/3114/3135, sin listener 12541 y ``DPY-4011`` (conexión cerrada).

Además distingue el COMMIT que falla sin que se sepa si el servidor lo guardó (11.0.2): :func:`transaction` y
:func:`commit` marcan ese error y ``ParallelBulkLoader`` no repite el INSERT, porque duplicaría las filas.
"""

from __future__ import annotations

import re

from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

from sqlalchemy.exc import DBAPIError, IntegrityError

_PG_RETRIABLE_SQLSTATES: frozenset[str] = frozenset({"40001", "40P01", "55P03", "57P01", "57P02", "57P03"})
_PG_RETRIABLE_CLASSES: tuple[str, ...] = ("08",)

# MySQL/MariaDB y pymssql dan el número de error como entero en args[0] (o en errno).
_RETRIABLE_ERRNOS: frozenset[int] = frozenset({1205, 1213, 2006, 2013})

_ODBC_RETRIABLE_SQLSTATES: frozenset[str] = frozenset({"HYT00", "HYT01", "08S01", "08001", "08003", "08004", "40001"})
# Error nativo de SQL Server en el mensaje de pyodbc: "... (1205) (SQLExecDirectW)".
_MSSQL_NATIVE_IN_MESSAGE = re.compile(r"\((1205)\)")

_ORACLE_RETRIABLE_CODES: frozenset[int] = frozenset({60, 3113, 3114, 3135, 12541})
_ORACLE_RETRIABLE_FULL_CODES: frozenset[str] = frozenset({"DPY-4011"})


def is_retriable(exc: BaseException) -> bool:
    """``True`` si ``exc`` es un error transitorio de la BD o de la conexión (reintentar puede funcionar)."""
    if isinstance(exc, TimeoutError):
        return True
    if not isinstance(exc, DBAPIError):
        return False
    if exc.connection_invalidated:
        return True
    return _driver_error_is_retriable(exc.orig)


def _driver_error_is_retriable(orig: Any) -> bool:
    """Decide por el código que expone el error del driver (ver el docstring del módulo)."""
    # Primero el errno: los errores del conector ``mariadb`` llevan también ``sqlstate`` (lock wait timeout 1205 →
    # ``HY000``) y, decididos por sqlstate, no se reintentaban (A2, audit-code 2026-10-01).
    errno = getattr(orig, "errno", None)  # conector mariadb
    if isinstance(errno, int) and not isinstance(errno, bool):
        return errno in _RETRIABLE_ERRNOS
    ddbc_error = getattr(orig, "ddbc_error", None)  # mssql-python (9.3.0): sqlstate ODBC y mensaje del servidor
    if isinstance(ddbc_error, str):
        sqlstate_odbc = getattr(orig, "sqlstate", None)
        return sqlstate_odbc in _ODBC_RETRIABLE_SQLSTATES or bool(_MSSQL_NATIVE_IN_MESSAGE.search(ddbc_error))
    sqlstate = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)  # psycopg 3 / psycopg2
    if isinstance(sqlstate, str):
        return sqlstate in _PG_RETRIABLE_SQLSTATES or sqlstate.startswith(_PG_RETRIABLE_CLASSES)
    args: tuple[Any, ...] = tuple(getattr(orig, "args", ()))
    if not args:
        return False
    first = args[0]
    code = getattr(first, "code", None)  # oracledb: args[0] es un _Error con code y full_code
    if isinstance(code, int):
        return code in _ORACLE_RETRIABLE_CODES or getattr(first, "full_code", None) in _ORACLE_RETRIABLE_FULL_CODES
    if isinstance(first, int) and not isinstance(first, bool):  # PyMySQL, pymssql
        return first in _RETRIABLE_ERRNOS
    if isinstance(first, str):  # pyodbc: (sqlstate, mensaje)
        message = str(args[1]) if len(args) > 1 else ""
        return first in _ODBC_RETRIABLE_SQLSTATES or bool(_MSSQL_NATIVE_IN_MESSAGE.search(message))
    return False


#: Errores del COMMIT con los que el servidor dice que ha deshecho la transacción: serialización y deadlock.
_ROLLED_BACK_SQLSTATES: frozenset[str] = frozenset({"40001", "40P01"})
_MYSQL_DEADLOCK: int = 1213
_SQLITE_BUSY: int = 5

#: Nota del error cuando falla el COMMIT y no se sabe si se guardó; es también la marca que lee ``commit_is_uncertain``.
UNCERTAIN_COMMIT_NOTE: str = (
    "el resultado del COMMIT es incierto: el servidor pudo guardar las filas antes del error. Comprueba la tabla antes "
    "de repetir la operación"
)


def _was_rolled_back(exc: BaseException) -> bool:
    """``True`` si el error del COMMIT asegura que la transacción no se ha guardado."""
    if not isinstance(exc, DBAPIError) or exc.connection_invalidated:
        return False
    if isinstance(exc, IntegrityError):  # restricción aplazada
        return True
    orig: Any = exc.orig
    first = next(iter(getattr(orig, "args", ())), None)
    codes = [getattr(orig, name, None) for name in ("sqlstate", "pgcode", "errno")] + [first]
    if any(isinstance(code, str) and code in _ROLLED_BACK_SQLSTATES for code in codes):
        return True
    if any(isinstance(code, int) and code == _MYSQL_DEADLOCK for code in codes):
        return True
    sqlite_code = getattr(orig, "sqlite_errorcode", None)
    return isinstance(sqlite_code, int) and sqlite_code & 0xFF == _SQLITE_BUSY


def _mark_failed_commit(exc: Exception) -> None:
    if not _was_rolled_back(exc) and not commit_is_uncertain(exc):
        exc.add_note(UNCERTAIN_COMMIT_NOTE)


def commit_is_uncertain(exc: BaseException) -> bool:
    """``True`` si ``exc`` es de un COMMIT que el servidor pudo guardar antes de fallar."""
    return UNCERTAIN_COMMIT_NOTE in getattr(exc, "__notes__", ())


def commit(connection: Any) -> None:
    """``connection.commit()`` que marca el error si no se sabe si se guardó."""
    try:
        connection.commit()
    except Exception as exc:
        _mark_failed_commit(exc)
        raise


@contextmanager
def transaction(engine: Any) -> Generator[Any]:
    """``engine.begin()`` que marca el error si lo que falla es el COMMIT y no se sabe si se guardó."""
    finished = False
    try:
        with engine.begin() as connection:
            yield connection
            finished = True
    except Exception as exc:
        if finished:
            _mark_failed_commit(exc)
        raise


__all__: list[str] = ["UNCERTAIN_COMMIT_NOTE", "commit", "commit_is_uncertain", "is_retriable", "transaction"]
