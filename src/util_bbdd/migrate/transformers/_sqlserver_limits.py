"""Límites de longitud de SQL Server para el DDL de las migraciones (C-10 y § 3.3 de R-0, 9.3.0)."""

from __future__ import annotations

from ..ir.models import CanonicalColumn, MigrationWarning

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


def mark_max(table: str, col: CanonicalColumn, new_col: CanonicalColumn, mapped: str) -> None:
    """Si ``new_col`` pasó a ``(MAX)`` porque la longitud de ``col`` no cabe, el comentario DDL y el aviso de siempre.

    El mismo texto desde Oracle, MariaDB y PostgreSQL (C-8 y C-10 de R-0, 9.3.0). No avisa el ``(MAX)`` del origen
    (``char_length == -1``) ni el de un tipo que el mapa ya lleva a ``(MAX)`` (``mapped``: ``TEXT``, ``BLOB``, ``CLOB``…),
    aunque el catálogo le dé longitud.
    """
    target = new_col.target_type
    if not target.endswith("(MAX)") or mapped.endswith("(MAX)") or not col.char_length or col.char_length < 0:
        return
    limit = VARBINARY_MAX if target.startswith(("VARBINARY", "VARCHAR(")) else NVARCHAR_MAX
    source = f"{col.source_type}({col.char_length})"
    new_col.ddl_comment = f"-- AVISO: {source} → {target} (supera el límite de SQL Server {limit})"
    too_long(table, col.name, source, target, limit, new_col.warnings)


__all__: list[str] = ["NVARCHAR_MAX", "VARBINARY_MAX", "mark_max", "too_long"]
