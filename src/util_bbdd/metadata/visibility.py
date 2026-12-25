"""Qué objetos de un schema puede ver el usuario de la conexión (10.5.0).

Sin permiso sobre un objeto, el catálogo no da error: da menos filas. Quien compara dos listas tiene que saber si están
completas antes de dar algo por inexistente. En PostgreSQL y SQLite lo están siempre.

- SQL Server: permisos sobre el schema (``HAS_PERMS_BY_NAME``). Un ``DENY`` sobre un objeto lo oculta aunque se tengan.
- MySQL y MariaDB: ``SHOW GRANTS``, que incluye los roles activos; ``information_schema`` no.
- Oracle: el schema propio, o los privilegios ``… ANY TABLE`` y ``… ANY PROCEDURE``, también por schema desde la 23.

Ante la duda, la lista se da por incompleta.
"""

from __future__ import annotations

import logging
import re

from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError

from .._core.exceptions import MetadataError
from .databases import _like
from .reflection import catalog_source

if TYPE_CHECKING:
    from sqlalchemy.engine import Inspector

    from .source import CatalogSource

logger: logging.Logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SchemaVisibility:
    """Lo que ve el usuario de un schema.

    Attributes:
        tables: Si ve todas las tablas y vistas.
        routines: Si ve todas las rutinas.
        hidden_fks: ``(tabla, nombre)`` de las claves foráneas que existen pero apuntan a una tabla que no ve.
    """

    tables: bool = True
    routines: bool = True
    hidden_fks: tuple[tuple[str, str], ...] = ()


#: Sin nada que comprobar, o sin saber cómo: las listas se toman por completas.
COMPLETE = SchemaVisibility()
#: No se ha podido comprobar.
UNKNOWN = SchemaVisibility(tables=False, routines=False)


# ─── SQL Server ──────────────────────────────────────────────────────────────


def _mssql_sees_all(permissions: Iterable[str]) -> str:
    # Sobre un schema que no existe da 0, como si faltara el permiso: decide el de la base
    checks = ", ".join(
        f"CASE WHEN SCHEMA_ID(:schema) IS NULL THEN HAS_PERMS_BY_NAME(QUOTENAME(DB_NAME()), 'DATABASE', '{p}') "
        f"ELSE HAS_PERMS_BY_NAME(QUOTENAME(:schema), 'SCHEMA', '{p}') END"
        for p in permissions
    )
    return (
        f"CASE WHEN 1 IN ({checks}) AND NOT EXISTS (SELECT 1 FROM sys.database_permissions WHERE state = 'D' "
        "AND ((class = 1 AND OBJECT_NAME(major_id) IS NULL) OR (class = 3 AND SCHEMA_NAME(major_id) IS NULL))) "
        "THEN 1 ELSE 0 END"
    )


_MSSQL_SQL = (
    f"SELECT {_mssql_sees_all(('VIEW DEFINITION', 'SELECT', 'INSERT', 'UPDATE', 'DELETE', 'ALTER', 'REFERENCES'))}, "
    f"{_mssql_sees_all(('VIEW DEFINITION', 'EXECUTE', 'ALTER', 'REFERENCES'))}"
)
_MSSQL_HIDDEN_FKS_SQL = (
    "SELECT OBJECT_NAME(fk.parent_object_id), fk.name FROM sys.foreign_keys fk JOIN sys.schemas s "
    "ON s.schema_id = fk.schema_id WHERE s.name = :schema AND OBJECT_NAME(fk.referenced_object_id) IS NULL"
)


def _sqlserver(source: CatalogSource, schema: str, *, foreign_keys: bool) -> SchemaVisibility:
    params = {"schema": schema}
    tables, routines = source.executor.fetch_all(_MSSQL_SQL, params)[0]
    hidden = source.executor.fetch_all(_MSSQL_HIDDEN_FKS_SQL, params) if foreign_keys else []
    return SchemaVisibility(bool(tables), bool(routines), _names(hidden))


# ─── Oracle ──────────────────────────────────────────────────────────────────

_ORACLE_USER_SQL = "SELECT SYS_CONTEXT('USERENV', 'SESSION_USER') FROM dual"
_ORACLE_PRIVILEGES_SQL = "SELECT privilege FROM session_privs"
#: Privilegios concedidos para un schema (Oracle 23)
_ORACLE_SCHEMA_PRIVILEGES_SQL = "SELECT privilege FROM session_schema_privs WHERE schema = :schema"
_ORACLE_HIDDEN_FKS_SQL = (
    "SELECT con.table_name, con.constraint_name FROM all_constraints con "
    "LEFT JOIN all_constraints ref ON ref.owner = con.r_owner AND ref.constraint_name = con.r_constraint_name "
    "WHERE con.owner = :schema AND con.constraint_type = 'R' AND ref.constraint_name IS NULL"
)
_ORACLE_TABLES = frozenset({"SELECT ANY TABLE", "READ ANY TABLE"})
_ORACLE_ROUTINES = frozenset({f"{verb} ANY PROCEDURE" for verb in ("EXECUTE", "CREATE", "ALTER", "DROP", "DEBUG")})


def _oracle(source: CatalogSource, schema: str, version: tuple[int, ...], *, foreign_keys: bool) -> SchemaVisibility:
    fetch = source.executor.fetch_all
    if str(fetch(_ORACLE_USER_SQL, {})[0][0]) == schema:
        return COMPLETE
    privileges = {str(row[0]) for row in fetch(_ORACLE_PRIVILEGES_SQL, {})}
    # Quien ve las tablas de todos los schemas no tiene FK ocultas: ahorra la consulta más cara
    foreign_keys = foreign_keys and not privileges & _ORACLE_TABLES
    if version >= (23,):
        privileges |= {str(row[0]) for row in fetch(_ORACLE_SCHEMA_PRIVILEGES_SQL, {"schema": schema})}
    hidden = fetch(_ORACLE_HIDDEN_FKS_SQL, {"schema": schema}) if foreign_keys else []
    return SchemaVisibility(bool(privileges & _ORACLE_TABLES), bool(privileges & _ORACLE_ROUTINES), _names(hidden))


