"""Transacción de solo lectura por motor para ``execute_custom_*(read_only=True)`` (v4.6.0, G19 de util_bbdd_web).

La consulta se ejecuta entre un prólogo que pone la transacción (o la sesión) en solo lectura y un ``rollback()`` que
siempre la cierra, seguido del epílogo que devuelve la sesión a su estado (SQLite y HSQLDB). Así, una escritura falla en
el motor en lugar de aplicarse, y nada queda confirmado.

SQL Server no tiene transacciones de solo lectura: el prólogo abre una transacción explícita y el ``rollback()`` final
deshace cualquier cambio. Es una garantía más débil (la escritura llega a ejecutarse y bloquea filas hasta el rollback).
"""

from __future__ import annotations

import math

from typing import Final

from util_bbdd._core.exceptions import InvalidArgumentError

#: Sentencias antes de la consulta. MySQL/MariaDB y Oracle necesitan empezar una transacción nueva: ``SET``/``START
#: TRANSACTION`` solo valen como primera sentencia (el ``rollback()`` previo cierra la que hubiera abierta).
READ_ONLY_PRELUDE: Final[dict[str, tuple[str, ...]]] = {
    "postgresql": ("SET TRANSACTION READ ONLY",),
    "mysql": ("START TRANSACTION READ ONLY",),
    "mariadb": ("START TRANSACTION READ ONLY",),
    "oracle": ("SET TRANSACTION READ ONLY",),
    "sqlserver": ("BEGIN TRANSACTION",),
    "sqlite": ("PRAGMA query_only = ON",),
    "hsqldb": ("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY",),
}

#: Sentencias después del ``rollback()`` final: las marcas de solo lectura de sesión se quitan.
READ_ONLY_EPILOGUE: Final[dict[str, tuple[str, ...]]] = {
    "sqlite": ("PRAGMA query_only = OFF",),
    "hsqldb": ("SET SESSION CHARACTERISTICS AS TRANSACTION READ WRITE",),
}


