"""Charset y collation que tendrán las tablas de un plan en el destino, y claves que no caben con ellos (9.11.0).

El plan puede no fijar ninguno: los pone el servidor al crear la tabla. Las reglas se midieron en MariaDB 11.4 y MySQL
8.4: sin nada, los de la base; solo el charset, la collation que el servidor tiene por defecto para él; solo la
collation, el charset al que pertenece.
"""

from __future__ import annotations

import re

from collections.abc import Iterator
from typing import TYPE_CHECKING, Any, Literal

from ..metadata.model import Kind
from ..metadata.name_resolution import collation_charsets, default_collation
from .charset import BYTES_PER_CHAR, FULL_UNICODE_CHARSETS, charset_of_collation
from .ir.results import LongKey, TextOrigin, TextSettings
from .transformers._mariadb_row_size import column_cost

if TYPE_CHECKING:
    from .ir.models import CanonicalTable, MigrationPlan

_MYSQL_FAMILY = frozenset({"mariadb", "mysql"})
#: Bytes de una clave de InnoDB con página de 16 KB y filas DYNAMIC (las de por defecto).
KEY_LIMIT = 3072
_SIZED = re.compile(r"\s*(CHAR|VARCHAR|BINARY|VARBINARY)\s*\(\s*(\d+)\s*\)(?:.*CHARACTER SET\s+(\w+))?", re.IGNORECASE)
_LOB = re.compile(r"\s*(TINY|MEDIUM|LONG)?(TEXT|BLOB)\b|\s*JSON\b", re.IGNORECASE)
_SQLSERVER_TEXT = re.compile(r"\s*(VARCHAR|CHAR|TEXT)\b", re.IGNORECASE)


def _canonical(charset: str) -> str:
    return "utf8mb3" if charset.lower() == "utf8" else charset.lower()


def resolve_text_settings(plan: MigrationPlan, source: Any, schema: str) -> TextSettings:
    """Con qué charset y collation creará el servidor de ``source`` las tablas de ``plan`` en ``schema``."""
    database = source.snapshot(schema, kinds=(Kind.DATABASE,)).database()
    base_charset = None if database is None else database.charset
    base_collation = None if database is None else database.collation
    engine = plan.target_engine
    if engine in _MYSQL_FAMILY:
        return _mysql(plan, source, base_charset, base_collation)
    charset, collation, origin = base_charset, base_collation, "database"
    unicode: bool | None = None if base_charset is None else base_charset.upper() in ("UTF8", "AL32UTF8", "UTF-8")
    exists: bool | None = True
    if engine == "oracle":  # el catálogo da un criterio de orden (NLS_SORT), no la collation de las columnas
        return TextSettings(charset, None, "database", "database", exists, unicode, base_charset, None)
    chosen: str | None = getattr(plan.emitter, "_collation" if engine == "sqlserver" else "_pg_collation", None)
    if chosen is not None:
        collation, origin = chosen, "plan"
        found = collation_charsets(source, engine, chosen)
        exists = None if found is None else bool(found.get(chosen, set()) & {"*", str(base_charset)})
        if engine == "sqlserver" and exists is False:  # SQL Server no distingue mayúsculas en el nombre
            exists = any(name.casefold() == chosen.casefold() for name in found or {})
    if engine == "sqlserver":
        charset = None
        unicode = None if collation is None else collation.upper().endswith("_UTF8") or not _has_single_byte_text(plan)
    collation_origin: TextOrigin = "plan" if origin == "plan" else "database"
    return TextSettings(
        charset, collation, "database", collation_origin, exists, unicode, None if engine == "sqlserver" else base_charset,
        base_collation,
    )  # fmt: skip


def _has_single_byte_text(plan: MigrationPlan) -> bool:
    """SQL Server: si alguna columna es ``VARCHAR`` o ``CHAR``; las ``NVARCHAR`` admiten todo Unicode."""
    return any(_SQLSERVER_TEXT.match(c.target_type) and not c.omit for t in plan.tables for c in t.columns)