# ─── MySQL y MariaDB ─────────────────────────────────────────────────────────

_MYSQL_PARTIAL_REVOKES_SQL = "SHOW VARIABLES LIKE 'partial_revokes'"
_MYSQL_TABLES = frozenset(
    {"ALL PRIVILEGES", "SELECT", "INSERT", "UPDATE", "DELETE", "CREATE", "DROP", "ALTER", "INDEX", "REFERENCES"}
)
_MYSQL_ROUTINES = frozenset(
    {"ALL PRIVILEGES", "EXECUTE", "ALTER ROUTINE", "CREATE ROUTINE", "SHOW CREATE ROUTINE"}
)  # fmt: skip
#: En todo el servidor también enseñan las rutinas
_MYSQL_ROUTINES_GLOBAL = _MYSQL_ROUTINES | {"SELECT", "SHOW_ROUTINE"}
#: Concesión global (``*.*``) o de una base; las de tablas y rutinas sueltas no dan la lista completa
_MYSQL_GRANT = re.compile(r"(GRANT|REVOKE) (.+?) ON (?:(\*)|([`\"])((?:(?!\4).|\4\4)+)\4)\.\* (?:TO|FROM) ", re.DOTALL)


def mysql_visibility(grants: Iterable[str], schema: str, *, wildcards: bool = True) -> SchemaVisibility:
    """Lo que se ve de ``schema`` según las filas de ``SHOW GRANTS``.

    Args:
        grants: Una sentencia ``GRANT`` o ``REVOKE`` por fila.
        schema: Base de datos.
        wildcards: Si ``%`` y ``_`` son comodines en el nombre de la base (no lo son con ``partial_revokes``).
    """
    everywhere: set[str] = set()
    by_pattern: dict[str, set[str]] = {}
    for grant in grants:
        match = _MYSQL_GRANT.match(grant)
        if match is None:
            continue
        action, listed, server, quote, quoted = match.groups()
        privileges = {privilege.strip() for privilege in listed.split(",")}
        if server:
            everywhere |= privileges
            continue
        pattern = quoted.replace(quote * 2, quote)
        if not (_like(pattern, schema) if wildcards else pattern == schema):
            continue
        if action == "REVOKE":
            return UNKNOWN
        by_pattern.setdefault(pattern, set()).update(privileges)

    def sees(own: frozenset[str], server: frozenset[str]) -> bool:
        # Si varias concesiones encajan con la base solo cuenta la más concreta, que decide el servidor
        return bool(everywhere & server) or (bool(by_pattern) and all(p & own for p in by_pattern.values()))

    return SchemaVisibility(sees(_MYSQL_TABLES, _MYSQL_TABLES), sees(_MYSQL_ROUTINES, _MYSQL_ROUTINES_GLOBAL))


def _mysql(source: CatalogSource, schema: str) -> SchemaVisibility:
    fetch = source.executor.fetch_all
    partial = fetch(_MYSQL_PARTIAL_REVOKES_SQL, {})  # sin filas en MariaDB
    literal = bool(partial) and str(partial[0][1]).upper() in ("ON", "1")
    return mysql_visibility((str(row[0]) for row in fetch("SHOW GRANTS", {})), schema, wildcards=not literal)


# ─────────────────────────────────────────────────────────────────────────────


def _names(rows: Iterable[tuple[Any, ...]]) -> tuple[tuple[str, str], ...]:
    return tuple((str(table), str(name)) for table, name in rows)


def schema_visibility(inspector: Inspector, schema: str | None, *, foreign_keys: bool = True) -> SchemaVisibility:
    """Qué ve de ``schema`` el usuario del ``Inspector``.

    Args:
        inspector: ``Inspector`` sobre un ``Engine`` o una ``Connection``.
        schema: Schema; ``None`` es el de por defecto de la conexión.
        foreign_keys: ``False`` no busca las claves foráneas hacia tablas ocultas (una consulta menos).

    Returns:
        :data:`COMPLETE` si el motor lo enseña todo (PostgreSQL, SQLite) o no se sabe comprobar (HSQLDB);
        :data:`UNKNOWN`, con un aviso en el log, si falla la comprobación.
    """
    if not isinstance(getattr(inspector, "bind", None), Engine | Connection):
        return COMPLETE  # Inspector simulado
    source = catalog_source(inspector)
    engine = source.dialect.name if source is not None else ""
    if source is None or engine not in ("sqlserver", "oracle", "mysql", "mariadb"):
        return COMPLETE
    try:
        owner = source.dialect.normalize_name(schema) if schema else source.current_schema()
        if engine == "sqlserver":
            return _sqlserver(source, owner, foreign_keys=foreign_keys)
        if engine == "oracle":
            version = getattr(inspector.dialect, "server_version_info", None) or ()
            return _oracle(source, owner, tuple(version), foreign_keys=foreign_keys)
        return _mysql(source, owner)
    except (SQLAlchemyError, MetadataError) as exc:
        logger.warning("No se pudo comprobar qué objetos del schema ve el usuario (%s).", type(exc).__name__)
        return UNKNOWN


__all__: list[str] = ["COMPLETE", "UNKNOWN", "SchemaVisibility", "mysql_visibility", "schema_visibility"]
