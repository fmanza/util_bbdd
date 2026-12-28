"""Crear la base de datos de destino antes de migrar (10.0.0).

Solo en MariaDB, MySQL, PostgreSQL y SQL Server: en Oracle equivale a crear un usuario. El charset y la collation tienen
que estar en la lista del propio servidor, así que lo que se escribe en la sentencia sale siempre de ella. Una base que
ya existe no se toca y la librería nunca borra una base.
"""

from __future__ import annotations

import logging
import re

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, NoReturn

from .._core.exceptions import DatabaseOperationError, InvalidArgumentError, InvalidArgumentTypeError
from ..metadata.databases import (
    DatabaseCollation,
    DatabaseCreationOptions,
    build_creation_options,
    created_database_sql,
    creation_options_sql,
)
from ._statements import quote_name
from ._target import target_source

if TYPE_CHECKING:
    from ..audit import AuditSink

_NAME: re.Pattern[str] = re.compile(r"[A-Za-z_][A-Za-z0-9_$-]*")
#: Longitud máxima del nombre (SQL Server: 128, pero 123 si no se nombra el fichero de registro).
_MAX_NAME = {"mariadb": 64, "mysql": 64, "postgresql": 63, "sqlserver": 123}
_EXISTS = {
    "mariadb": re.compile(r"\b1007\b"),
    "mysql": re.compile(r"\b1007\b"),
    "postgresql": re.compile(r"42P04"),
    "sqlserver": re.compile(r"\b1801\b"),
}
_NOT_ALLOWED = {
    "mariadb": re.compile(r"\b(1044|1045|1227)\b"),
    "mysql": re.compile(r"\b(1044|1045|1227)\b"),
    "postgresql": re.compile(r"42501"),
    "sqlserver": re.compile(r"\b262\b"),
}
#: PostgreSQL ≥ 15 admite otros proveedores de configuración regional; aquí solo se ofrecen los de libc.
_PG_LOCALE_PROVIDER = 150000


@dataclass(frozen=True, slots=True)
class CreatedDatabase:
    """Base creada por :func:`create_database`, leída del servidor (10.0.0).

    Attributes:
        name: Nombre.
        charset: Charset con el que ha quedado; ``None`` en SQL Server.
        collation: Collation con la que ha quedado.
        statement: Sentencia ejecutada.
    """

    name: str
    charset: str | None
    collation: str | None
    statement: str


def database_creation_options(target: Any) -> DatabaseCreationOptions:
    """Con qué charsets y collations se puede crear una base en el servidor y si el usuario puede hacerlo.

    Args:
        target: ``SyncDatabaseManager`` o ``Engine`` de SQLAlchemy conectado a cualquier base del servidor.

    Raises:
        InvalidArgumentError: Motor en el que la librería no crea bases (``MIGRATE_DATABASE_ENGINE_UNSUPPORTED``).

    Example:
        >>> options = database_creation_options(manager)  # doctest: +SKIP
        >>> options.can_create, options.default_collation  # doctest: +SKIP
        (True, 'utf8mb4_uca1400_ai_ci')
    """
    source = target_source(target)
    engine = str(source.dialect.name)
    queries = creation_options_sql(engine)
    if not queries:
        raise InvalidArgumentError(
            f"La librería no crea bases de datos en {engine}; solo en {', '.join(sorted(_MAX_NAME))}",
            code="MIGRATE_DATABASE_ENGINE_UNSUPPORTED",
            params={"engine": engine, "supported": sorted(_MAX_NAME)},
        )
    return build_creation_options(engine, [source.executor.fetch_all(sql, {}) for sql in queries])


