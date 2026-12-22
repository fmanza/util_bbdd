"""Columnas calculadas y restricciones ``CHECK`` traducidas por el planificador (9.7.0)."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from ..ir.models import CanonicalCheck, CanonicalColumn


def generated_column(column: CanonicalColumn, quoted_name: str, target_engine: str) -> str | None:
    """Definición de una columna calculada; ``None`` si no lo es o su fórmula no se ha traducido.

    Se guarda su valor (``STORED``/``PERSISTED``) salvo en Oracle, que solo tiene columnas virtuales. MariaDB no admite
    ``NOT NULL`` en ellas.
    """
    expression = column.target_generated
    if expression is None:
        return None
    required = "" if column.nullable else " NOT NULL"
    if target_engine == "sqlserver":  # sin tipo propio: lo da el CAST
        return f"{quoted_name} AS CAST({expression} AS {column.target_type}) PERSISTED{required}"
    if target_engine == "oracle":
        return f"{quoted_name} {column.target_type} GENERATED ALWAYS AS ({expression}) VIRTUAL{required}"
    if target_engine == "postgresql":
        return f"{quoted_name} {column.target_type} GENERATED ALWAYS AS ({expression}) STORED{required}"
    return f"{quoted_name} {column.target_type} GENERATED ALWAYS AS ({expression}) STORED"


def check_constraints(checks: Iterable[CanonicalCheck], quote: Callable[[str], str]) -> list[str]:
    """``CONSTRAINT nombre CHECK (...)`` de los ``CHECK`` traducidos; sin nombre si no sirve en el destino."""
    return [
        (f"CONSTRAINT {quote(check.target_name)} " if check.target_name else "") + f"CHECK ({check.target_expression})"
        for check in checks
        if check.target_expression is not None
    ]


__all__: list[str] = ["check_constraints", "generated_column"]
