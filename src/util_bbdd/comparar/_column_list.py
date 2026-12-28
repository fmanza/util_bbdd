"""Listas de columnas en un solo texto, como las guardan los diffs: ``id,nombre`` (11.2.0).

Un nombre puede llevar comas, comillas o espacios en los extremos. Ese va entre comillas dobles, con las suyas duplicadas:
``"a,b",c`` son dos columnas. El resto se escribe tal cual.
"""

from __future__ import annotations

import re

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable

_ITEM: re.Pattern[str] = re.compile(r'\s*(?:"((?:[^"]|"")*)"\s*(?=,|$)|([^,]*))(?:,|$)')


def join_columns(names: Iterable[str | None] | None) -> str:
    """Los nombres separados por comas, sin los ``None`` (partes de un índice que son una expresión)."""
    return ",".join(_written(name) for name in names or () if name)


def split_columns(joined: str) -> list[str]:
    """Los nombres de un texto de :func:`join_columns`; también admite espacios después de las comas."""
    if not joined.strip():
        return []
    names: list[str] = []
    position = 0
    while position <= len(joined):
        found = _ITEM.match(joined, position)
        if found is None:  # pragma: no cover - la segunda alternativa casa con cualquier texto
            break
        quoted, plain = found.groups()
        names.append(quoted.replace('""', '"') if quoted is not None else plain.strip())
        if not found[0].endswith(",") or found.end() == position:
            break
        position = found.end()
    return names


def _written(name: str) -> str:
    if "," in name or name.startswith('"') or name != name.strip():
        return '"' + name.replace('"', '""') + '"'
    return name


__all__: list[str] = ["join_columns", "split_columns"]
