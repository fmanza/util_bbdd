"""Bases de datos de un servidor: cuáles ve la conexión, qué puede crear y con qué charset y collation (9.11.0).

Solo lee. En Oracle, SQLite y HSQLDB una conexión no elige entre bases del mismo servidor: las listas salen vacías.

Los permisos se leen del catálogo sin intentar nada; ``None`` significa que no se puede saber sin probar:

| Motor | Crear tablas en la base | Crear bases |
|---|---|---|
| PostgreSQL | ``CREATE`` en la base (crear un schema) o, en la actual, en su schema; en otra, ``None`` | Superusuario o ``CREATEDB`` |
| SQL Server | ``CREATE TABLE`` y ``ALTER`` en el schema; en otra base, ``None`` si solo consta el primero | ``CREATE ANY DATABASE`` o ``CREATE DATABASE`` |
| MariaDB y MySQL | ``CREATE`` global o en la base, con comodines; con un rol activo, ``None`` si no consta | ``CREATE`` global; ``None`` si solo es para ciertos nombres |
"""

from __future__ import annotations

import re

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from .mariadb.tables import _GRANTEE_SQL

_Rows = Sequence[tuple[Any, ...]]

#: Bases propias de MariaDB y MySQL; en las dos primeras no se puede crear nada.
_MYSQL_VIRTUAL = frozenset({"information_schema", "performance_schema"})
_MYSQL_SYSTEM = _MYSQL_VIRTUAL | {"mysql", "sys"}
#: Codificaciones de PostgreSQL que solo valen para el cliente.
_PG_CLIENT_ONLY = frozenset({"SJIS", "BIG5", "GBK", "UHC", "GB18030", "JOHAB", "SHIFT_JIS_2004", ""})

_MYSQL_PRIVILEGES = (
    f"SELECT COUNT(*) FROM information_schema.USER_PRIVILEGES WHERE GRANTEE = {_GRANTEE_SQL} "
    "AND PRIVILEGE_TYPE = 'CREATE'",
    "SELECT TABLE_SCHEMA, MAX(CASE WHEN PRIVILEGE_TYPE = 'CREATE' THEN 1 ELSE 0 END) "
    f"FROM information_schema.SCHEMA_PRIVILEGES WHERE GRANTEE = {_GRANTEE_SQL} GROUP BY TABLE_SCHEMA",
    "SELECT CURRENT_ROLE()",
    "SHOW VARIABLES LIKE 'partial_revokes'",
)
_LIST_SQL: dict[str, tuple[str, ...]] = {
    "postgresql": (
        "SELECT d.datname, d.datname = current_database(), d.datistemplate, "
        "has_database_privilege(d.oid, 'CREATE'), "
        "COALESCE(has_schema_privilege(current_schema(), 'CREATE'), false) "
        "FROM pg_database d WHERE d.datallowconn AND has_database_privilege(d.oid, 'CONNECT') ORDER BY d.datname",
    ),
    "sqlserver": (
        "SELECT name, CASE WHEN database_id = DB_ID() THEN 1 ELSE 0 END, CASE WHEN database_id <= 4 THEN 1 ELSE 0 END, "
        "HAS_PERMS_BY_NAME(QUOTENAME(name), 'DATABASE', 'CREATE TABLE'), "
        "HAS_PERMS_BY_NAME(QUOTENAME(name), 'DATABASE', 'ALTER ANY SCHEMA'), "
        "CASE WHEN database_id = DB_ID() THEN HAS_PERMS_BY_NAME(QUOTENAME(SCHEMA_NAME()), 'SCHEMA', 'ALTER') END, "
        "is_read_only FROM sys.databases WHERE state = 0 AND HAS_DBACCESS(name) = 1 ORDER BY name",
    ),
    "mysql": (
        "SELECT SCHEMA_NAME, DATABASE() FROM information_schema.SCHEMATA ORDER BY SCHEMA_NAME",
        *_MYSQL_PRIVILEGES,
    ),
}
_LIST_SQL["mariadb"] = _LIST_SQL["mysql"]

