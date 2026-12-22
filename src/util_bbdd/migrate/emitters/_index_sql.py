"""``CREATE INDEX`` común a los emitters: orden, ``INCLUDE``, condición e índices que no se crean (9.7.0)."""

from __future__ import annotations

from collections.abc import Callable

from ..ir.models import CanonicalIndex
from ._trailing_comment import one_line


def create_index(index: CanonicalIndex, name: str, table: str, quote: Callable[[str], str]) -> str:
    """Sentencia de ``index`` con ``name`` y ``table`` ya entrecomillados.

    ``include`` y ``predicate`` solo llegan con valor si el destino los admite (los deja así el planificador). Un índice
    ``skipped`` sale como comentario: ``execute()`` no lo envía.
    """
    descending = index.descending or [False] * len(index.columns)
    columns = ", ".join(
        f"{quote(column)} DESC" if down else quote(column)
        for column, down in zip(index.columns, descending, strict=True)
    )
    unique = "UNIQUE " if index.unique else ""
    statement = f"CREATE {unique}INDEX {name} ON {table} ({columns})"
    if index.include:
        statement += f" INCLUDE ({', '.join(quote(column) for column in index.include)})"
    if index.predicate:
        statement += f" WHERE {index.predicate}"
    if index.skipped:
        return (
            "-- Índice único parcial no creado: el destino no admite su condición y sin ella rechazaría filas válidas\n"
            f"-- {one_line(statement)}"
        )
    return statement


__all__: list[str] = ["create_index"]
