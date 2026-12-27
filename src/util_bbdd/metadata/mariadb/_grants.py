"""Privilegios de un usuario de MySQL o MariaDB sobre una base de datos, a partir de ``SHOW GRANTS``.

``information_schema`` no da error si falta un permiso: devuelve menos filas. ``SHOW GRANTS`` dice si están todas, e incluye
los roles activos.
"""

from __future__ import annotations

import re

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from ..databases import _like

#: Variables que cambian cómo se leen las concesiones; ver :func:`read_settings`
SETTINGS_SQL = "SHOW VARIABLES WHERE Variable_name IN ('partial_revokes', 'lower_case_table_names')"
#: Identificador entre backticks o, con ``ANSI_QUOTES``, entre comillas dobles
NAME = r"`(?:[^`]|``)+`|\"(?:[^\"]|\"\")+\""
#: Con estos se ven las columnas de una tabla; con los demás, solo la tabla
COLUMN_PRIVILEGES = frozenset({"ALL PRIVILEGES", "SELECT", "INSERT", "UPDATE", "REFERENCES"})
#: Concesión global (``*.*``), de una base o de una tabla; las de rutinas sueltas no dan la lista completa
_GRANT = re.compile(rf"(GRANT|REVOKE) (.+?) ON (\*|{NAME})\.(\*|{NAME}) (?:TO|FROM) ", re.DOTALL)
#: ``SELECT (`a`, `b`)``: solo enseña esas columnas
_COLUMN_GRANT = re.compile(rf"[A-Z ]+ \((?:{NAME}|[^)`\"])*\)")


def unquoted(name: str) -> str:
    """Identificador sin sus comillas."""
    return name[1:-1].replace(name[0] * 2, name[0])


@dataclass(frozen=True, slots=True)
class SchemaGrants:
    """Privilegios sobre una base de datos.

    Attributes:
        everywhere: Los que valen en todo el servidor, sin los revocados para esta base.
        applied: Los de cada concesión sobre la base que puede ser la que aplica el servidor.
        full_tables: Tablas con un privilegio propio que enseña todas sus columnas.
    """

    everywhere: frozenset[str]
    applied: tuple[frozenset[str], ...]
    full_tables: frozenset[str]

    def sees(self, own: frozenset[str], server: frozenset[str] | None = None) -> bool:
        """Si tiene alguno de ``own`` sobre toda la base, o de ``server`` (por defecto, los mismos) en todo el servidor."""
        return bool(self.everywhere & (server or own)) or (bool(self.applied) and all(p & own for p in self.applied))


def read_settings(rows: Iterable[Sequence[Any]]) -> tuple[bool, bool]:
    """``(wildcards, ignore_case)`` de :func:`parse_grants` según las filas de :data:`SETTINGS_SQL`."""
    settings = {str(name): str(value).upper() for name, value in rows}
    return (
        settings.get("partial_revokes", "OFF") not in ("ON", "1"),
        settings.get("lower_case_table_names", "0") != "0",
    )


def parse_grants(
    grants: Iterable[str], schema: str, *, wildcards: bool = True, ignore_case: bool = False
) -> SchemaGrants:
    """Privilegios sobre ``schema`` según las filas de ``SHOW GRANTS``.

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
        match = _GRANT.match(grant)
        if match is None:
            continue
        action, listed, database, table = match.groups()
        privileges = {privilege.strip() for privilege in _COLUMN_GRANT.sub("", listed).split(",")}
        if database == "*":
            everywhere |= privileges
        elif table != "*":
            if fold(unquoted(database)) == fold(schema) and privileges & COLUMN_PRIVILEGES:
                full_tables.add(fold(unquoted(table)))
        elif is_schema(pattern := unquoted(database)):
            (revoked if action == "REVOKE" else by_pattern.setdefault(pattern, set())).update(privileges)
    if "ALL PRIVILEGES" in revoked:
        everywhere.clear()
    elif revoked:
        everywhere -= {*revoked, "ALL PRIVILEGES"}
    # Si encajan varias, el servidor aplica solo la más concreta: la que no lleva comodines. Entre las demás no se sabe
    exact = [p for pattern, p in by_pattern.items() if not re.search(r"(?<!\\)[%_]", pattern)]
    applied = exact or list(by_pattern.values())
    return SchemaGrants(frozenset(everywhere), tuple(frozenset(p) for p in applied), frozenset(full_tables))


__all__: list[str] = [
    "COLUMN_PRIVILEGES",
    "NAME",
    "SETTINGS_SQL",
    "SchemaGrants",
    "parse_grants",
    "read_settings",
    "unquoted",
]