_OPTIONS_SQL: dict[str, tuple[str, ...]] = {
    "postgresql": (
        "SELECT rolsuper OR rolcreatedb FROM pg_roles WHERE rolname = current_user",
        "SELECT pg_encoding_to_char(e) FROM generate_series(0, 60) AS e",
        "SELECT DISTINCT collcollate, pg_encoding_to_char(collencoding) FROM pg_collation "
        "WHERE collprovider = 'c' AND collcollate = collctype ORDER BY 1",
        "SELECT pg_encoding_to_char(encoding), datcollate, current_setting('server_version_num') "
        "FROM pg_database WHERE datname = 'template1'",
    ),
    "sqlserver": (
        "SELECT HAS_PERMS_BY_NAME(NULL, NULL, 'CREATE ANY DATABASE'), "
        "HAS_PERMS_BY_NAME('master', 'DATABASE', 'CREATE DATABASE')",
        "SELECT name FROM sys.fn_helpcollations() ORDER BY name",
        "SELECT CAST(SERVERPROPERTY('Collation') AS nvarchar(128))",
    ),
    "mysql": (
        *_MYSQL_PRIVILEGES,
        "SELECT CHARACTER_SET_NAME, DEFAULT_COLLATE_NAME, MAXLEN FROM information_schema.CHARACTER_SETS "
        "ORDER BY CHARACTER_SET_NAME",
        "SELECT * FROM information_schema.COLLATION_CHARACTER_SET_APPLICABILITY",
        "SELECT @@character_set_server, @@collation_server",
    ),
}
_OPTIONS_SQL["mariadb"] = _OPTIONS_SQL["mysql"]

_CREATED_SQL: dict[str, str] = {
    "postgresql": "SELECT pg_encoding_to_char(encoding), datcollate FROM pg_database WHERE datname = :name",
    "sqlserver": "SELECT NULL, collation_name FROM sys.databases WHERE name = :name",
    "mysql": "SELECT DEFAULT_CHARACTER_SET_NAME, DEFAULT_COLLATION_NAME FROM information_schema.SCHEMATA "
    "WHERE SCHEMA_NAME = :name",
}
_CREATED_SQL["mariadb"] = _CREATED_SQL["mysql"]


@dataclass(frozen=True, slots=True)
class ServerDatabase:
    """Base de datos del servidor que ve la conexión (9.11.0).

    Attributes:
        name: Nombre, como lo guarda el catálogo.
        current: Si es la de la conexión.
        system: Si es del propio motor (en PostgreSQL, las plantillas).
        can_create: Si el usuario puede crear tablas en ella: ``True``, ``False`` o ``None`` si no se puede saber.
    """

    name: str
    current: bool
    system: bool
    can_create: bool | None


@dataclass(frozen=True, slots=True)
class DatabaseCollation:
    """Collation que admite el servidor al crear una base (9.11.0).

    Attributes:
        name: Nombre completo. En PostgreSQL, la configuración regional (``en_US.utf8``).
        charset: Charset al que pertenece; ``None`` si vale para cualquiera (PostgreSQL ``C``) o el motor no los separa
            (SQL Server).
        default: Si es la que el servidor usa para ese charset cuando no se indica otra.
    """

    name: str
    charset: str | None
    default: bool = False


@dataclass(frozen=True, slots=True)
class DatabaseCreationOptions:
    """Con qué se puede crear una base en el servidor (9.11.0).

    Attributes:
        engine: Motor.
        can_create: Si el usuario puede crear bases: ``True``, ``False`` o ``None`` si no se puede saber o solo puede con
            ciertos nombres.
        charsets: Charsets del servidor; vacío en SQL Server, donde los fija la collation.
        collations: Collations del servidor.
        default_charset: Charset que tomaría una base creada sin indicar nada.
        default_collation: Collation que tomaría una base creada sin indicar nada.
        server_version: PostgreSQL: ``server_version_num``; ``None`` en el resto.
    """

    engine: str
    can_create: bool | None
    charsets: tuple[str, ...]
    collations: tuple[DatabaseCollation, ...]
    default_charset: str | None
    default_collation: str | None
    server_version: int | None = None


def databases_sql(engine: str) -> tuple[str, ...]:
    """Consultas sin parámetros de :func:`build_databases`; vacío si el motor no tiene varias bases por servidor."""
    return _LIST_SQL.get(engine, ())


def creation_options_sql(engine: str) -> tuple[str, ...]:
    """Consultas sin parámetros de :func:`build_creation_options`; vacío si la librería no crea bases en ese motor."""
    return _OPTIONS_SQL.get(engine, ())


def created_database_sql(engine: str) -> str:
    """Consulta con ``:name`` que devuelve el charset y la collation de una base."""
    return _CREATED_SQL[engine]


