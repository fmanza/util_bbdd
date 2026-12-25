"""Transacción de solo lectura por motor para ``execute_custom_*(read_only=True)`` (v4.6.0, G19 de util_bbdd_web).

La consulta se ejecuta entre un prólogo que pone la transacción (o la sesión) en solo lectura y un ``rollback()`` que
siempre la cierra, seguido del epílogo que devuelve la sesión a su estado (SQLite y HSQLDB). Así, una escritura falla en
el motor en lugar de aplicarse, y nada queda confirmado.

Una sentencia que confirma por su cuenta se salía de la transacción (10.2.0, COR-08). Cada motor lo impide a su manera:

* PostgreSQL (psycopg): protocolo extendido, que solo admite una sentencia por envío (:func:`single_statement`).
* MySQL y MariaDB: además de la transacción, la **sesión** en solo lectura. El DDL confirma la transacción, pero la
  siguiente, en la que se ejecuta, también es de solo lectura. aiomysql acepta varias sentencias en un texto, que
  podrían quitarla: se desactiva mientras dura la consulta (:func:`set_multi_statements`).
* Oracle: solo se envía ``SELECT`` o ``WITH`` (:func:`require_query`): ni DDL ni PL/SQL.

SQL Server no tiene transacciones de solo lectura: el prólogo abre una transacción explícita y el ``rollback()`` final
deshace cualquier cambio. Es una garantía más débil: la escritura llega a ejecutarse y bloquea filas hasta el rollback, y
un texto con ``COMMIT`` puede confirmarla. Con SQL de terceros hay que pasar antes ``validate_read_only`` y usar un usuario
sin permisos de escritura.
"""

from __future__ import annotations

import math
import re

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Final

from util_bbdd._core.exceptions import InvalidArgumentError

#: Variable de la sesión que la pone en solo lectura, con su nombre en cada servidor: MySQL ejecuta el primer comentario
#: y MariaDB el segundo. Así vale también si ``db_type`` dice ``mysql`` y el servidor es MariaDB, o al revés.
_MYSQL_READ_ONLY_VARIABLE: Final[str] = "@@SESSION./*!50720 transaction_read_only*//*M!100000 tx_read_only*/"
#: Variable de usuario que guarda el valor que tenía la sesión (puede estar en solo lectura por configuración).
_SAVED_READ_ONLY: Final[str] = "@util_bbdd_saved_read_only"
_MYSQL_PRELUDE: Final[tuple[str, ...]] = (
    f"SET {_SAVED_READ_ONLY} = {_MYSQL_READ_ONLY_VARIABLE}, {_MYSQL_READ_ONLY_VARIABLE} = 1",
    "START TRANSACTION READ ONLY",
)
#: COALESCE: si el prólogo no llegó a ejecutarse, la sesión se queda como estaba.
_MYSQL_EPILOGUE: Final[tuple[str, ...]] = (
    f"SET {_MYSQL_READ_ONLY_VARIABLE} = COALESCE({_SAVED_READ_ONLY}, {_MYSQL_READ_ONLY_VARIABLE}), "
    f"{_SAVED_READ_ONLY} = NULL",
)

#: Orden ``COM_SET_OPTION`` del protocolo de MySQL.
_COM_SET_OPTION: Final[int] = 0x1B

#: Sentencias antes de la consulta. MySQL/MariaDB y Oracle necesitan empezar una transacción nueva: ``SET``/``START
#: TRANSACTION`` solo valen como primera sentencia (el ``rollback()`` previo cierra la que hubiera abierta).
READ_ONLY_PRELUDE: Final[dict[str, tuple[str, ...]]] = {
    "postgresql": ("SET TRANSACTION READ ONLY",),
    "mysql": _MYSQL_PRELUDE,
    "mariadb": _MYSQL_PRELUDE,
    "oracle": ("SET TRANSACTION READ ONLY",),
    "sqlserver": ("BEGIN TRANSACTION",),
    "sqlite": ("PRAGMA query_only = ON",),
    "hsqldb": ("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY",),
}

