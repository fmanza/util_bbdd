"""Comprobación de que origen y destino del volcado son el mismo servidor, y de que no son la misma tabla (D-1, 9.6.0).

Dos URL iguales pueden llevar a servidores distintos (un túnel, un balanceador) y dos distintas al mismo, así que no se
comparan parámetros: el origen deja una marca con un nombre aleatorio y el destino comprueba si la ve.

- PostgreSQL: bloqueo consultivo de transacción. Es por base de datos, que es lo que hace falta: no hay consultas entre
  bases.
- MySQL/MariaDB: ``GET_LOCK``, por servidor.
- SQL Server: tabla temporal global (``##…``), por instancia (en Azure SQL, por base de datos).
- Oracle: sin marca posible sin permisos especiales. Misma base única, contenedor, equipo e instancia, y además el número
  de cambio (SCN) del destino entre dos lecturas del origen: el de otra base, aunque sea un clon, no coincide.
  Antes de Oracle 12 no hay contenedores: pedir ``CON_NAME`` da ORA-02003, así que no se consulta (9.9.1).
- SQLite: el mismo fichero.

Sin prueba positiva (también si falla cualquier consulta), son servidores distintos.
"""

from __future__ import annotations

import logging
import uuid

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import SQLAlchemyError

from ..bulk._support.dialect import MYSQL_FAMILY
from ._sql_utils import quote_identifier

_log = logging.getLogger("util_bbdd.dump.server_copy")

_ORACLE_IDENTITY = (
    "SELECT SYS_CONTEXT('USERENV', 'DB_UNIQUE_NAME'), {container}, "
    "SYS_CONTEXT('USERENV', 'SERVER_HOST'), SYS_CONTEXT('USERENV', 'INSTANCE_NAME'), "
    "TIMESTAMP_TO_SCN(SYSTIMESTAMP) FROM DUAL"
)

#: ``(base de datos, schema)`` actuales de la conexión; en MySQL/MariaDB, también si distingue mayúsculas en los nombres.
_CURRENT_SQL: dict[str, str] = {
    "postgresql": "SELECT NULL, current_schema(), 1",
    "mysql": "SELECT DATABASE(), NULL, @@lower_case_table_names = 0",
    "mariadb": "SELECT DATABASE(), NULL, @@lower_case_table_names = 0",
    "mssql": "SELECT DB_NAME(), SCHEMA_NAME(), 0",
    "oracle": "SELECT NULL, SYS_CONTEXT('USERENV', 'CURRENT_SCHEMA'), 0 FROM DUAL",
}


@dataclass(frozen=True)
class Location:
    """Dónde están las tablas de un lado del volcado: base de datos y schema efectivos."""

    database: str | None
    schema: str | None
    case_sensitive: bool = True

    def qualified(self, table: str, engine: Engine) -> str:
        """Nombre citado con el que otra base del mismo servidor lee ``table`` (``base.schema.tabla``)."""
        parts = [part for part in (self.database, self.schema, table) if part]
        return ".".join(quote_identifier(part, engine) for part in parts)

    def table_key(self, table: str) -> tuple[str | None, str | None, str]:
        """Clave para saber si dos nombres son la misma tabla."""
        parts = (self.database, self.schema, table)
        if self.case_sensitive:
            return parts
        return (parts[0] and parts[0].lower(), parts[1] and parts[1].lower(), table.lower())


def location(engine: Engine, schema: str | None) -> Location:
    """Base de datos y schema en los que el volcado busca las tablas de ``schema`` (``None``: el de la conexión)."""
    dialect = engine.dialect.name
    if dialect == "sqlite":
        return Location(None, schema or "main", False)
    with engine.connect() as conn:
        database, current, sensitive = conn.execute(text(_CURRENT_SQL[dialect])).one()
    if dialect in ("mysql", "mariadb"):
        return Location(schema or database, None, bool(sensitive))
    return Location(database, schema or current, bool(sensitive))


