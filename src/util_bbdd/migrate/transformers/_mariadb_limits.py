"""Límites de longitud de MariaDB/MySQL para el DDL de las migraciones (C-9 y § 3.3 de R-0, 9.3.0).

Medidos con MariaDB 11.4 y MySQL 8.4 en modo estricto (``.ai/sessions/2026-12-21-r0-contradicciones/scripts/
s0_limites.py``): ``CHAR``/``BINARY`` hasta 255; ``VARCHAR(n)`` hasta ``(65535 - 3) // bytes por carácter`` (16383 en
utf8mb4, 21844 en utf8mb3, 65532 en latin1) y ``VARBINARY`` hasta 65532. Por encima, error 1074 («Column length too
big»). El límite de 65535 bytes por **fila** (suma de columnas) no se comprueba aquí.
"""

from __future__ import annotations

from ..ir.models import CanonicalColumn, MigrationWarning

#: Longitud máxima de ``CHAR`` y ``BINARY``.
FIXED_MAX: int = 255
#: Bits máximos de ``BIT(n)`` (error 1439 por encima; medido en MariaDB 11.4 y MySQL 8.4, 9.3.0).
BIT_MAX: int = 64
#: Bytes de una fila de MariaDB/MySQL menos los 3 que el servidor reserva para la longitud y la columna.
_ROW_BYTES: int = 65535 - 3
#: Longitud máxima de ``VARBINARY``.
VARBINARY_MAX: int = _ROW_BYTES
#: Bytes por carácter de los charsets multibyte de ``charset.VALID_CHARSETS``; el resto son de 1 byte.
_BYTES_PER_CHAR: dict[str, int] = {"utf8mb4": 4, "utf8": 3, "utf8mb3": 3, "ucs2": 2, "utf16": 4, "utf32": 4}


def varchar_max(charset: str = "utf8mb4") -> int:
    """Longitud máxima de ``VARCHAR`` en caracteres con ``charset``."""
    return _ROW_BYTES // _BYTES_PER_CHAR.get(charset.lower(), 1)


def text_type(
    length: int,
    *,
    fixed: bool,
    charset: str,
    table: str,
    column: CanonicalColumn,
    warnings: list[MigrationWarning],
) -> str:
    """``CHAR(n)``/``VARCHAR(n)``, o el tipo que cabe si ``n`` supera el límite (con aviso en ``warnings``).

    Un ``CHAR(n > 255)`` pasa a ``VARCHAR(n)`` (pierde el relleno con espacios) y un texto que no cabe en ``VARCHAR``,
    a ``LONGTEXT``.
    """
    limit = varchar_max(charset)
    if fixed and length <= FIXED_MAX:
        return f"CHAR({length})"
    if not fixed and length <= limit:
        return f"VARCHAR({length})"
    target = f"VARCHAR({length})" if length <= limit else "LONGTEXT"
    kind = "CHAR" if fixed else "VARCHAR"
    limit_text = f"{FIXED_MAX}" if fixed and length <= limit else f"{limit} en {charset}"
    warnings.append(
        MigrationWarning(
            table=table,
            column=column.name,
            category="TYPE",
            source_type=column.source_type,
            target_type=target,
            message=f"{kind}({length}) supera el máximo de MariaDB/MySQL ({limit_text}); mapeado a {target}",
            severity="WARNING",
        )
    )
    return target


def binary_type(
    length: int, *, fixed: bool, table: str, column: CanonicalColumn, warnings: list[MigrationWarning]
) -> str:
    """``BINARY(n)``/``VARBINARY(n)``, o el tipo que cabe si ``n`` supera el límite (con aviso en ``warnings``)."""
    if fixed and length <= FIXED_MAX:
        return f"BINARY({length})"
    if not fixed and length <= VARBINARY_MAX:
        return f"VARBINARY({length})"
    target = f"VARBINARY({length})" if length <= VARBINARY_MAX else "LONGBLOB"
    kind = "BINARY" if fixed else "VARBINARY"
    warnings.append(
        MigrationWarning(
            table=table,
            column=column.name,
            category="TYPE",
            source_type=column.source_type,
            target_type=target,
            message=f"{kind}({length}) supera el máximo de MariaDB/MySQL; mapeado a {target}",
            severity="WARNING",
        )
    )
    return target


__all__: list[str] = ["BIT_MAX", "FIXED_MAX", "VARBINARY_MAX", "binary_type", "text_type", "varchar_max"]