def create_database(
    target: Any,
    name: str,
    *,
    charset: str | None = None,
    collation: str | None = None,
    audit_sink: AuditSink | None = None,
) -> CreatedDatabase:
    """Crea una base de datos vacía en el servidor de ``target``.

    Sin ``charset`` ni ``collation``, los del servidor. Con uno solo, el otro sale de él. La conexión de ``target`` no
    cambia de base: para migrar a la nueva hace falta otra conexión.

    Args:
        target: ``SyncDatabaseManager`` o ``Engine`` de SQLAlchemy conectado a cualquier base del servidor.
        name: Nombre: letras sin acentos, dígitos, ``_``, ``$`` y ``-``, sin empezar por dígito, ``$`` ni ``-``.
        charset: Charset del servidor (``utf8mb4``) o, en PostgreSQL, codificación (``UTF8``). SQL Server no lo admite.
        collation: Collation del servidor (``DatabaseCreationOptions.collations``).
        audit_sink: Destino de auditoría: un evento ``run`` con el resultado.

    Returns:
        ``CreatedDatabase`` con el charset y la collation que dice el servidor.

    Raises:
        InvalidArgumentError: Nombre, charset, collation o combinación no válidos, o motor no admitido. No se envía nada.
        DatabaseOperationError: ``MIGRATE_DATABASE_EXISTS`` si ya existe, ``MIGRATE_DATABASE_NOT_ALLOWED`` sin permiso y
            ``MIGRATE_DATABASE_CREATE_FAILED`` si el servidor la rechaza por otra causa.

    Example:
        >>> create_database(manager, "ventas", collation="utf8mb4_spanish_ci").charset  # doctest: +SKIP
        'utf8mb4'
    """
    options = database_creation_options(target)
    _check_name(name, options.engine)
    statement = _statement(name, options, charset, collation)
    error: DatabaseOperationError | None = None
    try:
        if options.can_create is False:
            _raise_not_allowed(name)
        created = _create(target, name, options.engine, statement)
    except DatabaseOperationError as failure:
        error = failure
        raise
    finally:
        if audit_sink is not None:
            _audit(audit_sink, options.engine, name, statement, error)
    return created


def _check_name(name: Any, engine: str) -> None:
    limit = _MAX_NAME[engine]
    if not isinstance(name, str) or not _NAME.fullmatch(name) or len(name) > limit:
        raise InvalidArgumentError(
            f"Nombre de base de datos no válido: {name!r}. Usa letras sin acentos, dígitos, «_», «$» y «-», empezando por "
            f"letra o «_», con {limit} caracteres como máximo",
            code="MIGRATE_DATABASE_NAME_INVALID",
            params={"name": str(name)[:200], "max_length": limit},
        )


def _pick(value: str, names: list[str]) -> str | None:
    """El nombre del servidor que coincide con ``value`` sin distinguir mayúsculas."""
    return next((name for name in names if name.casefold() == value.strip().casefold()), None)


def _charset(options: DatabaseCreationOptions, charset: str) -> str:
    if options.engine in ("mariadb", "mysql") and charset.strip().lower() == "utf8":
        charset = "utf8mb3"  # el alias de siempre; el servidor solo lista el nombre nuevo
    found = _pick(charset, list(options.charsets))
    if found is None:
        raise InvalidArgumentError(
            f"El servidor no tiene el charset {charset!r} para una base de datos"
            + (": en SQL Server lo fija la collation" if options.engine == "sqlserver" else ""),
            code="MIGRATE_DATABASE_CHARSET_UNKNOWN",
            params={"charset": charset, "supported": list(options.charsets)},
        )
    return found


def _collation(options: DatabaseCreationOptions, collation: str) -> DatabaseCollation:
    if options.engine in ("mariadb", "mysql") and collation.strip().lower().startswith("utf8_"):
        collation = f"utf8mb3_{collation.strip()[5:]}"
    found = _pick(collation, [item.name for item in options.collations])
    if found is None:
        raise InvalidArgumentError(
            f"El servidor no tiene la collation {collation!r}",
            code="MIGRATE_DATABASE_COLLATION_UNKNOWN",
            params={"collation": collation},
        )
    return next(item for item in options.collations if item.name == found)


def _statement(name: str, options: DatabaseCreationOptions, charset: str | None, collation: str | None) -> str:
    """``CREATE DATABASE`` con charset y collation del servidor, ya comprobado que van juntos."""
    encoding = None if charset is None else _charset(options, charset)
    order = None if collation is None else _collation(options, collation)
    create = f"CREATE DATABASE {quote_name(name, options.engine)}"
    if encoding is None and order is None:
        return create
    if options.engine == "postgresql":
        # sin collation se usa la del servidor, que también tiene que admitir la codificación
        order = order or next((c for c in options.collations if c.name == options.default_collation), None)
    if order is not None and order.charset is not None and encoding not in (None, order.charset):
        raise InvalidArgumentError(
            f"La collation {order.name} es de {order.charset}, no de {encoding}",
            code="MIGRATE_DATABASE_COMBINATION_INVALID",
            params={"charset": encoding, "collation": order.name, "collation_charset": order.charset},
        )
    if options.engine == "sqlserver":
        return f"{create} COLLATE {order.name}" if order is not None else create
    if options.engine != "postgresql":
        parts = [f"CHARACTER SET {encoding or (order.charset if order is not None else '')}"]
        parts += [f"COLLATE {order.name}"] if order is not None else []
        return " ".join([create, *parts])
    encoding = encoding or (order.charset if order is not None else None) or options.default_charset
    sql = f"{create} TEMPLATE template0 ENCODING {_literal(str(encoding))}"
    if collation is not None and order is not None:
        if (options.server_version or 0) >= _PG_LOCALE_PROVIDER:
            sql += " LOCALE_PROVIDER libc"
        sql += f" LC_COLLATE {_literal(order.name)} LC_CTYPE {_literal(order.name)}"
    return sql