def same_family(source: str, target: str) -> bool:
    """Si los dos dialectos pueden ser el mismo servidor: a un MariaDB se llega con ``mysql`` y ``mariadb`` (DP-3)."""
    return source == target or {source, target} <= MYSQL_FAMILY


def same_server(source: Engine, target: Engine) -> bool:
    """``True`` solo si se demuestra que el destino ve las tablas del origen (ver el módulo). No lanza."""
    dialect = source.dialect.name
    if not same_family(dialect, target.dialect.name):
        return False
    if source is target:
        return True
    probe = _PROBES.get(dialect)
    if probe is None:
        return False
    try:
        return probe(source, target)
    except SQLAlchemyError as exc:
        _log.warning(
            "No se pudo comprobar si origen y destino son el mismo servidor (%s): se dan por distintos y no se detecta "
            "un volcado de una tabla sobre sí misma",
            type(exc).__name__,
        )
        return False


def _postgresql(source: Engine, target: Engine) -> bool:
    key = {"key": uuid.uuid4().int >> 66}  # 62 bits: cabe en BIGINT
    with source.begin() as marked:
        marked.execute(text("SELECT pg_advisory_xact_lock(:key)"), key).close()
        with target.begin() as conn:
            return not conn.execute(text("SELECT pg_try_advisory_xact_lock(:key)"), key).scalar()


def _mysql(source: Engine, target: Engine) -> bool:
    name = {"name": f"util_bbdd_{uuid.uuid4().hex}"}
    with source.connect() as marked:
        if marked.execute(text("SELECT GET_LOCK(:name, 0)"), name).scalar() != 1:
            return False
        try:
            with target.connect() as conn:
                return conn.execute(text("SELECT IS_USED_LOCK(:name)"), name).scalar() is not None
        finally:
            marked.execute(text("SELECT RELEASE_LOCK(:name)"), name).close()


def _mssql(source: Engine, target: Engine) -> bool:
    name = f"##util_bbdd_{uuid.uuid4().hex}"  # hexadecimal generado aquí: no hay nada que citar
    with source.connect() as marked:
        marked.execute(text(f"CREATE TABLE {name} (x INT)"))
        marked.commit()  # sin confirmar, OBJECT_ID esperaría al bloqueo de esquema
        try:
            with target.connect() as conn:
                return conn.execute(text("SELECT OBJECT_ID(:name)"), {"name": f"tempdb..{name}"}).scalar() is not None
        finally:
            marked.execute(text(f"DROP TABLE {name}"))
            marked.commit()


def _oracle_identity(conn: Connection) -> tuple[Any, ...]:
    version = conn.dialect.server_version_info
    # Sin versión se pregunta por el contenedor: dos bases del mismo servidor no deben pasar por la misma.
    container = "NULL" if version and version < (12,) else "SYS_CONTEXT('USERENV', 'CON_NAME')"
    return tuple(conn.execute(text(_ORACLE_IDENTITY.format(container=container))).one())


def _oracle(source: Engine, target: Engine) -> bool:
    with source.connect() as origin, target.connect() as conn:
        first, other, last = _oracle_identity(origin), _oracle_identity(conn), _oracle_identity(origin)
    return first[:4] == other[:4] == last[:4] and first[4] <= other[4] <= last[4]


def _sqlite(source: Engine, target: Engine) -> bool:
    def path(engine: Engine) -> Path | None:
        name = engine.url.database
        return None if not name or name == ":memory:" or name.startswith("file:") else Path(name).resolve()

    origin = path(source)
    return origin is not None and origin == path(target)


_PROBES: dict[str, Callable[[Any, Any], bool]] = {
    "postgresql": _postgresql,
    "mysql": _mysql,
    "mariadb": _mysql,
    "mssql": _mssql,
    "oracle": _oracle,
    "sqlite": _sqlite,
}


__all__: list[str] = ["Location", "location", "same_family", "same_server"]
