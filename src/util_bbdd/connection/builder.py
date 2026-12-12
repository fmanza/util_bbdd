"""Helpers para construir conn_params de SyncDatabaseManager por motor."""

import dataclasses

from collections.abc import Callable
from typing import Any

from util_bbdd._core.exceptions import InvalidArgumentError

from .config import (
    HSQLDBConnectionConfig,
    MariaDBConnectionConfig,
    MariaDBPoolConfig,
    OracleConnectionConfig,
    OraclePoolConfig,
    PostgreSQLConnectionConfig,
    PostgreSQLPoolConfig,
    SQLiteConnectionConfig,
    SQLitePoolConfig,
    SQLServerConnectionConfig,
    SQLServerPoolConfig,
)
from .spec import get_connection_spec, supported_db_types
from .sqlserver._odbc_driver import resolve_odbc_driver


def _default(config_cls: type, name: str) -> Any:
    """Valor por defecto del campo ``name`` de una ``*Config``: los defaults viven solo en las configs."""
    for config_field in dataclasses.fields(config_cls):
        if config_field.name == name and config_field.default is not dataclasses.MISSING:
            return config_field.default
    raise KeyError(f"{config_cls.__name__}.{name} no tiene valor por defecto")


def build_conn_params(db_type: str, **kwargs: Any) -> dict[str, Any]:
    """Construye parámetros de conexión normalizados por tipo de base de datos.

    Args:
        db_type: Tipo de base de datos.
        **kwargs: Parámetros de conexión y opciones específicas del motor.

    Returns:
        Diccionario conn_params listo para SyncDatabaseManager: los requeridos, los opcionales con valor por defecto
        y el resto de parámetros del motor que se hayan pasado con valor (p. ej. ``sslmode`` en PostgreSQL).

    Raises:
        ValueError: Si el tipo de base no es soportado o ``kwargs`` no pasa
            :meth:`~util_bbdd.connection.ConnectionSpec.validate` (8.0.0: un parámetro que el motor no tiene ya no se
            descarta en silencio, se rechaza con ``CONNECTION_PARAM_UNKNOWN``).
    """
    builders: dict[str, Callable[[dict[str, Any], str], dict[str, Any]]] = {
        "mariadb": _build_mariadb_params,
        "mysql": _build_mariadb_params,
        "oracle": _build_oracle_params,
        "postgresql": _build_postgresql_params,
        "hsqldb": _build_hsqldb_params,
        "sqlserver": _build_sqlserver_params,
        "sqlite": _build_sqlite_params,
    }

    normalized_type: str = db_type.strip().lower()
    builder = builders.get(normalized_type)

    if not builder or normalized_type not in supported_db_types():
        raise InvalidArgumentError(
            f"Tipo de base de datos no soportado para build_conn_params: {db_type}",
            code="CONNECTION_DB_TYPE_UNSUPPORTED",
            params={"db_type": db_type},
        )

    get_connection_spec(normalized_type).check(kwargs)
    conn_params = builder(kwargs, normalized_type)
    return _with_declared_optionals(normalized_type, conn_params, kwargs)


#: Parámetros que un builder descarta a propósito: con ``dsn``, Oracle no usa el destino por partes.
_SUPERSEDED_BY_DSN: frozenset[str] = frozenset({"host", "port", "service_name", "sid", "database"})


def _with_declared_optionals(db_type: str, conn_params: dict[str, Any], kwargs: dict[str, Any]) -> dict[str, Any]:
    """Añade a ``conn_params`` los parámetros del motor que recibió y su builder no puso (G15, v4.6.0).

    Se conservan los del catálogo (:func:`~util_bbdd.connection.get_connection_spec`) con valor distinto de ``None``.
    """
    declared: frozenset[str] = get_connection_spec(db_type).names
    skipped: frozenset[str] = _SUPERSEDED_BY_DSN if db_type == "oracle" and kwargs.get("dsn") else frozenset()
    for name, value in kwargs.items():
        if name in declared and name not in conn_params and name not in skipped and value is not None:
            conn_params[name] = value
    return conn_params


def _build_mariadb_params(kwargs: dict[str, Any], db_type: str) -> dict[str, Any]:
    """Construye parámetros para MariaDB y MySQL (mismos requeridos y valores por defecto)."""
    conn_params: dict[str, Any] = {
        "host": kwargs["host"],
        "user": kwargs["user"],
        "password": kwargs["password"],
        "database": kwargs["database"],
        "port": kwargs.get("port", _default(MariaDBConnectionConfig, "port")),
        "pool_size": kwargs.get("pool_size", _default(MariaDBPoolConfig, "pool_size")),
    }

    if "charset" in kwargs:
        conn_params["charset"] = kwargs["charset"]

    return conn_params


