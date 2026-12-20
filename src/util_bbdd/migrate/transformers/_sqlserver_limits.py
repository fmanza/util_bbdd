"""Límites de longitud de SQL Server para el DDL de las migraciones (C-10 y § 3.3 de R-0, 9.3.0)."""

from __future__ import annotations

from ..ir.models import MigrationWarning

#: Longitud máxima de ``VARBINARY(n)``, ``BINARY(n)``, ``VARCHAR(n)`` y ``CHAR(n)``; por encima, ``(MAX)``.
VARBINARY_MAX: int = 8000
#: Longitud máxima de ``NVARCHAR(n)`` y ``NCHAR(n)``.
NVARCHAR_MAX: int = 4000


def too_long(table: str, column: str, source: str, target: str, limit: int, warnings: list[MigrationWarning]) -> str:
    """Devuelve ``target`` y añade a ``warnings`` el aviso de que ``source`` supera ``limit`` en SQL Server."""
    warnings.append(
        MigrationWarning(
            table=table,
            column=column,
            category="TYPE",
            source_type=source,
            target_type=target,
            message=f"{source} supera el límite de SQL Server ({limit}); mapeado a {target}",
            severity="WARNING",
        )
    )
    return target


__all__: list[str] = ["NVARCHAR_MAX", "VARBINARY_MAX", "too_long"]
