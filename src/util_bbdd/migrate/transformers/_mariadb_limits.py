"""Límites de longitud de MariaDB/MySQL para el DDL de las migraciones (C-9 y § 3.3 de R-0, 9.3.0).

Medidos con MariaDB 11.4 y MySQL 8.4 en modo estricto (``.ai/sessions/2026-12-21-r0-contradicciones/scripts/
s0_limites.py``): ``CHAR``/``BINARY`` hasta 255; ``VARCHAR(n)`` hasta ``(65535 - 3) // bytes por carácter`` (16383 en
utf8mb4, 21844 en utf8mb3, 65532 en latin1) y ``VARBINARY`` hasta 65532. Por encima, error 1074 («Column length too
big»). El límite de 65535 bytes por **fila** (suma de columnas) no se comprueba aquí.
"""

from __future__ import annotations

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


__all__: list[str] = ["BIT_MAX", "FIXED_MAX", "VARBINARY_MAX", "varchar_max"]
