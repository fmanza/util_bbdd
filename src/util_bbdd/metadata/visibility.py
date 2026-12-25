"""Qué objetos de un schema puede ver el usuario de la conexión (10.5.0).

Sin permiso sobre un objeto, el catálogo no da error: da menos filas. Quien compara dos listas tiene que saber si están
completas antes de dar algo por inexistente. En PostgreSQL y SQLite lo están siempre.

- SQL Server: permisos sobre el schema (``HAS_PERMS_BY_NAME``). Un ``DENY`` puede ocultar objetos aunque se tengan.
- MySQL y MariaDB: ``SHOW GRANTS``, que incluye los roles activos; ``information_schema`` no.
- Oracle: el schema propio, o los privilegios ``… ANY TABLE`` y ``… ANY PROCEDURE``, también por schema desde la 23.

Ante la duda, la lista se da por incompleta.
"""

from __future__ import annotations

import logging
import re

from collections.abc import Iterable
from dataclasses import dataclass, replace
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
        hidden_fks: ``(tabla, nombre)`` de las claves foráneas que existen pero no se leen enteras: apuntan a una tabla que
            no ve (SQL Server, Oracle) o no se conocen sus acciones (MariaDB con solo ``SELECT``).
        columns: Si ve todas las columnas de las tablas que ve. MySQL y MariaDB ocultan las que no tienen permiso.
        full_tables: Con ``columns=False``, las tablas de las que sí las ve todas.
        ignore_case: Si ``full_tables`` no distingue mayúsculas.
    """

    tables: bool = True
    routines: bool = True
    hidden_fks: tuple[tuple[str, str], ...] = ()
    columns: bool = True
    full_tables: frozenset[str] = frozenset()
    ignore_case: bool = False

    def sees_columns(self, table: str) -> bool:
        """Si ve todas las columnas de ``table``."""
        return self.columns or (table.lower() if self.ignore_case else table) in self.full_tables


#: Sin nada que comprobar, o sin saber cómo: las listas se toman por completas.
COMPLETE = SchemaVisibility()
#: No se ha podido comprobar. Las columnas se dan por completas: si no, no se compararía ninguna tabla.
UNKNOWN = SchemaVisibility(tables=False, routines=False)


# ─── SQL Server ──────────────────────────────────────────────────────────────


#: Con cualquiera de ellos sobre el schema se ven todas sus tablas y vistas
_MSSQL_TABLES = frozenset({"VIEW DEFINITION", "SELECT", "INSERT", "UPDATE", "DELETE", "ALTER", "REFERENCES"})
#: ``EXECUTE`` no enseña las funciones que devuelven tablas: hace falta también ``SELECT``
_MSSQL_ROUTINES = (
    frozenset({"VIEW DEFINITION"}),
    frozenset({"ALTER"}),
    frozenset({"REFERENCES"}),
    frozenset({"EXECUTE", "SELECT"}),
)
_MSSQL_ASKED = (*sorted(_MSSQL_TABLES), "EXECUTE")
# Sobre un schema que no existe da 0, como si faltara el permiso: decide el de la base
_MSSQL_PERMISSIONS_SQL = "SELECT " + ", ".join(
    f"CASE WHEN SCHEMA_ID(:schema) IS NULL THEN HAS_PERMS_BY_NAME(QUOTENAME(DB_NAME()), 'DATABASE', '{p}') "
    f"ELSE HAS_PERMS_BY_NAME(QUOTENAME(:schema), 'SCHEMA', '{p}') END"
    for p in _MSSQL_ASKED
)
#: ``DENY`` sobre algo que no se ve; ``DENY`` sobre el schema; y si el usuario se ve a sí mismo en el catálogo. Con un ``DENY
#: VIEW DEFINITION`` en la base o en el servidor no ve nada, tampoco ese ``DENY``. ``DATABASE_PRINCIPAL_ID`` es ``NULL`` si
#: entra por un grupo de Windows: ahí no se puede saber
_MSSQL_DENIES_SQL = (
    "SELECT SUM(CASE WHEN (class = 1 AND OBJECT_NAME(major_id) IS NULL) "
    "OR (class = 3 AND SCHEMA_NAME(major_id) IS NULL) THEN 1 ELSE 0 END), "
    "SUM(CASE WHEN class = 3 AND major_id = SCHEMA_ID(:schema) "
    "AND permission_name IN ('VIEW DEFINITION', 'CONTROL') THEN 1 ELSE 0 END), "
    "(SELECT CASE WHEN DATABASE_PRINCIPAL_ID() IS NULL THEN 1 ELSE COUNT(*) END FROM sys.database_principals "
    "WHERE principal_id = DATABASE_PRINCIPAL_ID()) FROM sys.database_permissions WHERE state = 'D'"
)
_MSSQL_HIDDEN_FKS_SQL = (
    "SELECT OBJECT_NAME(fk.parent_object_id), fk.name FROM sys.foreign_keys fk JOIN sys.schemas s "
    "ON s.schema_id = fk.schema_id WHERE s.name = :schema AND OBJECT_NAME(fk.referenced_object_id) IS NULL"
)


def _sqlserver(source: CatalogSource, schema: str, *, foreign_keys: bool) -> SchemaVisibility:
    fetch, params = source.executor.fetch_all, {"schema": schema}
    granted = {p for p, has in zip(_MSSQL_ASKED, fetch(_MSSQL_PERMISSIONS_SQL, params)[0], strict=True) if has}
    on_hidden, on_schema, sees_itself = fetch(_MSSQL_DENIES_SQL, params)[0]
    # A quien tiene VIEW DEFINITION no le afecta un DENY del schema: si lo ve, es de otro usuario
    denied = bool(on_hidden) or ("VIEW DEFINITION" not in granted and (bool(on_schema) or not sees_itself))
    hidden = fetch(_MSSQL_HIDDEN_FKS_SQL, params) if foreign_keys else []
    return SchemaVisibility(
        not denied and bool(granted & _MSSQL_TABLES),
        not denied and any(needed <= granted for needed in _MSSQL_ROUTINES),
        _names(hidden),
    )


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
_ORACLE_ROUTINES = frozenset({f"{verb} ANY PROCEDURE" for verb in ("EXECUTE", "CREATE", "ALTER", "DEBUG")})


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

_MYSQL_SETTINGS_SQL = "SHOW VARIABLES WHERE Variable_name IN ('partial_revokes', 'lower_case_table_names')"
#: Con estos se ven las columnas de una tabla; con los demás, solo la tabla
_MYSQL_COLUMNS = frozenset({"ALL PRIVILEGES", "SELECT", "INSERT", "UPDATE", "REFERENCES"})
_MYSQL_TABLES = _MYSQL_COLUMNS | {"DELETE", "CREATE", "DROP", "ALTER", "INDEX"}
_MYSQL_ROUTINES = frozenset({"ALL PRIVILEGES", "EXECUTE", "ALTER ROUTINE", "CREATE ROUTINE", "SHOW CREATE ROUTINE"})
#: En todo el servidor también enseñan las rutinas
_MYSQL_ROUTINES_GLOBAL = _MYSQL_ROUTINES | {"SELECT", "SHOW_ROUTINE"}
_NAME = r"`(?:[^`]|``)+`|\"(?:[^\"]|\"\")+\""
#: Concesión global (``*.*``), de una base o de una tabla; las de rutinas sueltas no dan la lista completa
_MYSQL_GRANT = re.compile(rf"(GRANT|REVOKE) (.+?) ON (\*|{_NAME})\.(\*|{_NAME}) (?:TO|FROM) ", re.DOTALL)
#: ``SELECT (`a`, `b`)``: solo enseña esas columnas
_MYSQL_COLUMN_GRANT = re.compile(rf"[A-Z ]+ \((?:{_NAME}|[^)`\"])*\)")
#: MariaDB solo enseña las acciones de una FK con un permiso distinto de ``SELECT``
_MARIADB_FKS_SQL = (
    "SELECT DISTINCT TABLE_NAME, CONSTRAINT_NAME FROM information_schema.KEY_COLUMN_USAGE "
    "WHERE TABLE_SCHEMA = :schema AND REFERENCED_TABLE_NAME IS NOT NULL"
)
_MARIADB_READ_FKS_SQL = (
    "SELECT TABLE_NAME, CONSTRAINT_NAME FROM information_schema.REFERENTIAL_CONSTRAINTS "
    "WHERE CONSTRAINT_SCHEMA = :schema"
)


def _unquoted(name: str) -> str:
    return name[1:-1].replace(name[0] * 2, name[0])


def mysql_visibility(
    grants: Iterable[str], schema: str, *, wildcards: bool = True, ignore_case: bool = False
) -> SchemaVisibility:
    """Lo que se ve de ``schema`` según las filas de ``SHOW GRANTS``.

    Args:
        grants: Una sentencia ``GRANT`` o ``REVOKE`` por fila.
        schema: Base de datos.
        wildcards: Si ``%`` y ``_`` son comodines en el nombre de la base (no lo son con ``partial_revokes``).
        ignore_case: Si el servidor no distingue mayúsculas en los nombres (``lower_case_table_names`` 1 o 2).
    """

    def fold(name: str) -> str:
        return name.lower() if ignore_case else name

    def is_schema(pattern: str) -> bool:
        if wildcards:
            return _like(fold(pattern), fold(schema))
        return fold(re.sub(r"\\([%_])", r"\1", pattern)) == fold(schema)

    everywhere: set[str] = set()
    revoked: set[str] = set()
    by_pattern: dict[str, set[str]] = {}
    full_tables: set[str] = set()
    for grant in grants:
        match = _MYSQL_GRANT.match(grant)
        if match is None:
            continue
        action, listed, database, table = match.groups()
        privileges = {privilege.strip() for privilege in _MYSQL_COLUMN_GRANT.sub("", listed).split(",")}
        if database == "*":
            everywhere |= privileges
        elif table != "*":
            if fold(_unquoted(database)) == fold(schema) and privileges & _MYSQL_COLUMNS:
                full_tables.add(fold(_unquoted(table)))
        elif is_schema(pattern := _unquoted(database)):
            (revoked if action == "REVOKE" else by_pattern.setdefault(pattern, set())).update(privileges)
    if "ALL PRIVILEGES" in revoked:
        everywhere.clear()
    elif revoked:
        everywhere -= {*revoked, "ALL PRIVILEGES"}
    # Si encajan varias, el servidor aplica solo la más concreta: la que no lleva comodines. Entre las demás no se sabe
    exact = [p for pattern, p in by_pattern.items() if not re.search(r"(?<!\\)[%_]", pattern)]
    applied = exact or list(by_pattern.values())

    def sees(own: frozenset[str], server: frozenset[str] | None = None) -> bool:
        return bool(everywhere & (server or own)) or (bool(applied) and all(p & own for p in applied))

    columns = sees(_MYSQL_COLUMNS)
    return SchemaVisibility(
        sees(_MYSQL_TABLES),
        sees(_MYSQL_ROUTINES, _MYSQL_ROUTINES_GLOBAL),
        columns=columns,
        full_tables=frozenset() if columns else frozenset(full_tables),
        ignore_case=ignore_case and not columns,
    )


def _mysql(source: CatalogSource, schema: str, *, mariadb: bool, foreign_keys: bool) -> SchemaVisibility:
    fetch = source.executor.fetch_all
    settings = {str(name): str(value).upper() for name, value in fetch(_MYSQL_SETTINGS_SQL, {})}
    sees = mysql_visibility(
        (str(row[0]) for row in fetch("SHOW GRANTS", {})),
        schema,
        wildcards=settings.get("partial_revokes", "OFF") not in ("ON", "1"),
        ignore_case=settings.get("lower_case_table_names", "0") != "0",
    )
    if not (mariadb and foreign_keys):
        return sees
    params = {"schema": schema}
    read = set(_names(fetch(_MARIADB_READ_FKS_SQL, params)))
    unread = [fk for fk in _names(fetch(_MARIADB_FKS_SQL, params)) if fk not in read]
    return replace(sees, hidden_fks=tuple(unread))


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
        # Un MariaDB con URL ``mysql+…`` conserva el nombre del dialecto de MySQL
        mariadb = engine == "mariadb" or bool(getattr(inspector.dialect, "is_mariadb", False))
        return _mysql(source, owner, mariadb=mariadb, foreign_keys=foreign_keys)
    except (SQLAlchemyError, MetadataError) as exc:
        logger.warning("No se pudo comprobar qué objetos del schema ve el usuario (%s).", type(exc).__name__)
        return UNKNOWN


__all__: list[str] = ["COMPLETE", "UNKNOWN", "SchemaVisibility", "mysql_visibility", "schema_visibility"]
