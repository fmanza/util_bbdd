"""Límites de longitud de SQL Server para el DDL de las migraciones (C-10 y § 3.3 de R-0, 9.3.0).

Desde 9.4.0 (R-5 de TY-11) los aplica el escritor de tipos (``_types/capabilities.py``); aquí quedan las constantes.
"""

from __future__ import annotations

#: Longitud máxima de ``VARBINARY(n)``, ``BINARY(n)``, ``VARCHAR(n)`` y ``CHAR(n)``; por encima, ``(MAX)``.
VARBINARY_MAX: int = 8000
#: Longitud máxima de ``NVARCHAR(n)`` y ``NCHAR(n)``.
NVARCHAR_MAX: int = 4000


__all__: list[str] = ["NVARCHAR_MAX", "VARBINARY_MAX"]
