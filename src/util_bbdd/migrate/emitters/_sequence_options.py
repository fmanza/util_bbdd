"""Opciones de una secuencia o identidad de PostgreSQL y Oracle (9.7.0)."""

from __future__ import annotations


def sequence_options(start: int | None, increment: int | None) -> str:
    """``START WITH n INCREMENT BY m``; vacío si es el valor por defecto (1 y 1).

    Los límites por defecto (mínimo 1 si crece, máximo -1 si decrece) rechazan otros inicios, que SQL Server admite
    (``IDENTITY(0,1)``): en ese caso se añade ``MINVALUE`` o ``MAXVALUE``.
    """
    first = 1 if start is None else start
    step = 1 if increment is None else increment
    if (first, step) == (1, 1):
        return ""
    options = f"START WITH {first} INCREMENT BY {step}"
    if step > 0 and first < 1:
        options += f" MINVALUE {first}"
    if step < 0 and first > -1:
        options += f" MAXVALUE {first}"
    return options


__all__: list[str] = ["sequence_options"]
