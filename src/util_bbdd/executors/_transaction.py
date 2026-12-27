"""Estado de la transacción de una conexión nativa, para no deshacer lo que el usuario tiene pendiente (COR-07).

Lo usan los ejecutores de consultas (``read_only=True``) y el del catálogo (``managers/_catalog_executor.py``).

También decide si una llamada de ``execute_custom_*`` o ``execute_query_*`` cierra la transacción (11.0.0): la cierra
quien la abre (:class:`CallTransaction`).
"""

from __future__ import annotations

import asyncio
import logging
import re

from dataclasses import dataclass
from typing import Any, Final

from .._core.async_cleanup import CLEANUP_TIMEOUT_SECONDS
from .._core.exceptions import DatabaseOperationError
from ..async_utils import maybe_await

logger: logging.Logger = logging.getLogger(__name__)

_SERVER_STATUS_IN_TRANS: Final[int] = 0x0001  # protocolo MySQL/MariaDB: SERVER_STATUS_IN_TRANS
_PG_IN_TRANSACTION: Final[int] = 2  # TransactionStatus.INTRANS de psycopg (3 es una transacción abortada)
#: Solo hay transacción asignada si se ha escrito o bloqueado algo: leer no la asigna. Una fila, o ninguna.
_PG_HAS_WRITTEN: Final[str] = "SELECT 1 WHERE txid_current_if_assigned() IS NOT NULL"

_PG_10: Final[int] = 100000  # primera versión con txid_current_if_assigned()

PENDING_CHANGES_CODE: Final[str] = "READ_ONLY_PENDING_CHANGES"

_MYSQL_DRIVERS: Final[frozenset[str]] = frozenset({"mariadb", "pymysql", "aiomysql"})
_SQLSERVER_DRIVERS: Final[frozenset[str]] = frozenset({"pyodbc", "aioodbc", "pymssql", "mssql_python"})
_SQLITE_DRIVERS: Final[frozenset[str]] = frozenset({"sqlite3", "aiosqlite"})
#: Drivers que saben con certeza si queda algo por confirmar: si dicen que no, se ahorra el ``commit()``.
_EXACT_STATUS_DRIVERS: Final[frozenset[str]] = frozenset({"psycopg", "psycopg2", "oracledb", *_SQLITE_DRIVERS})
#: Drivers que no dan el error de la segunda sentencia de un texto hasta pedir su resultado, o que (MariaDB) no admiten
#: otra orden mientras queden resultados de un ``CALL``.
_MORE_RESULTS_DRIVERS: Final[frozenset[str]] = frozenset({*_MYSQL_DRIVERS, *_SQLSERVER_DRIVERS})

#: Principio de un texto SQL: espacios, comentarios y ``;`` sueltos. ``*+`` impide volver atrás: el
#: ``BEGIN`` de un comentario no cuenta y el coste es lineal.
_LEADING: Final[str] = r"(?:\s|;|--[^\n]*(?:\n|\Z)|/\*(?:[^*]|\*(?!/))*+\*/)*+"
#: En MySQL y MariaDB, ``#`` también empieza un comentario; en SQL Server, el nombre de un objeto temporal.
_LEADING_MYSQL: Final[str] = _LEADING.replace("--", r"(?:--|\#)")
_OPENS: Final[str] = r"START\s+TRANSACTION|SAVEPOINT|SET\s+TRANSACTION|XA"


def _opening(begin: str, leading: str = _LEADING) -> re.Pattern[str]:
    return re.compile(rf"{leading}(?:{_OPENS}{begin})\b", re.IGNORECASE)


#: ``BEGIN … END`` es un bloque en Oracle, y ``BEGIN NOT ATOMIC``, en MariaDB: no abren transacción.
_OPENING_DEFAULT: Final[re.Pattern[str]] = _opening("|BEGIN")
_OPENING_MYSQL: Final[re.Pattern[str]] = _opening(r"|BEGIN(?!\s+NOT\b)", _LEADING_MYSQL)
_OPENING_ORACLE: Final[re.Pattern[str]] = _opening("")
#: Palabras de una sentencia que puede escribir. Solo decide un aviso y si se leen los demás resultados.
_MAY_WRITE: Final[re.Pattern[str]] = re.compile(
    r"\b(?:INSERT|UPDATE|DELETE|MERGE|INTO|CREATE|ALTER|DROP|TRUNCATE|EXEC|EXECUTE|CALL|GRANT|REVOKE|DENY"
    r"|ENABLE|DISABLE)\b",
    re.IGNORECASE,
)

