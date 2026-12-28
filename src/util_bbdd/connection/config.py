"""Clases de configuracion tipadas para conexiones y pools por motor.

Todas siguen el mismo contrato (por eso sus métodos no repiten docstring):

- ``from_params(params)``: valida el ``conn_params`` del usuario y crea la configuración; lanza ``ValueError`` si
  falta un parámetro obligatorio o alguno tiene un valor no válido. Las de SQL Server reciben además ``driver``
  (``pyodbc``/``pymssql``; por defecto ``conn_params["sql_server_driver"]`` o ``pymssql``).
- ``to_driver_kwargs()``: argumentos de conexión con los nombres que espera el driver del motor.
"""

from __future__ import annotations

import re

from dataclasses import dataclass, field
from typing import Any, ClassVar

from util_bbdd._core.exceptions import InvalidArgumentError

from ._tls import TlsMode, parse_tls_mode, reject_unused_tls_files
from .close import DEFAULT_CLOSE_TIMEOUT_SECONDS, parse_close_timeout
from .sqlserver._odbc_driver import FALLBACK_ODBC_DRIVER, resolve_odbc_driver


def _or_default(params: dict[str, Any], key: str, default: Any) -> Any:
    """``params[key]``, o ``default`` si falta, es ``None`` o es texto en blanco (como en ``ConnectionSpec``)."""
    value: Any = params.get(key)
    return default if value is None or (isinstance(value, str) and not value.strip()) else value


def _password(params: dict[str, Any], db_type: str) -> str:
    """``password`` tal cual, sin los saltos de línea finales de un fichero de secretos (10.2.0, CON-12).

    Los espacios son parte de la contraseña: quitarlos daba un «contraseña incorrecta» sin explicación.
    """
    _require_str(params, "password", db_type)
    return str(params["password"]).rstrip("\r\n")


def _require_str(params: dict[str, Any], key: str, db_type: str) -> str:
    value: Any = params.get(key)
    if value is None or str(value).strip() == "":
        raise InvalidArgumentError(
            f"Parametro requerido faltante para {db_type}: {key}",
            code="CONNECTION_PARAM_MISSING",
            params={"db_type": db_type, "param": key},
        )
    return str(value).strip()


def _opt_str(params: dict[str, Any], key: str) -> str | None:
    if key not in params or params.get(key) is None:
        return None
    value: str = str(params.get(key)).strip()
    return value if value != "" else None


def _to_int(value: Any, key: str, db_type: str, min_value: int | None = None) -> int:
    try:
        parsed: int = int(value)
    except (TypeError, ValueError) as exc:
        raise InvalidArgumentError(
            f"Parametro invalido para {db_type}: {key} debe ser entero",
            code="CONNECTION_PARAM_NOT_INTEGER",
            params={"db_type": db_type, "param": key},
        ) from exc
    if min_value is not None and parsed < min_value:
        raise InvalidArgumentError(
            f"Parametro invalido para {db_type}: {key} debe ser >= {min_value}",
            code="CONNECTION_PARAM_BELOW_MINIMUM",
            params={"db_type": db_type, "param": key, "min": min_value},
        )
    return parsed


def _to_float(value: Any, key: str, db_type: str, min_value: float | None = None) -> float:
    try:
        parsed: float = float(value)
    except (TypeError, ValueError) as exc:
        raise InvalidArgumentError(
            f"Parametro invalido para {db_type}: {key} debe ser numerico",
            code="CONNECTION_PARAM_NOT_NUMERIC",
            params={"db_type": db_type, "param": key},
        ) from exc
    if min_value is not None and parsed < min_value:
        raise InvalidArgumentError(
            f"Parametro invalido para {db_type}: {key} debe ser >= {min_value}",
            code="CONNECTION_PARAM_BELOW_MINIMUM",
            params={"db_type": db_type, "param": key, "min": min_value},
        )
    return parsed


