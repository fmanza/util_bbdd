"""Cadenas de texto hacia Oracle: ``VARCHAR2(n CHAR)`` (TY-04, 9.1.0), común a los transformers ``* → Oracle``.

``VARCHAR2(n)`` sin calificador usa ``NLS_LENGTH_SEMANTICS`` de la sesión, ``BYTE`` por defecto: con ``AL32UTF8`` un
texto de ``n`` caracteres con tildes o eñes ocupa más de ``n`` bytes y no cabe, aunque el origen (``VARCHAR(n)`` de
PostgreSQL, MariaDB o SQL Server) lo admita. ``n CHAR`` cuenta caracteres, como el origen.
"""

from __future__ import annotations

from ..ir.models import CanonicalColumn, MigrationWarning

#: Bytes máximos de un ``VARCHAR2`` con ``MAX_STRING_SIZE=STANDARD`` (el límite que aplican los transformers).
ORACLE_VARCHAR2_MAX_BYTES: int = 4000
#: Bytes máximos de un carácter en ``AL32UTF8``: por encima de ``4000 / 4`` caracteres un valor puede no caber.
_MAX_BYTES_PER_CHAR: int = 4


def varchar2_char(table_name: str, col: CanonicalColumn, length: int) -> str:
    """``VARCHAR2(length CHAR)``; con un aviso ``INFO`` si ``length`` caracteres pueden superar 4000 bytes.

    Args:
        table_name: Tabla de la columna (para el aviso).
        col: Columna transformada; recibe el aviso en ``warnings``.
        length: Longitud en caracteres, ya acotada a 4000 por el transformer.
    """
    target = f"VARCHAR2({length} CHAR)"
    if length * _MAX_BYTES_PER_CHAR > ORACLE_VARCHAR2_MAX_BYTES:
        col.warnings.append(
            MigrationWarning(
                table=table_name,
                column=col.original_name,
                category="TYPE",
                source_type=col.source_type,
                target_type=target,
                message=(
                    f"{target}: con MAX_STRING_SIZE=STANDARD un valor no puede pasar de "
                    f"{ORACLE_VARCHAR2_MAX_BYTES} bytes; con texto multibyte caben menos de {length} caracteres"
                ),
                severity="INFO",
            )
        )
    return target


__all__: list[str] = ["ORACLE_VARCHAR2_MAX_BYTES", "varchar2_char"]