def _build_oracle_params(kwargs: dict[str, Any], db_type: str) -> dict[str, Any]:
    """Construye parámetros para Oracle."""

    has_dsn: bool = bool(kwargs.get("dsn"))
    has_service: bool = bool(kwargs.get("service_name"))
    has_sid: bool = bool(kwargs.get("sid"))
    # ``database`` es alias de service_name en OracleConnectionConfig y en las conexiones (makedsn).
    has_database: bool = bool(kwargs.get("database"))

    conn_params: dict[str, Any] = {
        "user": kwargs["user"],
        "password": kwargs["password"],
        "pool_size": kwargs.get("pool_size", _default(OraclePoolConfig, "pool_size")),
        "max_lifetime": kwargs.get("max_lifetime", _default(OraclePoolConfig, "max_lifetime")),
    }

    if kwargs.get("oracle_client_path"):
        conn_params["oracle_client_path"] = kwargs["oracle_client_path"]

    if has_dsn:
        conn_params["dsn"] = kwargs["dsn"]
    else:
        conn_params["host"] = kwargs.get("host", _default(OracleConnectionConfig, "host"))
        conn_params["port"] = kwargs.get("port", _default(OracleConnectionConfig, "port"))
        if has_service:
            conn_params["service_name"] = kwargs["service_name"]
        if has_sid:
            conn_params["sid"] = kwargs["sid"]
        if has_database:
            conn_params["database"] = kwargs["database"]

    return conn_params


def _build_postgresql_params(kwargs: dict[str, Any], db_type: str) -> dict[str, Any]:
    """Construye parámetros para PostgreSQL."""
    return {
        "host": kwargs["host"],
        "user": kwargs["user"],
        "password": kwargs["password"],
        "database": kwargs["database"],
        "port": kwargs.get("port", _default(PostgreSQLConnectionConfig, "port")),
        "schema": kwargs.get("schema", _default(PostgreSQLConnectionConfig, "schema")),
        "pool_size": kwargs.get("pool_size", _default(PostgreSQLPoolConfig, "pool_size")),
        "pool_timeout": kwargs.get("pool_timeout", _default(PostgreSQLPoolConfig, "pool_timeout")),
    }


def _build_hsqldb_params(kwargs: dict[str, Any], db_type: str) -> dict[str, Any]:
    """Construye parámetros para HSQLDB."""
    return {
        "user": kwargs["user"],
        "password": kwargs.get("password", _default(HSQLDBConnectionConfig, "password")),
        "jdbc_url": kwargs["jdbc_url"],
        "jdbc_jar": kwargs["jdbc_jar"],
        "jdbc_driver": kwargs.get("jdbc_driver", _default(HSQLDBConnectionConfig, "jdbc_driver")),
        "schema": kwargs.get("schema", _default(HSQLDBConnectionConfig, "schema")),
    }


def _build_sqlserver_params(kwargs: dict[str, Any], db_type: str) -> dict[str, Any]:
    """Construye parámetros para SQL Server."""
    sql_server_driver = kwargs.get("sql_server_driver", _default(SQLServerConnectionConfig, "sql_server_driver"))
    return {
        "host": kwargs["host"],
        "user": kwargs["user"],
        "password": kwargs["password"],
        "database": kwargs["database"],
        "port": kwargs.get("port", _default(SQLServerConnectionConfig, "port")),
        "schema": kwargs.get("schema", _default(SQLServerConnectionConfig, "schema")),
        "sql_server_driver": sql_server_driver,
        # 5.7.0: sin driver_name, con pyodbc, el ODBC Driver más reciente instalado (pymssql no lo usa)
        "driver_name": (
            resolve_odbc_driver(kwargs)
            if str(sql_server_driver).lower() == "pyodbc"
            else kwargs.get("driver_name", _default(SQLServerConnectionConfig, "driver_name"))
        ),
        "pool_size": kwargs.get("pool_size", _default(SQLServerPoolConfig, "pool_size")),
        "max_overflow": kwargs.get("max_overflow", _default(SQLServerPoolConfig, "max_overflow")),
        "pool_timeout": kwargs.get("pool_timeout", _default(SQLServerPoolConfig, "pool_timeout")),
    }


def _build_sqlite_params(kwargs: dict[str, Any], db_type: str) -> dict[str, Any]:
    """Construye parámetros para SQLite."""
    return {
        "database": kwargs["database"],
        "timeout": kwargs.get("timeout", _default(SQLiteConnectionConfig, "timeout")),
        "check_same_thread": kwargs.get("check_same_thread", _default(SQLiteConnectionConfig, "check_same_thread")),
        "isolation_level": kwargs.get("isolation_level", _default(SQLiteConnectionConfig, "isolation_level")),
        "cached_statements": kwargs.get("cached_statements", _default(SQLiteConnectionConfig, "cached_statements")),
        "pool_size": kwargs.get("pool_size", _default(SQLitePoolConfig, "pool_size")),
    }