def _literal(value: str) -> str:
    return f"'{value.replace(chr(39), chr(39) * 2)}'"


def _create(target: Any, name: str, engine_name: str, statement: str) -> CreatedDatabase:
    owned = hasattr(target, "get_sqlalchemy_engine")
    engine = target.get_sqlalchemy_engine() if owned else target
    if not hasattr(engine, "connect"):
        raise InvalidArgumentTypeError(
            f"create_database necesita un SyncDatabaseManager o un Engine de SQLAlchemy, no {type(target).__name__}",
            code="MIGRATE_DATABASE_NEEDS_CONNECTION",
            params={"type": type(target).__name__},
        )
    try:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.exec_driver_sql(statement)
    except Exception as error:
        _raise_failure(name, engine_name, error)
    finally:
        if owned:
            engine.dispose()
    rows = target_source(target).executor.fetch_all(created_database_sql(engine_name), {"name": name})
    charset, collation = rows[0] if rows else (None, None)
    return CreatedDatabase(
        name, None if charset is None else str(charset), None if collation is None else str(collation), statement
    )


def _raise_not_allowed(name: str, cause: Exception | None = None) -> NoReturn:
    raise DatabaseOperationError(
        f"El usuario de la conexión no puede crear la base de datos {name} en este servidor",
        operation="create_database",
        code="MIGRATE_DATABASE_NOT_ALLOWED",
        params={"name": name},
    ) from cause


def _server_code(original: Any, name: str, engine: str) -> str:
    """Código de error del servidor; si el driver no lo da aparte, su mensaje sin el nombre de la base (11.2.0).

    El mensaje cita el nombre: un 1044 (sin permiso) sobre ``ventas-1007`` parecía un 1007 (ya existe).
    """
    if engine == "postgresql":
        code = getattr(original, "sqlstate", None) or getattr(original, "pgcode", None)
        return str(code) if code else str(original).replace(name, "")
    first = original.args[0] if getattr(original, "args", None) else None  # PyMySQL y pymssql
    for code in (getattr(original, "errno", None), getattr(original, "native_error", None), first):
        if isinstance(code, int):
            return str(code)
    return str(original).replace(name, "")


def _raise_failure(name: str, engine: str, error: Exception) -> NoReturn:
    original = getattr(error, "orig", None) or error
    server_code = _server_code(original, name, engine)
    if _EXISTS[engine].search(server_code):
        raise DatabaseOperationError(
            f"La base de datos {name} ya existe; no se ha tocado",
            operation="create_database",
            code="MIGRATE_DATABASE_EXISTS",
            params={"name": name},
        ) from error
    if _NOT_ALLOWED[engine].search(server_code):
        _raise_not_allowed(name, error)
    raise DatabaseOperationError(
        f"El servidor no ha creado la base de datos {name}: {' '.join(str(original).split())[:300]}",
        operation="create_database",
        code="MIGRATE_DATABASE_CREATE_FAILED",
        params={"name": name},
    ) from error


def _audit(sink: AuditSink, engine: str, name: str, statement: str, error: Exception | None) -> None:
    from ..audit import AuditEvent

    try:
        sink.write(
            [
                AuditEvent.now(
                    source="migrate",
                    kind="run",
                    status="ok" if error is None else "failed",
                    engine=engine,
                    target=name,
                    operation="CREATE_DATABASE",
                    error_type=None if error is None else type(error).__name__,
                    message=statement if error is None else str(error),
                )
            ]
        )
    except Exception:  # la base ya está creada: un fallo de la auditoría no debe parecer un fallo de la creación
        logging.getLogger(__name__).error("❌ No se pudo escribir la auditoría de create_database", exc_info=True)


__all__: list[str] = [
    "CreatedDatabase",
    "DatabaseCollation",
    "DatabaseCreationOptions",
    "create_database",
    "database_creation_options",
]