def _to_bool(value: Any, key: str, db_type: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value != 0
    if isinstance(value, str):
        normalized: str = value.strip().lower()
        if normalized in {"1", "true", "yes", "y", "on"}:
            return True
        if normalized in {"0", "false", "no", "n", "off", ""}:
            return False
    raise InvalidArgumentError(
        f"Parametro invalido para {db_type}: {key} debe ser booleano",
        code="CONNECTION_PARAM_NOT_BOOLEAN",
        params={"db_type": db_type, "param": key},
    )


def _opt_int(params: dict[str, Any], key: str, db_type: str, default: int, min_value: int = 0) -> int:
    """Entero ``>= min_value`` de ``params[key]`` (``default`` si no tiene valor)."""
    return _to_int(_or_default(params, key, default), key, db_type, min_value=min_value)


#: Valores por defecto del pool del ``Engine`` de SQLAlchemy (``factory/_pool_policy.py``) que se declaran en las
#: configs de pool de los motores sin ese parámetro en su pool nativo (8.0.0): así se aceptan y se validan.
ENGINE_MAX_OVERFLOW: int = 10
ENGINE_POOL_TIMEOUT: int = 30
ENGINE_POOL_RECYCLE: int = 3600


def _close_timeout(params: dict[str, Any]) -> float | None:
    """``close_timeout`` del pool: segundos de espera al cerrar; ``<= 0`` lo desactiva y un valor inválido vale 10."""
    return parse_close_timeout(params.get("close_timeout", DEFAULT_CLOSE_TIMEOUT_SECONDS))


#: Estrategias de lectura del catálogo de MariaDB/MySQL (``catalog_charset_mode``). ``auto``: diagnóstico de charset
#: (8 consultas, una vez por ejecutor) y estrategia según el resultado; ``native``: sin ``CONVERT``; ``convert``: siempre
#: ``CONVERT(CAST(... AS BINARY) USING utf8mb4)``. ``native`` y ``convert`` no diagnostican.
CATALOG_CHARSET_MODES: frozenset[str] = frozenset({"auto", "native", "convert"})


def _catalog_charset_mode(params: dict[str, Any], db_type: str) -> str:
    mode: str = (_opt_str(params, "catalog_charset_mode") or "auto").lower()
    if mode not in CATALOG_CHARSET_MODES:
        raise InvalidArgumentError(
            f"Parametro invalido para {db_type}: catalog_charset_mode debe ser 'auto', 'native' o 'convert'; "
            f"recibido '{mode}'",
            code="CONNECTION_PARAM_INVALID",
            params={
                "db_type": db_type,
                "param": "catalog_charset_mode",
                "value": str(mode),
                "supported": ["auto", "native", "convert"],
            },
        )
    return mode


def _single_statement(sql: str, param: str, db_type: str) -> str:
    """Rechaza ``sql`` si tiene más de una sentencia: MariaDB ejecuta ``init_command`` como una sola.

    Un ``;`` cuenta si está fuera de comillas (simples, dobles o acento grave; con ``\\`` como escape en las dos
    primeras) y le sigue algo
    distinto de espacios o más ``;`` (``"SET NAMES utf8mb4;"`` es válido). Comprobado con Connector/Python 1.1.14 y
    MariaDB 11.4: ``"SET a = 1; SET b = 2"`` falla con un error de sintaxis que no nombra el parámetro.
    """
    quote: str | None = None
    escaped: bool = False
    for i, char in enumerate(sql):
        if quote is not None:
            if escaped:
                escaped = False
            elif char == "\\" and quote != "`":
                escaped = True
            elif char == quote:
                quote = None
        elif char in "'\"`":
            quote = char
        elif char == ";" and sql[i + 1 :].strip(" \t\r\n;"):
            raise InvalidArgumentError(
                f"Parametro invalido para {db_type}: {param} admite una sola sentencia; para varias variables use un "
                f"solo SET separado por comas (p. ej. 'SET SESSION character_set_server = utf8mb4, NAMES utf8mb4'); "
                f"recibido '{sql}'",
                code="CONNECTION_INIT_COMMAND_MULTIPLE_STATEMENTS",
                params={"db_type": db_type, "param": param},
            )
    return sql


def _session_timeouts(db_type: str, query_timeout: int, lock_timeout: int) -> tuple[str, ...]:
    """Asignaciones ``SESSION …`` de ``query_timeout`` y ``lock_timeout`` (segundos; 0 = no se fija) (8.1.0, B6).

    Solo enteros ya validados (``_opt_int``): nunca texto de ``conn_params``. MariaDB corta cualquier sentencia con
    ``max_statement_time`` (segundos); MySQL solo los ``SELECT`` (también ``FOR UPDATE``, no las escrituras) con
    ``max_execution_time`` (milisegundos). ``lock_timeout`` fija la espera por bloqueos de metadatos
    (``lock_wait_timeout``) y de filas de InnoDB (``innodb_lock_wait_timeout``); los dos agotados dan el error 1205.
    Comprobado en el banco con MySQL 8.4 y MariaDB 11.4 (errores 3024 y 1969).
    """
    assignments: list[str] = []
    if query_timeout:
        if db_type == "mysql":
            assignments.append(f"SESSION max_execution_time = {query_timeout * 1000}")
        else:
            assignments.append(f"SESSION max_statement_time = {query_timeout}")
    if lock_timeout:
        assignments.append(f"SESSION lock_wait_timeout = {lock_timeout}")
        assignments.append(f"SESSION innodb_lock_wait_timeout = {lock_timeout}")
    return tuple(assignments)


@dataclass(frozen=True)
class MariaDBConnectionConfig:
    """Parámetros de conexión MariaDB para ``mariadb.connect`` / ``ConnectionPool`` y aiomysql (lista blanca).

    ``to_driver_kwargs`` envía siempre ``local_infile=False`` (9.3.0): MariaDB Connector/Python lo deja activo por
    defecto, y con él un servidor hostil (o un atacante en la red, sin TLS) puede llevarse otro fichero del cliente
    cuando se ejecuta un ``LOAD DATA LOCAL INFILE``. ``local_infile`` y ``client_flag`` no se aceptan en
    ``conn_params``.
    """

    host: str
    user: str
    password: str = field(repr=False)  # fuera de repr: tracebacks, depuradores, Sentry
    database: str
    port: int = 3306
    unix_socket: str | None = None
    autocommit: bool = False
    connect_timeout: int = 10
    read_timeout: int = 30
    write_timeout: int = 60
    charset: str = "utf8mb4"
    init_command: str = "SET NAMES utf8mb4"
    #: Segundos máximos de cada sentencia (``max_statement_time``; también corta escrituras); 0 = sin límite (8.1.0).
    query_timeout: int = 0
    #: Segundos máximos de espera por un bloqueo de filas o de metadatos; 0 = sin límite (8.1.0).
    lock_timeout: int = 0
    #: TLS (8.0.0): ``disable`` | ``require`` | ``verify-ca`` | ``verify-full`` (este, solo con el driver async:
    #: Connector/Python sync no comprueba el nombre del host) y los ficheros PEM de CA, certificado y clave.
    tls_mode: TlsMode = "disable"
    tls_ca: str | None = None
    tls_cert: str | None = None
    tls_key: str | None = None
    #: Estrategia de lectura del catálogo (``auto`` | ``native`` | ``convert``); no se envía al driver.
    catalog_charset_mode: str = "auto"

    #: Modos TLS que admite MariaDB (``verify-full`` solo con aiomysql).
    TLS_MODES: ClassVar[tuple[TlsMode, ...]] = ("disable", "require", "verify-ca", "verify-full")

    @classmethod
    def from_params(cls, params: dict[str, Any]) -> MariaDBConnectionConfig:
        db_type: str = "mariadb"
        reject_unused_tls_files(db_type, params)
        charset = _opt_str(params, "charset") or "utf8mb4"
        # El charset llega al driver y al SET NAMES por defecto: solo nombres de charset (letras, dígitos, _).
        if not re.fullmatch(r"\w+", charset, re.ASCII):  # ASCII: sin él, \w admite letras Unicode
            raise InvalidArgumentError(
                f"Parametro invalido para {db_type}: charset '{charset}' no es un nombre de charset",
                code="CONNECTION_PARAM_INVALID",
                params={"db_type": db_type, "param": "charset", "value": str(charset)},
            )
        # MariaDB Connector/Python (sync) solo admite sesiones utf8mb4 ("Character set 'latin1' is not supported"):
        # el SET NAMES por defecto es siempre utf8mb4. ``charset`` lo usa aiomysql (async).
        init_command = _single_statement(
            _opt_str(params, "init_command") or "SET NAMES utf8mb4", "init_command", db_type
        )
        query_timeout = _opt_int(params, "query_timeout", db_type, 0)
        lock_timeout = _opt_int(params, "lock_timeout", db_type, 0)
        if (query_timeout or lock_timeout) and init_command != cls.init_command:
            # Los tiempos van en el init_command que compone la librería: no se mezclan con SQL propio (D-P9).
            raise InvalidArgumentError(
                f"Parametro invalido para {db_type}: init_command propio no se combina con query_timeout ni "
                f"lock_timeout; quite init_command o ponga los tiempos en su propio SET",
                code="CONNECTION_INIT_COMMAND_CONFLICT",
                params={"db_type": db_type, "param": "init_command"},
            )
        return cls(
            host=_require_str(params, "host", db_type),
            user=_require_str(params, "user", db_type),
            password=_password(params, db_type),
            database=_require_str(params, "database", db_type),
            port=_to_int(_or_default(params, "port", 3306), "port", db_type, min_value=1),
            unix_socket=_opt_str(params, "unix_socket"),
            autocommit=_to_bool(_or_default(params, "autocommit", False), "autocommit", db_type),
            connect_timeout=_to_int(
                _or_default(params, "connect_timeout", 10), "connect_timeout", db_type, min_value=0
            ),
            read_timeout=_to_int(_or_default(params, "read_timeout", 30), "read_timeout", db_type, min_value=0),
            write_timeout=_to_int(_or_default(params, "write_timeout", 60), "write_timeout", db_type, min_value=0),
            charset=charset,
            init_command=init_command,
            query_timeout=query_timeout,
            lock_timeout=lock_timeout,
            tls_mode=parse_tls_mode(params, db_type, "disable", cls.TLS_MODES),
            tls_ca=_opt_str(params, "tls_ca"),
            tls_cert=_opt_str(params, "tls_cert"),
            tls_key=_opt_str(params, "tls_key"),
            catalog_charset_mode=_catalog_charset_mode(params, db_type),
        )

    @property
    def session_init_command(self) -> str:
        """``init_command`` del conector sync: el SET NAMES por defecto (o el propio) más ``query_timeout`` y
        ``lock_timeout`` en el mismo ``SET`` (una sola sentencia, como exige ``_single_statement``)."""
        timeouts = _session_timeouts("mariadb", self.query_timeout, self.lock_timeout)
        return ", ".join((self.init_command, *timeouts)) if timeouts else self.init_command

    def _tls_kwargs(self) -> dict[str, Any]:
        """``tls_mode`` en el formato de MariaDB Connector/Python (``{}`` sin TLS).

        Comprobado con Connector/Python 1.1.14 (Connector/C 3.4.7) y MariaDB 11.4: hace falta ``ssl=True`` para cifrar
        y ``ssl_ca`` sin ``ssl_verify_cert=True`` no exige la CA. ``require`` pide ``ssl_verify_cert=False``;
        ``verify-ca`` ``True``; ``verify-full`` añade ``ssl_verify_identity=True``, que solo cumple el camino async
        (aiomysql): el sync lo rechaza (``CONNECTION_TLS_MODE_UNSUPPORTED``). Con ``verify-ca`` y CA, aiomysql comprueba
        además el nombre del host, como en 7.x.
        """
        if self.tls_mode == "disable":
            return {}
        files: dict[str, str] = {
            key: value
            for key, value in (("ssl_ca", self.tls_ca), ("ssl_cert", self.tls_cert), ("ssl_key", self.tls_key))
            if value
        }
        payload: dict[str, Any] = {"ssl": True, **files, "ssl_verify_cert": self.tls_mode != "require"}
        if self.tls_mode == "verify-full":
            payload["ssl_verify_identity"] = True
        return payload

    def to_driver_kwargs(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "host": self.host,
            "user": self.user,
            "password": self.password,
            "database": self.database,
            "port": self.port,
            "autocommit": self.autocommit,
            "connect_timeout": self.connect_timeout,
            "read_timeout": self.read_timeout,
            "write_timeout": self.write_timeout,
            # Para aiomysql (async); mariadb.connect/ConnectionPool no lo admiten y lo quitan MariaDBConnection y PoolConnection
            "charset": self.charset,
            # SET NAMES utf8mb4 por defecto (SQL de conn_params: frontera de confianza) más los tiempos (8.1.0)
            "init_command": self.session_init_command,
            # Connector/Python anuncia CLIENT_LOCAL_FILES por defecto: se apaga siempre (security-review de B-5, S-1)
            "local_infile": False,
        }
        if self.unix_socket:
            payload["unix_socket"] = self.unix_socket
        payload.update(self._tls_kwargs())
        return payload


@dataclass(frozen=True)
class MariaDBPoolConfig:
    connection: MariaDBConnectionConfig
    pool_size: int = 5
    #: Del pool del ``Engine`` de SQLAlchemy (carga y volcado en paralelo); ``mariadb.ConnectionPool`` no los usa
    #: (8.0.0). ``pool_timeout`` acota también la espera del pool async (aiomysql) desde el hotfix B2.
    max_overflow: int = ENGINE_MAX_OVERFLOW
    pool_timeout: int = ENGINE_POOL_TIMEOUT
    #: Segundos tras los que el pool async (aiomysql) y el del ``Engine`` reciclan una conexión. ``mariadb.ConnectionPool``
    #: no tiene este parámetro (valida las conexiones él mismo): no va en ``to_driver_kwargs``.
    pool_recycle: int = 3600
    #: Segundos de espera al cerrar el pool (``None``: sin límite). No se envía al driver.
    close_timeout: float | None = DEFAULT_CLOSE_TIMEOUT_SECONDS

    @classmethod
    def from_params(cls, params: dict[str, Any]) -> MariaDBPoolConfig:
        db_type: str = "mariadb"
        connection = MariaDBConnectionConfig.from_params(params)
        return cls(
            connection=connection,
            pool_size=_to_int(_or_default(params, "pool_size", 5), "pool_size", db_type, min_value=1),
            max_overflow=_opt_int(params, "max_overflow", db_type, ENGINE_MAX_OVERFLOW),
            pool_timeout=_opt_int(params, "pool_timeout", db_type, ENGINE_POOL_TIMEOUT),
            pool_recycle=_to_int(_or_default(params, "pool_recycle", 3600), "pool_recycle", db_type, min_value=-1),
            close_timeout=_close_timeout(params),
        )

    def to_driver_kwargs(self) -> dict[str, Any]:
        payload: dict[str, Any] = self.connection.to_driver_kwargs()
        payload["pool_size"] = self.pool_size
        return payload


@dataclass(frozen=True)
class MySQLConnectionConfig:
    """Parámetros de conexión MySQL para ``pymysql.connect`` (lista blanca).

    ``local_infile`` y ``client_flag`` (p. ej. ``MULTI_STATEMENTS``) no se aceptan: PyMySQL los deja desactivados
    por defecto y ``to_driver_kwargs`` no los reenvía aunque lleguen en ``conn_params``.
    """

    host: str
    user: str
    password: str = field(repr=False)  # fuera de repr: tracebacks, depuradores, Sentry
    database: str
    port: int = 3306
    unix_socket: str | None = None
    autocommit: bool = False
    connect_timeout: int = 10
    read_timeout: int = 30
    write_timeout: int = 60
    charset: str | None = None
    #: Segundos máximos de un ``SELECT`` (``max_execution_time``: MySQL no corta escrituras); 0 = sin límite (8.1.0).
    query_timeout: int = 0
    #: Segundos máximos de espera por un bloqueo de filas o de metadatos; 0 = sin límite (8.1.0).
    lock_timeout: int = 0
    #: TLS (8.0.0) y los ficheros PEM. ``prefer`` (por defecto) es el modo PREFERRED de PyMySQL 2.x: TLS sin validar
    #: si el servidor lo ofrece (aiomysql no lo negocia: sin TLS); ``disable`` lo apaga (``ssl_disabled``).
    #: ``verify-full`` exige ``tls_ca`` (sin CA, PyMySQL no comprueba el nombre del host).
    tls_mode: TlsMode = "prefer"
    tls_ca: str | None = None
    tls_cert: str | None = None
    tls_key: str | None = None
    #: Estrategia de lectura del catálogo (``auto`` | ``native`` | ``convert``); no se envía al driver.
    catalog_charset_mode: str = "auto"

    #: Modos TLS que admite MySQL.
    TLS_MODES: ClassVar[tuple[TlsMode, ...]] = ("disable", "prefer", "require", "verify-ca", "verify-full")

    @classmethod
    def from_params(cls, params: dict[str, Any]) -> MySQLConnectionConfig:
        db_type: str = "mysql"
        reject_unused_tls_files(db_type, params)
        return cls(
            host=_require_str(params, "host", db_type),
            user=_require_str(params, "user", db_type),
            password=_password(params, db_type),
            database=_require_str(params, "database", db_type),
            port=_to_int(_or_default(params, "port", 3306), "port", db_type, min_value=1),
            unix_socket=_opt_str(params, "unix_socket"),
            autocommit=_to_bool(_or_default(params, "autocommit", False), "autocommit", db_type),
            connect_timeout=_to_int(
                _or_default(params, "connect_timeout", 10), "connect_timeout", db_type, min_value=0
            ),
            read_timeout=_to_int(_or_default(params, "read_timeout", 30), "read_timeout", db_type, min_value=0),
            write_timeout=_to_int(_or_default(params, "write_timeout", 60), "write_timeout", db_type, min_value=0),
            charset=_opt_str(params, "charset"),
            query_timeout=_opt_int(params, "query_timeout", db_type, 0),
            lock_timeout=_opt_int(params, "lock_timeout", db_type, 0),
            tls_mode=parse_tls_mode(params, db_type, "prefer", cls.TLS_MODES),
            tls_ca=_opt_str(params, "tls_ca"),
            tls_cert=_opt_str(params, "tls_cert"),
            tls_key=_opt_str(params, "tls_key"),
            catalog_charset_mode=_catalog_charset_mode(params, db_type),
        )

    def to_driver_kwargs(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "host": self.host,
            "user": self.user,
            "password": self.password,
            "database": self.database,
            "port": self.port,
            "autocommit": self.autocommit,
            "connect_timeout": self.connect_timeout,
            "read_timeout": self.read_timeout,
            "write_timeout": self.write_timeout,
        }
        optional: dict[str, Any] = {"unix_socket": self.unix_socket, "charset": self.charset}
        # Único init_command de MySQL: lo compone la librería con los tiempos (8.1.0); no se acepta uno propio.
        if timeouts := _session_timeouts("mysql", self.query_timeout, self.lock_timeout):
            optional["init_command"] = f"SET {', '.join(timeouts)}"
        if self.tls_mode == "disable":
            optional["ssl_disabled"] = True  # sin esto PyMySQL 2.x negocia TLS (PREFERRED)
        elif self.tls_mode != "prefer":
            # Claves de PyMySQL; ``pop_mysql_ssl_options`` las agrupa en su dict ``ssl`` (y aiomysql en un SSLContext).
            optional.update(
                {
                    "ssl_ca": self.tls_ca,
                    "ssl_cert": self.tls_cert,
                    "ssl_key": self.tls_key,
                    "ssl_verify_cert": self.tls_mode != "require",
                    "ssl_verify_identity": self.tls_mode == "verify-full",
                }
            )
        payload.update({key: value for key, value in optional.items() if value is not None})
        return payload


@dataclass(frozen=True)
class MySQLPoolConfig:
    """Pool MySQL: ``QueuePool`` de SQLAlchemy sobre ``pymysql.connect`` (PyMySQL no tiene pool nativo)."""

    connection: MySQLConnectionConfig
    pool_size: int = 5
    max_overflow: int = 10
    pool_timeout: int = 30
    pool_recycle: int = 3600
    #: Segundos de espera al cerrar el pool (``None``: sin límite). No se envía al driver.
    close_timeout: float | None = DEFAULT_CLOSE_TIMEOUT_SECONDS

    @classmethod
    def from_params(cls, params: dict[str, Any]) -> MySQLPoolConfig:
        db_type: str = "mysql"
        return cls(
            connection=MySQLConnectionConfig.from_params(params),
            pool_size=_to_int(_or_default(params, "pool_size", 5), "pool_size", db_type, min_value=1),
            max_overflow=_to_int(_or_default(params, "max_overflow", 10), "max_overflow", db_type, min_value=0),
            pool_timeout=_to_int(_or_default(params, "pool_timeout", 30), "pool_timeout", db_type, min_value=0),
            pool_recycle=_to_int(_or_default(params, "pool_recycle", 3600), "pool_recycle", db_type, min_value=-1),
            close_timeout=_close_timeout(params),
        )

    def to_driver_kwargs(self) -> dict[str, Any]:
        payload: dict[str, Any] = self.connection.to_driver_kwargs()
        payload["pool_size"] = self.pool_size
        payload["max_overflow"] = self.max_overflow
        payload["pool_timeout"] = self.pool_timeout
        payload["pool_recycle"] = self.pool_recycle
        return payload


@dataclass(frozen=True)
class PostgreSQLConnectionConfig:
    host: str
    user: str
    password: str = field(repr=False)  # fuera de repr: tracebacks, depuradores, Sentry
    database: str
    port: int = 5432
    #: ``search_path`` de la sesión (``options=-c search_path=...``). Por defecto ``public`` en todos los caminos.
    schema: str | None = "public"
    #: TLS (8.0.0): los cinco modos (``sslmode`` de libpq) y los ficheros PEM (``sslrootcert``/``sslcert``/``sslkey``).
    tls_mode: TlsMode = "prefer"
    tls_ca: str | None = None
    tls_cert: str | None = None
    tls_key: str | None = None
    connect_timeout: int = 10
    #: Segundos máximos de una sentencia (``statement_timeout`` de la sesión); 0 = sin límite (8.0.0).
    query_timeout: int = 0
    #: Segundos máximos de espera por un bloqueo (``lock_timeout`` de la sesión); 0 = sin límite (8.0.0).
    lock_timeout: int = 0
    application_name: str | None = None
    keepalives: bool = True

    #: Modos TLS que admite PostgreSQL.
    TLS_MODES: ClassVar[tuple[TlsMode, ...]] = ("disable", "prefer", "require", "verify-ca", "verify-full")

    @classmethod
    def from_params(cls, params: dict[str, Any]) -> PostgreSQLConnectionConfig:
        db_type: str = "postgresql"
        reject_unused_tls_files(db_type, params)
        schema: str | None = _opt_str(params, "schema") or "public"
        # schema va a ``options=-c search_path=<schema>``, que libpq separa por espacios: un valor con espacios
        # añadiría otros ``-c``. Solo nombres sin comillas (letras, dígitos, _ y $), separados por comas.
        if schema is not None and not re.fullmatch(r"[A-Za-z0-9_$]+(,[A-Za-z0-9_$]+)*", schema):
            raise InvalidArgumentError(
                f"Parametro invalido para {db_type}: schema '{schema}' (solo letras, dígitos, _ y $, separados por comas)",
                code="CONNECTION_PARAM_INVALID",
                params={"db_type": db_type, "param": "schema", "value": str(schema)},
            )
        return cls(
            host=_require_str(params, "host", db_type),
            user=_require_str(params, "user", db_type),
            password=_password(params, db_type),
            database=_require_str(params, "database", db_type),
            port=_to_int(_or_default(params, "port", 5432), "port", db_type, min_value=1),
            schema=schema,
            tls_mode=parse_tls_mode(params, db_type, "prefer", cls.TLS_MODES),
            tls_ca=_opt_str(params, "tls_ca"),
            tls_cert=_opt_str(params, "tls_cert"),
            tls_key=_opt_str(params, "tls_key"),
            connect_timeout=_to_int(
                _or_default(params, "connect_timeout", 10), "connect_timeout", db_type, min_value=0
            ),
            query_timeout=_opt_int(params, "query_timeout", db_type, 0),
            lock_timeout=_opt_int(params, "lock_timeout", db_type, 0),
            application_name=_opt_str(params, "application_name"),
            keepalives=_to_bool(_or_default(params, "keepalives", True), "keepalives", db_type),
        )

    def to_driver_kwargs(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "host": self.host,
            "user": self.user,
            "password": self.password,
            "database": self.database,
            "port": self.port,
            "connect_timeout": self.connect_timeout,
            "keepalives": self.keepalives,
        }
        # schema, statement_timeout y lock_timeout no son parámetros de libpq: van en options=-c ... (asyncpg los recibe
        # como server_settings, ver ``postgresql/_server_settings.py``). Valores ya validados: sin espacios ni ``-c``.
        options_parts: list[str] = []
        if self.schema:
            options_parts.append(f"-c search_path={self.schema}")
        if self.query_timeout:
            options_parts.append(f"-c statement_timeout={self.query_timeout * 1000}")
        if self.lock_timeout:
            options_parts.append(f"-c lock_timeout={self.lock_timeout * 1000}")
        if options_parts:
            payload["options"] = " ".join(options_parts)
        payload["sslmode"] = self.tls_mode
        for key, value in (("sslrootcert", self.tls_ca), ("sslcert", self.tls_cert), ("sslkey", self.tls_key)):
            if value:
                payload[key] = value
        if self.application_name:
            payload["application_name"] = self.application_name
        return payload


@dataclass(frozen=True)
class PostgreSQLPoolConfig:
    connection: PostgreSQLConnectionConfig
    pool_size: int = 5
    pool_timeout: int = 30
    max_idle: int = 300
    #: Del pool del ``Engine`` de SQLAlchemy (carga y volcado en paralelo); el pool nativo no los usa (8.0.0).
    max_overflow: int = ENGINE_MAX_OVERFLOW
    pool_recycle: int = ENGINE_POOL_RECYCLE
    #: Segundos de espera al cerrar el pool (``None``: sin límite). No se envía al driver.
    close_timeout: float | None = DEFAULT_CLOSE_TIMEOUT_SECONDS

    @classmethod
    def from_params(cls, params: dict[str, Any]) -> PostgreSQLPoolConfig:
        db_type: str = "postgresql"
        return cls(
            connection=PostgreSQLConnectionConfig.from_params(params),
            pool_size=_to_int(_or_default(params, "pool_size", 5), "pool_size", db_type, min_value=1),
            pool_timeout=_to_int(_or_default(params, "pool_timeout", 30), "pool_timeout", db_type, min_value=0),
            max_idle=_to_int(_or_default(params, "max_idle", 300), "max_idle", db_type, min_value=0),
            max_overflow=_opt_int(params, "max_overflow", db_type, ENGINE_MAX_OVERFLOW),
            pool_recycle=_opt_int(params, "pool_recycle", db_type, ENGINE_POOL_RECYCLE, min_value=-1),
            close_timeout=_close_timeout(params),
        )

    def to_driver_kwargs(self) -> dict[str, Any]:
        payload: dict[str, Any] = self.connection.to_driver_kwargs()
        payload.update(
            {
                "pool_size": self.pool_size,
                "max_overflow": self.max_overflow,
                "pool_timeout": self.pool_timeout,
                "max_idle": self.max_idle,
            }
        )
        return payload


@dataclass(frozen=True)
class OracleConnectionConfig:
    user: str
    password: str = field(repr=False)  # fuera de repr: tracebacks, depuradores, Sentry
    #: Puede llevar ``usuario/clave@``: fuera del ``repr`` (10.2.0, CON-5).
    dsn: str | None = field(default=None, repr=False)
    host: str = "localhost"
    port: int = 1521
    service_name: str | None = None
    sid: str | None = None
    oracle_client_path: str | None = None
    #: ``thin`` (por defecto) o ``thick`` (Oracle Client; necesario para Oracle 11g) (8.0.0; antes ``oracle_thick_mode``).
    oracle_client_mode: str = "thin"
    #: TLS (8.0.0; antes ``protocol``): ``disable`` (TCP), ``verify-ca`` (TCPS sin comprobar el nombre del servidor,
    #: solo thin) o ``verify-full`` (TCPS). python-oracledb siempre valida el certificado: no hay ``prefer``/``require``.
    tls_mode: TlsMode = "disable"
    #: PEM de la CA que firmó el certificado del servidor (8.1.0; sin él, el almacén del sistema). Solo modo thin: el
    #: modo thick toma la confianza del wallet de ``sqlnet.ora``. python-oracledb compara el host con el CN y los SAN
    #: de tipo DNS del certificado, no con los de IP: con ``verify-full``, conectar por nombre.
    tls_ca: str | None = None
    #: Segundos de espera al conectar (``tcp_connect_timeout`` de python-oracledb).
    connect_timeout: int = 20
    #: Segundos máximos de cada viaje de ida y vuelta al servidor (``Connection.call_timeout``); 0 = sin límite.
    query_timeout: int = 0
    #: Owner por defecto de los metadatos (``get_schema_metadata``, documentación, grafos); ``None`` = el usuario.
    #: No se envía al driver ni cambia ``CURRENT_SCHEMA`` (util_bbdd_web G21, 4.1.0).
    schema: str | None = None

    #: Owner sin comillas (Oracle lo guarda en mayúsculas) o entre comillas dobles (se respeta tal cual).
    _SCHEMA_PATTERN: ClassVar[re.Pattern[str]] = re.compile(r'[A-Za-z][A-Za-z0-9_$#]{0,127}|"[^"\x00]{1,128}"')

    #: Modos TLS que admite Oracle (``verify-ca`` solo en modo thin).
    TLS_MODES: ClassVar[tuple[TlsMode, ...]] = ("disable", "verify-ca", "verify-full")

    @classmethod
    def from_params(cls, params: dict[str, Any]) -> OracleConnectionConfig:
        db_type: str = "oracle"
        reject_unused_tls_files(db_type, params)
        dsn: str | None = _opt_str(params, "dsn")
        service_name: str | None = _opt_str(params, "service_name")
        sid: str | None = _opt_str(params, "sid")
        if not (dsn or service_name or sid):
            raise InvalidArgumentError(
                "Para oracle debe informar 'dsn', 'service_name' o 'sid'",
                code="CONNECTION_ORACLE_SERVICE_MISSING",
                params={},
            )
        client_mode: str = (_opt_str(params, "oracle_client_mode") or "thin").lower()
        if client_mode not in {"thin", "thick"}:
            raise InvalidArgumentError(
                f"Parametro invalido para {db_type}: oracle_client_mode debe ser 'thin' o 'thick'; recibido '{client_mode}'",
                code="CONNECTION_PARAM_INVALID",
                params={
                    "db_type": db_type,
                    "param": "oracle_client_mode",
                    "value": client_mode,
                    "supported": ["thin", "thick"],
                },
            )
        tls_ca: str | None = _opt_str(params, "tls_ca")
        if tls_ca and client_mode == "thick":
            raise InvalidArgumentError(
                f"Parametro invalido para {db_type}: tls_ca solo se aplica en modo thin (en thick, la CA va en el "
                "wallet de sqlnet.ora)",
                code="CONNECTION_PARAM_INVALID",
                params={"db_type": db_type, "param": "tls_ca", "oracle_client_mode": client_mode},
            )
        schema: str | None = _opt_str(params, "schema")
        if schema is not None and not cls._SCHEMA_PATTERN.fullmatch(schema):
            raise InvalidArgumentError(
                f"Parametro invalido para {db_type}: schema '{schema}' (identificador de Oracle: letra inicial y "
                "letras, dígitos, _, $ o #, hasta 128; o entre comillas dobles)",
                code="CONNECTION_PARAM_INVALID",
                params={"db_type": db_type, "param": "schema", "value": str(schema)},
            )
        return cls(
            user=_require_str(params, "user", db_type),
            password=_password(params, db_type),
            dsn=dsn,
            host=str(_or_default(params, "host", "localhost")),
            port=_to_int(_or_default(params, "port", 1521), "port", db_type, min_value=1),
            service_name=service_name,
            sid=sid,
            oracle_client_path=_opt_str(params, "oracle_client_path"),
            oracle_client_mode=client_mode,
            tls_mode=parse_tls_mode(params, db_type, "disable", cls.TLS_MODES),
            tls_ca=tls_ca,
            connect_timeout=_opt_int(params, "connect_timeout", db_type, 20),
            query_timeout=_opt_int(params, "query_timeout", db_type, 0),
            schema=schema,
        )

    def to_driver_kwargs(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "user": self.user,
            "password": self.password,
            "host": self.host,
            "port": self.port,
        }
        if self.dsn:
            payload["dsn"] = self.dsn
        if self.service_name:
            payload["service_name"] = self.service_name
        if self.sid:
            payload["sid"] = self.sid
        if self.oracle_client_path:
            payload["oracle_client_path"] = self.oracle_client_path
        if self.oracle_client_mode == "thick":
            payload["oracle_thick_mode"] = True
        if self.tls_mode != "disable":
            payload["protocol"] = "tcps"
            if self.tls_mode == "verify-ca":
                payload["ssl_server_dn_match"] = False
            if self.tls_ca:
                payload["tls_ca"] = self.tls_ca
        payload["tcp_connect_timeout"] = self.connect_timeout
        if self.query_timeout:
            payload["call_timeout"] = self.query_timeout * 1000
        return payload


@dataclass(frozen=True)
class OraclePoolConfig:
    connection: OracleConnectionConfig
    pool_size: int = 5
    #: Segundos de vida máxima de una sesión del pool (``max_lifetime_session`` de python-oracledb y ``pool_recycle``
    #: del ``Engine``) (8.0.0; antes ``max_lifetime``). -1: sin límite, como en los demás motores (11.2.0).
    pool_recycle: int = 3600
    #: Los usan el pool del ``Engine`` de SQLAlchemy y el nativo: ``max_overflow`` desde 9.0.0 (``max`` del pool) y
    #: ``pool_timeout`` desde el hotfix B2 (``wait_timeout`` de ``POOL_GETMODE_TIMEDWAIT``).
    max_overflow: int = ENGINE_MAX_OVERFLOW
    pool_timeout: int = ENGINE_POOL_TIMEOUT
    #: Segundos de espera al cerrar el pool (``None``: sin límite). No se envía al driver.
    close_timeout: float | None = DEFAULT_CLOSE_TIMEOUT_SECONDS

    @classmethod
    def from_params(cls, params: dict[str, Any]) -> OraclePoolConfig:
        db_type: str = "oracle"
        return cls(
            connection=OracleConnectionConfig.from_params(params),
            pool_size=_to_int(_or_default(params, "pool_size", 5), "pool_size", db_type, min_value=1),
            pool_recycle=_to_int(_or_default(params, "pool_recycle", 3600), "pool_recycle", db_type, min_value=-1),
            max_overflow=_opt_int(params, "max_overflow", db_type, ENGINE_MAX_OVERFLOW),
            pool_timeout=_opt_int(params, "pool_timeout", db_type, ENGINE_POOL_TIMEOUT),
            close_timeout=_close_timeout(params),
        )

    @property
    def max_lifetime_session(self) -> int:
        """``pool_recycle`` para python-oracledb, donde 0 es «sin límite» y no se admiten negativos."""
        return 0 if self.pool_recycle < 0 else max(self.pool_recycle, 1)

    def to_driver_kwargs(self) -> dict[str, Any]:
        payload: dict[str, Any] = self.connection.to_driver_kwargs()
        payload.update(
            {"pool_size": self.pool_size, "max_overflow": self.max_overflow, "max_lifetime": self.max_lifetime_session}
        )
        return payload


@dataclass(frozen=True)
class SQLServerConnectionConfig:
    host: str
    user: str
    password: str = field(repr=False)  # fuera de repr: tracebacks, depuradores, Sentry
    database: str
    port: int = 1433
    #: Segundos de espera al conectar (``login_timeout`` de pymssql, ``timeout`` de ``pyodbc.connect`` y de
    #: ``mssql_python.connect``) (8.0.0; antes ``login_timeout``, que pymssql descartaba).
    connect_timeout: int = 20
    #: Segundos máximos de una consulta (``timeout`` de pymssql, ``Connection.timeout`` de pyodbc y mssql-python);
    #: 0 = sin límite (8.0.0; antes ``timeout``, con 30 por defecto y sin efecto con pyodbc).
    query_timeout: int = 0
    charset: str = "UTF-8"
    #: TLS (8.0.0; antes ``encryption`` + ``trust_cert``): ``disable``, ``prefer``, ``require`` o ``verify-full`` (este,
    #: solo con pyodbc/aioodbc/mssql_python: pymssql delega la validación del certificado en FreeTDS).
    tls_mode: TlsMode = "prefer"
    use_mars: bool = True
    #: Driver sync: ``pymssql``, ``pyodbc`` o ``mssql_python`` (9.3.0) (8.0.0; antes ``sql_server_driver``).
    driver: str = "pymssql"
    #: Driver ODBC (solo pyodbc/aioodbc). Sin indicarlo, el más reciente instalado (5.7.0; antes ``driver_name``).
    odbc_driver: str = FALLBACK_ODBC_DRIVER
    #: Schema por defecto de los metadatos; no se envía al driver.
    schema: str = "dbo"

    #: Modos TLS que admite SQL Server (``verify-full`` solo con pyodbc/aioodbc/mssql_python).
    TLS_MODES: ClassVar[tuple[TlsMode, ...]] = ("disable", "prefer", "require", "verify-full")
    #: ``tls_mode`` → (``encryption`` de la librería, ``trust_cert``) que consumen los módulos de conexión.
    _TLS_TO_DRIVER: ClassVar[dict[str, tuple[str, bool]]] = {
        "disable": ("off", False),
        "prefer": ("optional", False),
        "require": ("mandatory", True),
        "verify-full": ("mandatory", False),
    }

    @classmethod
    def from_params(cls, params: dict[str, Any], driver: str | None = None) -> SQLServerConnectionConfig:
        db_type: str = "sqlserver"
        selected_driver: str = str(driver or _or_default(params, "driver", "pymssql")).lower()
        if selected_driver not in {"pymssql", "pyodbc", "mssql_python"}:
            raise InvalidArgumentError(
                f"Driver invalido para SQL Server: {selected_driver}",
                code="CONNECTION_PARAM_INVALID",
                params={"db_type": "sqlserver", "param": "driver", "value": str(selected_driver)},
            )
        return cls(
            host=_require_str(params, "host", db_type),
            user=_require_str(params, "user", db_type),
            password=_password(params, db_type),
            database=_require_str(params, "database", db_type),
            port=_to_int(_or_default(params, "port", 1433), "port", db_type, min_value=1),
            connect_timeout=_opt_int(params, "connect_timeout", db_type, 20),
            query_timeout=_opt_int(params, "query_timeout", db_type, 0),
            charset=str(_or_default(params, "charset", "UTF-8")),
            tls_mode=parse_tls_mode(params, db_type, "prefer", cls.TLS_MODES),
            use_mars=_to_bool(_or_default(params, "use_mars", True), "use_mars", db_type),
            driver=selected_driver,
            # 5.7.0: sin odbc_driver, con pyodbc, el ODBC Driver más reciente instalado (pymssql no lo usa)
            odbc_driver=(
                resolve_odbc_driver(params)
                if selected_driver == "pyodbc"
                else str(_or_default(params, "odbc_driver", FALLBACK_ODBC_DRIVER))  # se conserva si se indicó
            ),
            schema=_opt_str(params, "schema") or "dbo",
        )

    def to_driver_kwargs(self, driver: str | None = None) -> dict[str, Any]:
        """kwargs de los módulos de conexión: ``timeout`` = consulta, ``login_timeout`` = conexión (nombres de pymssql)."""
        selected_driver: str = str(driver or self.driver).lower()
        encryption, trust_cert = self._TLS_TO_DRIVER[self.tls_mode]
        payload: dict[str, Any] = {
            "host": self.host,
            "user": self.user,
            "password": self.password,
            "database": self.database,
            "port": self.port,
            "timeout": self.query_timeout,
            "login_timeout": self.connect_timeout,
            "charset": self.charset,
            "encryption": encryption,
            "trust_cert": trust_cert,
            "use_mars": self.use_mars,
            "sql_server_driver": selected_driver,
        }
        if selected_driver == "pyodbc":
            payload["driver_name"] = self.odbc_driver
        return payload


@dataclass(frozen=True)
class SQLServerPoolConfig:
    connection: SQLServerConnectionConfig
    pool_size: int = 5
    max_overflow: int = 10
    pool_timeout: int = 30
    #: Segundos de vida máxima de una conexión, en el pool del ``Engine`` y, desde 10.2.0, en los nativos (-1: sin límite).
    pool_recycle: int = ENGINE_POOL_RECYCLE
    #: Segundos de espera al cerrar el pool (``None``: sin límite). No se envía al driver.
    close_timeout: float | None = DEFAULT_CLOSE_TIMEOUT_SECONDS

    @classmethod
    def from_params(cls, params: dict[str, Any], driver: str | None = None) -> SQLServerPoolConfig:
        db_type: str = "sqlserver"
        return cls(
            connection=SQLServerConnectionConfig.from_params(params, driver=driver),
            pool_size=_to_int(_or_default(params, "pool_size", 5), "pool_size", db_type, min_value=1),
            max_overflow=_to_int(_or_default(params, "max_overflow", 10), "max_overflow", db_type, min_value=0),
            pool_timeout=_to_int(_or_default(params, "pool_timeout", 30), "pool_timeout", db_type, min_value=0),
            pool_recycle=_opt_int(params, "pool_recycle", db_type, ENGINE_POOL_RECYCLE, min_value=-1),
            close_timeout=_close_timeout(params),
        )

    def to_driver_kwargs(self) -> dict[str, Any]:
        payload: dict[str, Any] = self.connection.to_driver_kwargs(driver=self.connection.driver)
        payload.update(
            {
                "pool_size": self.pool_size,
                "max_overflow": self.max_overflow,
                "pool_timeout": self.pool_timeout,
            }
        )
        return payload


@dataclass(frozen=True)
class SQLiteConnectionConfig:
    database: str
    #: Segundos de espera por un bloqueo de la base de datos (``timeout`` de ``sqlite3``) (8.0.0; antes ``timeout``).
    lock_timeout: float = 5.0
    isolation_level: str = ""

    #: Fijos desde 8.0.0 (antes parámetros): la librería comparte la conexión entre hilos de su pool.
    CHECK_SAME_THREAD: ClassVar[bool] = False
    CACHED_STATEMENTS: ClassVar[int] = 100

    @classmethod
    def from_params(cls, params: dict[str, Any]) -> SQLiteConnectionConfig:
        db_type: str = "sqlite"
        isolation_level: str = str(params.get("isolation_level", "") or "").upper()
        if isolation_level not in {"", "DEFERRED", "IMMEDIATE", "EXCLUSIVE"}:
            raise InvalidArgumentError(
                f"Parametro invalido para {db_type}: isolation_level={isolation_level}",
                code="CONNECTION_PARAM_INVALID",
                params={"db_type": db_type, "param": "isolation_level", "value": str(isolation_level)},
            )
        return cls(
            database=_require_str(params, "database", db_type),
            lock_timeout=_to_float(_or_default(params, "lock_timeout", 5), "lock_timeout", db_type, min_value=0),
            isolation_level=isolation_level,
        )

    def to_driver_kwargs(self) -> dict[str, Any]:
        return {
            "database": self.database,
            "timeout": self.lock_timeout,
            "check_same_thread": self.CHECK_SAME_THREAD,
            "isolation_level": self.isolation_level,
            "cached_statements": self.CACHED_STATEMENTS,
        }


@dataclass(frozen=True)
class SQLitePoolConfig:
    connection: SQLiteConnectionConfig
    #: Una sola conexión (SQLite serializa la escritura); no es un parámetro desde 8.0.0.
    pool_size: ClassVar[int] = 1
    #: Segundos de espera al cerrar el pool (``None``: sin límite). No se envía al driver.
    close_timeout: float | None = DEFAULT_CLOSE_TIMEOUT_SECONDS

    @classmethod
    def from_params(cls, params: dict[str, Any]) -> SQLitePoolConfig:
        return cls(connection=SQLiteConnectionConfig.from_params(params), close_timeout=_close_timeout(params))

    def to_driver_kwargs(self) -> dict[str, Any]:
        payload: dict[str, Any] = self.connection.to_driver_kwargs()
        payload["pool_size"] = self.pool_size
        return payload


@dataclass(frozen=True)
class HSQLDBConnectionConfig:
    user: str
    #: Puede llevar ``;password=…``: fuera del ``repr``, como ``connection_properties`` (10.2.0, CON-5).
    jdbc_url: str = field(repr=False)
    jdbc_jar: str
    password: str = field(default="", repr=False)
    jdbc_driver: str = "org.hsqldb.jdbcDriver"
    connection_properties: dict[str, Any] | None = field(default=None, repr=False)
    #: Schema por defecto de los metadatos; no se envía al driver.
    schema: str = "PUBLIC"

    @classmethod
    def from_params(cls, params: dict[str, Any]) -> HSQLDBConnectionConfig:
        db_type: str = "hsqldb"
        connection_properties: dict[str, Any] | None = None
        raw_connection_properties: Any = params.get("connection_properties")
        if raw_connection_properties is not None:
            if not isinstance(raw_connection_properties, dict):
                raise InvalidArgumentError(
                    f"Parametro invalido para {db_type}: connection_properties debe ser dict",
                    code="CONNECTION_PARAM_INVALID",
                    params={"db_type": db_type, "param": "connection_properties"},
                )
            normalized_properties: dict[str, Any] = {}
            for key, value in raw_connection_properties.items():
                if not isinstance(key, str):
                    raise InvalidArgumentError(
                        f"Parametro invalido para {db_type}: connection_properties debe usar claves str",
                        code="CONNECTION_PARAM_INVALID",
                        params={"db_type": db_type, "param": "connection_properties"},
                    )
                normalized_properties[key] = value
            connection_properties = normalized_properties
        return cls(
            user=_require_str(params, "user", db_type),
            password="" if params.get("password") is None else str(params["password"]),
            jdbc_driver=str(_or_default(params, "jdbc_driver", "org.hsqldb.jdbcDriver")),
            jdbc_url=_require_str(params, "jdbc_url", db_type),
            jdbc_jar=_require_str(params, "jdbc_jar", db_type),
            connection_properties=connection_properties,
            schema=_opt_str(params, "schema") or "PUBLIC",
        )

    def to_driver_kwargs(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "user": self.user,
            "password": self.password,
            "jdbc_driver": self.jdbc_driver,
            "jdbc_url": self.jdbc_url,
            "jdbc_jar": self.jdbc_jar,
        }
        if self.connection_properties is not None:
            payload["connection_properties"] = self.connection_properties
        return payload