#: Texto de SQL Server que puede cambiar cuántas transacciones hay abiertas (``@@TRANCOUNT``). Solo decide si se pregunta.
_CHANGES_LEVEL: Final[re.Pattern[str]] = re.compile(
    r"\b(?:TRAN(?:SACTION)?|COMMIT|ROLLBACK|IMPLICIT_TRANSACTIONS)\b", re.IGNORECASE
)
#: Transacciones abiertas en la sesión: 1 es la del driver; más, las que el texto ha dejado sin terminar.
_LEVEL_SQL: Final[str] = "SELECT @@TRANCOUNT"
#: pymssql abre la suya con ``BEGIN TRAN``: con ``IMPLICIT_TRANSACTIONS`` serían dos, y no guardaría nada más en la sesión.
_LEVEL_SQL_PYMSSQL: Final[str] = f"SET IMPLICIT_TRANSACTIONS OFF; {_LEVEL_SQL}"

#: Principio de un lote de SQL Server que no es la llamada a un procedimiento sin ``EXEC`` (``dbo.guardar 5``).
_SQLSERVER_STATEMENT: Final[re.Pattern[str]] = re.compile(
    rf"{_LEADING}(?:\(|\Z|(?:SELECT|WITH|SET|DECLARE|IF|WHILE|BEGIN|PRINT|USE|WAITFOR|SAVE|COMMIT|ROLLBACK)\b)",
    re.IGNORECASE,
)

#: MySQL y MariaDB: sentencia que se puede repetir sin escribir dos veces. Un ``WITH`` también puede ir delante de un DML.
_MYSQL_READ: Final[re.Pattern[str]] = re.compile(
    rf"{_LEADING_MYSQL}(?:\(|(?:SELECT|SHOW|DESC|DESCRIBE|EXPLAIN|VALUES)\b"
    r"|WITH\b(?!.*\)\s*(?:INSERT|UPDATE|DELETE|REPLACE)\b))",
    re.IGNORECASE | re.DOTALL,
)
#: Escritura que no confirma por su cuenta: un ``CALL`` o un bloque pueden llevar un ``COMMIT`` dentro.
_MYSQL_DML: Final[re.Pattern[str]] = re.compile(rf"{_LEADING_MYSQL}(?:INSERT|REPLACE|UPDATE|DELETE)\b", re.IGNORECASE)


async def close_async_cursor(connection: Any, cursor: Any) -> None:
    """Cierra ``cursor``. Con aioodbc espera a que pare la consulta interrumpida: sin red podría no acabar, y se deja a los 10 s."""
    limit = CLEANUP_TIMEOUT_SECONDS if driver_root(connection) == "aioodbc" else None
    try:
        await asyncio.wait_for(maybe_await(cursor.close()), limit)
    except TimeoutError:
        if limit is None:
            raise
        logger.debug("El cursor de aioodbc sigue ocupado; no se espera más a cerrarlo")


def is_sqlserver(connection: Any) -> bool:
    """Si el driver de ``connection`` es de SQL Server."""
    return driver_root(connection) in _SQLSERVER_DRIVERS


def level_sql(root: str) -> str:
    """Consulta de las transacciones abiertas en SQL Server; se lee con :func:`read_level`."""
    return _LEVEL_SQL_PYMSSQL if root == "pymssql" else _LEVEL_SQL


def read_level(row: Any) -> int:
    """Nivel que da la fila de :func:`level_sql`.

    Sin una fila con un número, 1 (se confirma como siempre): con ``SET NOEXEC``, ``PARSEONLY``, ``FMTONLY`` o
    ``SHOWPLAN_XML`` activos en la sesión, el servidor no ejecuta la consulta.
    """
    return row[0] if row and isinstance(row[0], int) else 1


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


def opens_transaction(root: str, sql: str) -> bool:
    """Si ``sql`` empieza abriendo una transacción (``BEGIN``, ``SAVEPOINT``…), que entonces es del usuario.

    En SQL Server, nunca: su driver ya tiene una abierta, y ``BEGIN TRAN`` solo sube el nivel dentro de ella. Si el texto
    la deja sin terminar se sabe después de ejecutarlo (``CallTransaction.asks_level``).

    Args:
        root: Driver (:func:`driver_root`): ``BEGIN`` no significa lo mismo en todos los motores.
        sql: Texto que se va a ejecutar.
    """
    if root in _SQLSERVER_DRIVERS:
        return False
    if root == "oracledb":
        pattern = _OPENING_ORACLE
    else:
        pattern = _OPENING_MYSQL if root in _MYSQL_DRIVERS else _OPENING_DEFAULT
    return pattern.match(sql) is not None


def _may_write(root: str, sql: str) -> bool:
    if _MAY_WRITE.search(sql) is not None:
        return True
    return root in _SQLSERVER_DRIVERS and _SQLSERVER_STATEMENT.match(sql) is None


def _autocommit(connection: Any) -> bool:
    """Si consta que la conexión confirma cada sentencia (drivers que no informan de la transacción)."""
    if any(getattr(connection, name, None) is True for name in ("autocommit", "autocommit_state")):
        return True
    jconn = getattr(connection, "jconn", None)  # jaydebeapi (HSQLDB)
    return jconn is not None and bool(jconn.getAutoCommit())