def _mysql(plan: MigrationPlan, source: Any, base_charset: str | None, base_collation: str | None) -> TextSettings:
    charset: str | None = getattr(plan.emitter, "_charset", None)
    collation: str | None = getattr(plan.emitter, "_collation", None)
    charset_origin: TextOrigin = "plan"
    collation_origin: TextOrigin = "plan"
    exists: bool | None = True
    if charset is None and collation is None:
        charset, collation, charset_origin, collation_origin = base_charset, base_collation, "database", "database"
    else:
        if charset is None:
            charset = charset_of_collation(collation or "")
            if charset is None:  # uca1400_*: vale para varios charsets y toma el de la base
                charset, charset_origin = base_charset, "database"
        exists = _mysql_exists(source, plan.target_engine, charset, collation)
        if collation is None:
            collation, collation_origin = (
                default_collation(source, charset or "") if exists is not False else None,
                "server",
            )
    unicode = None if charset is None else charset.lower() in FULL_UNICODE_CHARSETS
    return TextSettings(
        charset, collation, charset_origin, collation_origin, exists, unicode, base_charset, base_collation
    )


def _mysql_exists(source: Any, engine: str, charset: str | None, collation: str | None) -> bool | None:
    available = collation_charsets(source, engine)
    if not available or charset is None:
        return None
    wanted = _canonical(charset)
    if collation is None:
        return any(wanted in {_canonical(c) for c in charsets} for charsets in available.values())
    name = re.sub(r"^utf8_", "utf8mb3_", collation.lower())
    charsets = available.get(name) or available.get(collation.lower()) or set()
    return wanted in {_canonical(c) for c in charsets}


def long_keys(plan: MigrationPlan, charset: str | None) -> Iterator[LongKey]:
    """Claves e índices de ``plan`` que pasan de :data:`KEY_LIMIT` bytes; nada si no se sabe el charset.

    Args:
        plan: Plan con destino MariaDB o MySQL (en el resto no da ninguna).
        charset: Charset que tendrán las tablas.
    """
    if plan.target_engine not in _MYSQL_FAMILY or charset is None:
        return
    if str(getattr(plan.emitter, "_engine", "InnoDB")).lower() != "innodb":
        return
    from ._losses import emitted_indexes

    for table in plan.tables:
        keys = [("PRIMARY", table.primary_key, True)] if table.primary_key else []
        keys += [(i.name, i.columns, i.unique) for i in emitted_indexes(table) if not i.skipped]
        for name, columns, unique in keys:
            size = _key_size(table, columns, charset)
            if size is not None and size > KEY_LIMIT:
                automatic = {c.name.casefold() for c in table.columns if c.auto_increment}
                hashable = unique and automatic.isdisjoint(c.casefold() for c in columns)
                effect = _effect(plan.target_engine, name, unique, hashable, len(columns))
                yield LongKey(table.name, name, tuple(columns), size, KEY_LIMIT, effect)


def _effect(
    engine: str, name: str, unique: bool, hashable: bool, columns: int
) -> Literal["rejected", "truncated", "hash"]:
    """Medido en MariaDB 11.4 (con el ``sql_mode`` por defecto) y MySQL 8.4 (error 1071).

    MariaDB no admite una columna ``AUTO_INCREMENT`` en una clave ``USING HASH``.
    """
    if engine == "mysql" or name == "PRIMARY":
        return "rejected"
    if unique:
        return "hash" if hashable else "rejected"
    return "truncated" if columns == 1 else "rejected"


def _key_size(table: CanonicalTable, columns: list[str], charset: str) -> int | None:
    """Bytes de la clave; ``None`` si lleva una columna sin tamaño (``TEXT``), que se señala aparte."""
    types = {column.name.casefold(): column.target_type for column in table.columns if not column.omit}
    total = 0
    for name in columns:
        target_type = types.get(name.casefold())
        if target_type is None or _LOB.match(target_type):
            return None
        sized = _SIZED.match(target_type)
        if sized is None:
            total += column_cost(target_type, charset=charset, mysql=True).row
            continue
        binary = sized.group(1).upper().endswith("BINARY")
        own = (sized.group(3) or charset).lower()
        total += int(sized.group(2)) * (1 if binary else BYTES_PER_CHAR.get(own, 1))
    return total


__all__: list[str] = ["KEY_LIMIT", "long_keys", "resolve_text_settings"]