#: Sentencias después del ``rollback()`` final: las marcas de solo lectura de sesión se quitan.
READ_ONLY_EPILOGUE: Final[dict[str, tuple[str, ...]]] = {
    "mysql": _MYSQL_EPILOGUE,
    "mariadb": _MYSQL_EPILOGUE,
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


#: Partes de una sentencia de Oracle, en este orden. Un comentario ``--`` solo acaba en ``\n``, y ``q'a…a'`` distingue
#: mayúsculas en su marca (comprobado en Oracle 23): la expresión no puede llevar ``IGNORECASE``.
#: Los espacios son los de Oracle. Cualquier otro carácter no ASCII cuenta como parte de un nombre: si no lo es, la sentencia
#: ya es incorrecta.
_ORACLE_TOKEN: Final[re.Pattern[str]] = re.compile(
    r"""(?P<skip>[\t-\r\ \u3000]+|--[^\n]*|/\*.*?\*/)
    |(?P<text>[nN]?[qQ]'(?:\[.*?\]|\{.*?\}|\(.*?\)|<.*?>|(?P<mark>[^\s\[{(<]).*?(?P=mark))'|'[^']*'|"[^"]*")
    |(?P<word>(?:[\w$\#]|[^\x00-\x7f\u3000])+)
    |(?P<other>.)""",
    re.DOTALL | re.VERBOSE,
)


def _oracle_tokens(sql: str) -> list[str] | None:
    """Palabras y signos de ``sql`` en mayúsculas, sin comentarios; un texto o un nombre entre comillas es ``"'"``.

    ``None`` si algo no se reconoce (un comentario o unas comillas sin cerrar, un carácter no imprimible, o ``xq'…'``, que
    se podría leer de dos formas): con la duda no se puede asegurar que sea una consulta.
    """
    tokens: list[str] = []
    end_of_word = -1
    for match in _ORACLE_TOKEN.finditer(sql):
        token = match.group()
        if match["skip"] is not None:
            continue
        if match["text"] is not None:
            if match.start() == end_of_word and token.startswith("'") and tokens[-1].endswith("Q"):
                return None
            tokens.append("'")
        elif not token.isprintable():
            return None
        elif match["word"] is not None:
            tokens.append(token.upper())
            end_of_word = match.end()
        elif token in "'\"" or sql.startswith("/*", match.start()):
            return None
        else:
            tokens.append(token)
    return tokens


def _is_oracle_query(sql: str) -> bool:
    """``True`` si ``sql`` empieza por ``SELECT`` o ``WITH`` y no declara funciones ni procedimientos.

    ``WITH FUNCTION f…`` es PL/SQL, que puede confirmar en una transacción autónoma, y vale también en una subconsulta
    con el hint ``WITH_PLSQL``. Una CTE o una columna que se llame ``function`` sí se admite si no le sigue otra palabra.
    """
    tokens = _oracle_tokens(sql)
    if tokens is None:
        return False
    first = next((token for token in tokens if token != "("), None)
    declares_code = any(
        word == "WITH"
        and kind in ("FUNCTION", "PROCEDURE")
        and following != "AS"
        and re.match(r"[\w$#']|[^\x00-\x7f]", following)
        for word, kind, following in zip(tokens, tokens[1:], [*tokens[2:], ""], strict=False)
    )
    return first in ("SELECT", "WITH") and not declares_code


def require_query(db_type: str | None, sql: str) -> None:
    """En Oracle, rechaza antes de enviarla cualquier sentencia que no sea una consulta (10.2.0, COR-08).

    El DDL y los bloques PL/SQL confirman aunque la transacción sea de solo lectura. No devuelven filas, así que ya
    terminaban en error, pero después de ejecutarse.

    Raises:
        InvalidArgumentError: ``READ_ONLY_NOT_A_QUERY``.
    """
    if (db_type or "").lower().strip() == "oracle" and not _is_oracle_query(sql):
        raise InvalidArgumentError(
            "read_only=True solo admite consultas en Oracle (SELECT o WITH)",
            code="READ_ONLY_NOT_A_QUERY",
            params={"db_type": "oracle"},
        )


@contextmanager
def single_statement(connection: Any) -> Iterator[None]:
    """Con psycopg 3, lo que se ejecute dentro va por el protocolo extendido, que rechaza varias sentencias a la vez.

    Se usa el modo *pipeline* y no ``prepare=True``: no deja sentencias preparadas en la conexión, que fallarían tras un
    ``ALTER TABLE`` («cached plan must not change result type») o en un PgBouncer que no las admita. Con libpq anterior a
    la 14, que no lo tiene, y en los demás drivers no hace nada.
    """
    pipeline = getattr(connection, "pipeline", None)
    if not callable(pipeline) or not type(connection).__module__.startswith("psycopg"):
        yield
        return
    from psycopg import Pipeline

    if not Pipeline.is_supported():  # pragma: no cover - libpq < 14
        yield
        return
    with pipeline():
        yield


async def set_multi_statements(connection: Any, enabled: bool) -> None:
    """Activa o desactiva en una conexión de aiomysql las consultas con varias sentencias; en las demás no hace nada.

    aiomysql las activa siempre al conectar, sin opción para evitarlo. ``COM_SET_OPTION`` es la orden del protocolo para
    cambiarlo después: el servidor rechaza entonces el texto entero, sin ejecutar la primera.
    """
    if not type(connection).__module__.startswith("aiomysql"):
        return
    await connection._execute_command(_COM_SET_OPTION, (0 if enabled else 1).to_bytes(2, "little"))
    await connection._read_packet()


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
    "require_query",
    "server_timeout_restore",
    "server_timeout_statements",
    "set_multi_statements",
    "single_statement",
    "validate_max_rows",
]