def read_only_statements(db_type: str | None) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Prólogo y epílogo de solo lectura de ``db_type``.

    Raises:
        ValueError: Si ``db_type`` no se indica o no es un motor soportado.
    """
    key = (db_type or "").lower().strip()
    if key not in READ_ONLY_PRELUDE:
        raise InvalidArgumentError(
            f"read_only=True necesita el db_type del motor (soportados: {', '.join(READ_ONLY_PRELUDE)})",
            code="READ_ONLY_DB_TYPE_REQUIRED",
            params={"supported": sorted(READ_ONLY_PRELUDE)},
        )
    return READ_ONLY_PRELUDE[key], READ_ONLY_EPILOGUE.get(key, ())


def validate_max_rows(max_rows: int | None) -> None:
    """``ValueError`` si ``max_rows`` no es ``None`` ni un entero ≥ 1 (``bool`` no cuenta como entero)."""
    if max_rows is not None and (isinstance(max_rows, bool) or not isinstance(max_rows, int) or max_rows < 1):
        raise InvalidArgumentError(
            f"max_rows debe ser un entero >= 1 o None, recibido: {max_rows!r}",
            code="OPTION_NOT_POSITIVE_INT_OR_NONE",
            params={"option": "max_rows", "value": repr(max_rows)},
        )


#: SQLSTATE de PostgreSQL para una sentencia cancelada (``statement_timeout`` o ``pg_cancel_backend``).
_PG_QUERY_CANCELED: Final[str] = "57014"
#: Errores de MySQL (``max_execution_time``, 3024) y MariaDB (``max_statement_time``, 1969) por plazo agotado.
_MYSQL_TIMEOUT_ERRNOS: Final[frozenset[int]] = frozenset({3024, 1969})
#: Variable de sesión del plazo de cada motor de la familia MySQL (8.1.0, B6).
_MYSQL_TIMEOUT_VARIABLE: Final[dict[str, str]] = {"mysql": "max_execution_time", "mariadb": "max_statement_time"}
#: Variable de usuario que guarda el plazo de la sesión mientras dura la consulta.
_SAVED_TIMEOUT: Final[str] = "@util_bbdd_saved_timeout"


def _server_milliseconds(db_type: str | None, timeout: float | None) -> tuple[str, int] | None:
    """Motor normalizado y plazo en milisegundos (mínimo 1: 0 desactiva el límite), o ``None`` sin plazo en servidor."""
    key = (db_type or "").lower().strip()
    if timeout is None or not math.isfinite(timeout) or key not in ("postgresql", *_MYSQL_TIMEOUT_VARIABLE):
        return None  # un plazo infinito (o NaN) no limita nada en el servidor
    return key, max(1, math.ceil(timeout * 1000))


def server_timeout_statements(db_type: str | None, timeout: float | None) -> tuple[str, ...]:
    """Sentencias que ponen ``timeout`` (segundos) como plazo en el servidor, dentro de la transacción de solo lectura.

    PostgreSQL (5.0.0, D8-4 del plan de util_bbdd_web): ``SET LOCAL statement_timeout``, que dura hasta el
    ``rollback()`` que cierra la transacción. MySQL y MariaDB (8.1.0, B6): guardan el plazo de la sesión (el
    ``query_timeout`` de la conexión o el del servidor) y fijan el suyo; ``server_timeout_restore`` lo devuelve. En el
    resto de motores el plazo sigue siendo solo del cliente. MySQL solo corta ``SELECT``, que es lo que admite una
    consulta de solo lectura; un ``SLEEP`` cortado no da error (devuelve 1).
    """
    resolved = _server_milliseconds(db_type, timeout)
    if resolved is None:
        return ()
    key, milliseconds = resolved
    if key == "postgresql":
        return (f"SET LOCAL statement_timeout = {milliseconds}",)
    variable = _MYSQL_TIMEOUT_VARIABLE[key]
    value = str(milliseconds) if key == "mysql" else f"{milliseconds / 1000:.3f}"  # MariaDB: segundos con decimales
    return (f"SET {_SAVED_TIMEOUT} = @@SESSION.{variable}, SESSION {variable} = {value}",)


def server_timeout_restore(db_type: str | None, timeout: float | None) -> tuple[str, ...]:
    """Sentencias que, tras el ``rollback()`` final, devuelven a la sesión el plazo que ``server_timeout_statements``
    guardó (MySQL y MariaDB; PostgreSQL no lo necesita: ``SET LOCAL`` acaba con la transacción)."""
    resolved = _server_milliseconds(db_type, timeout)
    if resolved is None or resolved[0] == "postgresql":
        return ()
    variable = _MYSQL_TIMEOUT_VARIABLE[resolved[0]]
    # COALESCE: si el prólogo no llegó a ejecutarse, la sesión se queda como estaba (sin error por NULL).
    return (f"SET SESSION {variable} = COALESCE({_SAVED_TIMEOUT}, @@SESSION.{variable}), {_SAVED_TIMEOUT} = NULL",)


def _mysql_errno(source: object) -> int | None:
    """Código de error de MySQL/MariaDB: ``errno`` (MariaDB Connector/Python) o ``args[0]`` (PyMySQL, aiomysql)."""
    errno = getattr(source, "errno", None)
    if type(errno) is int:
        return errno
    args = getattr(source, "args", None)
    return args[0] if isinstance(args, tuple) and args and type(args[0]) is int else None


def is_server_timeout(err: BaseException) -> bool:
    """``True`` si ``err`` (o su cadena de causas) es la cancelación por plazo del servidor.

    PostgreSQL por ``statement_timeout``: psycopg2 da el SQLSTATE en ``pgcode``; psycopg 3 y asyncpg, en ``sqlstate``.
    MySQL (3024) y MariaDB (1969), por ``max_execution_time`` y ``max_statement_time`` (8.1.0). SQLAlchemy envuelve el
    error del driver en ``orig``.
    """
    seen: set[int] = set()
    current: BaseException | None = err
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        for source in (current, getattr(current, "orig", None)):
            if any(getattr(source, attr, None) == _PG_QUERY_CANCELED for attr in ("pgcode", "sqlstate")):
                return True
            if source is not None and _mysql_errno(source) in _MYSQL_TIMEOUT_ERRNOS:
                return True
        current = current.__cause__ or current.__context__
    return False


__all__: list[str] = [
    "READ_ONLY_EPILOGUE",
    "READ_ONLY_PRELUDE",
    "is_server_timeout",
    "read_only_statements",
    "server_timeout_restore",
    "server_timeout_statements",
    "validate_max_rows",
]