def build_databases(engine: str, results: Sequence[_Rows]) -> list[ServerDatabase]:
    """Bases a partir de las filas de :func:`databases_sql`, una lista por consulta."""
    if not results:
        return []
    if engine == "postgresql":
        return [
            ServerDatabase(
                str(name),
                bool(current),
                bool(template),
                True if create or (current and schema) else (False if current else None),
            )
            for name, current, template, create, schema in results[0]
        ]
    if engine == "sqlserver":
        return [
            ServerDatabase(str(name), bool(current), bool(system), _sqlserver_can_create(bool(current), *permissions))
            for name, current, system, *permissions in results[0]
        ]
    names, *privileges = results
    return [
        ServerDatabase(
            str(name), name == current, str(name).lower() in _MYSQL_SYSTEM, _mysql_can_create(str(name), privileges)
        )
        for name, current in names
    ]


def _sqlserver_can_create(current: bool, table: Any, any_schema: Any, own_schema: Any, read_only: Any) -> bool | None:
    if read_only or table == 0:
        return False
    if table is None:
        return None
    if any_schema:
        return True
    return bool(own_schema) if current and own_schema is not None else None


def _mysql_privileges(privileges: Sequence[_Rows]) -> tuple[bool | None, dict[str, bool], bool]:
    """``(CREATE global, {patrón de base: CREATE}, rol activo)``; global ``None`` si puede estar revocado en parte."""
    global_rows, patterns, role, partial = privileges
    everywhere: bool | None = bool(global_rows and int(global_rows[0][0]))
    if everywhere and partial and str(partial[0][1]).upper() in ("ON", "1"):
        everywhere = None
    active = bool(role) and role[0][0] is not None and str(role[0][0]).upper() != "NONE"
    return everywhere, {str(pattern): bool(int(create)) for pattern, create in patterns}, active


def _like(pattern: str, name: str) -> bool:
    """``name LIKE pattern``, con ``\\`` como escape."""
    parts = re.findall(r"\\.|.", pattern, re.DOTALL)
    regex = "".join(
        ".*" if part == "%" else "." if part == "_" else re.escape(part[1] if len(part) == 2 else part)
        for part in parts
    )
    return re.fullmatch(regex, name, re.DOTALL) is not None


def _mysql_can_create(name: str, privileges: Sequence[_Rows]) -> bool | None:
    if name.lower() in _MYSQL_VIRTUAL:
        return False
    everywhere, patterns, active_role = _mysql_privileges(privileges)
    if everywhere:
        return True
    grants = {create for pattern, create in patterns.items() if _like(pattern, name)}
    if grants == {True}:
        return True
    # con concesiones distintas para el mismo nombre solo cuenta la más concreta, que decide el servidor
    return None if everywhere is None or active_role or len(grants) > 1 else False


def build_creation_options(engine: str, results: Sequence[_Rows]) -> DatabaseCreationOptions:
    """Opciones a partir de las filas de :func:`creation_options_sql`, una lista por consulta."""
    if engine == "postgresql":
        permission, encodings, locales, ((charset, collation, version),) = results
        return DatabaseCreationOptions(
            engine,
            bool(permission and permission[0][0]),
            tuple(sorted(str(name) for (name,) in encodings if str(name) not in _PG_CLIENT_ONLY)),
            tuple(DatabaseCollation(str(name), str(owner) or None, name == collation) for name, owner in locales),
            str(charset),
            str(collation),
            int(version),
        )
    if engine == "sqlserver":
        (permissions,), collations, ((default,),) = results
        known = [value for value in permissions if value is not None]
        return DatabaseCreationOptions(
            engine,
            any(known) if known else None,
            (),
            tuple(DatabaseCollation(str(name), None, name == default) for (name,) in collations),
            None,
            str(default),
        )
    *privileges, charsets, applicability, ((charset, collation),) = results
    everywhere, patterns, active_role = _mysql_privileges(privileges)
    maybe = everywhere is None or active_role or any(patterns.values())
    defaults = {str(name): str(default) for name, default, _ in charsets}
    names = {
        # MariaDB ≥ 10.10 da el nombre completo aparte: «uca1400_ai_ci» vale para varios charsets
        (str(row[2] if len(row) > 2 and row[2] else row[0]), str(row[1]))
        for row in applicability
        if row[1] is not None
    }
    return DatabaseCreationOptions(
        engine,
        True if everywhere else None if maybe else False,
        tuple(sorted(defaults)),
        tuple(DatabaseCollation(name, owner, defaults.get(owner) == name) for name, owner in sorted(names)),
        str(charset),
        str(collation),
    )


__all__: list[str] = [
    "DatabaseCollation",
    "DatabaseCreationOptions",
    "ServerDatabase",
    "build_creation_options",
    "build_databases",
    "created_database_sql",
    "creation_options_sql",
    "databases_sql",
]
