"""Resultado de un escritor de tipos: la decisión de tipo de una columna destino (R-3 de TY-11)."""

from __future__ import annotations

from dataclasses import dataclass

from ...ir.models import MigrationWarning


@dataclass(frozen=True, slots=True)
class ColumnType:
    """Tipo destino de una columna y lo que lo acompaña.

    Es solo la decisión de tipo (paso 3 de la cadena de R-0 § 1.2): identificadores, PK, identidad, fracciones y
    elecciones del planificador se quedan en los transformers y en el planificador.

    Attributes:
        target_type: Tipo destino (``""`` si la columna se omite).
        ddl_comment: Comentario DDL de la columna; ``None`` deja el que traiga el IR.
        warnings: Avisos de la decisión, en el orden en que v1 los añade.
        omit: La columna no se crea en el destino (``ROWID``).
    """

    target_type: str
    ddl_comment: str | None = None
    warnings: tuple[MigrationWarning, ...] = ()
    omit: bool = False


__all__: list[str] = ["ColumnType"]