@dataclass(slots=True)
class CallTransaction:
    """Qué hace una llamada con la transacción (11.0.0): la cierra quien la abre.

    * Sin transacción abierta, la llamada confirma si va bien, también una lectura: si no, en PostgreSQL y MariaDB la
      transacción seguiría abierta y la escritura siguiente parecería del usuario. Si falla, la deshace.
    * Con una abierta, o si la sentencia la abre, es del usuario y no se toca. Con pool nadie puede continuarla: si el
      texto escribe y no la termina, los cambios se pierden al devolver la conexión, y se avisa. El pool de SQLite tiene
      una sola conexión: ahí sí sigue abierta en la llamada siguiente.
    * Si el driver no lo dice (SQL Server), con pool la conexión es solo de esta llamada y se cierra. Sin pool podría
      tener cambios del usuario: no se confirma, y ``unconfirmed`` pide un aviso.
    * asyncpg, SQLite sin ``isolation_level`` y las conexiones con autocommit confirman solas.

    Attributes:
        owned: La llamada tiene que confirmar o deshacer. ``False`` cuando ya lo ha hecho.
        unconfirmed: Nadie va a confirmar lo que escriba la sentencia, salvo que su propio texto lo haga.
        opened: La sentencia abre una transacción.
        committing: Se está confirmando: un error ahora es del ``commit()``, y si al terminar sigue ``owned``, ha fallado.
        root: Driver de la conexión.
        may_write: La sentencia puede escribir.
        asks_level: SQL Server: antes de confirmar hay que leer el nivel (:func:`level_sql`), porque el texto lleva ``BEGIN TRAN``,
            ``COMMIT`` o ``ROLLBACK``.
        cursor_closed: El cursor de la sentencia ya se ha cerrado para confirmar.
    """

    owned: bool = False
    unconfirmed: bool = False
    opened: bool = False
    committing: bool = False
    root: str = ""
    may_write: bool = False
    asks_level: bool = False
    cursor_closed: bool = False

    @classmethod
    def start(cls, connection: Any, sql: str, *, pooled: bool) -> CallTransaction:
        """Lo decide antes de ejecutar ``sql``; ``pooled``: la conexión es de un pool."""
        root = driver_root(connection)
        call = cls(root=root, may_write=_may_write(root, sql))
        if opens_transaction(root, sql):
            call.opened = True
            call.unconfirmed = pooled and root not in _SQLITE_DRIVERS
            return call
        if root == "asyncpg" or (root in _SQLITE_DRIVERS and getattr(connection, "isolation_level", None) is None):
            return call
        status = in_transaction(connection)
        if status is not None:
            call.owned = not status
        elif hasattr(connection, "commit") and not _autocommit(connection):
            call.owned = pooled
            call.unconfirmed = not pooled and call.may_write
            call.asks_level = pooled and root in _SQLSERVER_DRIVERS and _CHANGES_LEVEL.search(sql) is not None
        return call

    def pending(self, connection: Any) -> bool:
        """Si hay que llamar a ``commit()``; ``False`` solo si el driver asegura que no queda nada."""
        return self.owned and not (self.root in _EXACT_STATUS_DRIVERS and in_transaction(connection) is False)

    def loses_changes(self, connection: Any) -> bool:
        """Si, ya ejecutada la sentencia, hay que avisar de que sus cambios quedan sin confirmar.

        Una función puede escribir desde un ``SELECT``: psycopg permite saberlo; con los demás se avisa siempre que la
        transacción que abrió el texto siga abierta.
        """
        if not self.unconfirmed or in_transaction(connection) is False:
            return False
        if self.may_write or self.root not in ("psycopg", "psycopg2"):
            return True
        return has_pending_changes(connection)

    def undo_to_repeat(self, connection: Any, sql: str) -> bool:
        """MariaDB: prepara ``connection`` para ejecutar ``sql`` otra vez; ``False`` si escribiría dos veces.

        Una lectura se repite siempre. Una escritura, solo si la llamada puede deshacer la primera: no en una transacción del
        usuario, con autocommit ni en tablas sin transacciones (MyISAM). De estas avisa el servidor tras el ``rollback()``
        si iban con otras. Una función que escribe desde un ``SELECT`` no se detecta.
        """
        if _MYSQL_READ.match(sql) is not None:
            if self.owned:
                connection.rollback()
            return True
        if not self.owned or _MYSQL_DML.match(sql) is None or in_transaction(connection) is not True:
            return False
        connection.rollback()
        return not getattr(connection, "warnings", 0)

    def has_more_results(self, cursor: Any) -> bool:
        """Si antes de confirmar hay que recorrer los demás resultados, dentro del plazo, por si uno trae un error.

        Una lectura con filas no: habría que traer del servidor las que no se han pedido.
        """
        return self.owned and self.root in _MORE_RESULTS_DRIVERS and (self.may_write or cursor.description is None)
