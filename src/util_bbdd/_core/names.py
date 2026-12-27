"""Búsqueda por nombre de catálogo: primero el exacto y, si no está, el que solo difiere en mayúsculas (10.8.0)."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping


def by_any_case[T](items: Iterable[T], name_of: Callable[[T], str]) -> dict[str, T]:
    """``{nombre: objeto}`` para :func:`named`: por nombre exacto y, además, en minúsculas."""
    found = {name_of(item): item for item in items}
    return {name.lower(): item for name, item in found.items()} | found


def named[T](items: Mapping[str, T], name: str) -> T | None:
    """El objeto ``name`` de :func:`by_any_case`; si no está, el que solo difiere en mayúsculas (``emp`` y ``EMP`` de Oracle)."""
    return items.get(name, items.get(name.lower()))


__all__: list[str] = ["by_any_case", "named"]
