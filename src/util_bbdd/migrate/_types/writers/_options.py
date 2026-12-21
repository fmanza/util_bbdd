"""Opciones del planificador que usan los escritores de tipos (R-3 de TY-11)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class WriterOptions:
    """Opciones de tipos de ``MigrationPlanner``, ya resueltas para el motor destino.

    Las construye el planificador con los mismos valores que pasa hoy a los transformers de v1.

    Attributes:
        number_fallback: Tipo destino del ``NUMBER`` de Oracle sin precisión (``"DOUBLE PRECISION"``, ``"NUMERIC"``…:
            el valor de ``MigrationPlanner.number_fallback_choices(destino)``).
        numeric_fallback: Tipo destino del ``NUMERIC`` sin precisión de PostgreSQL (el de
            ``MigrationPlanner.numeric_fallback_choices(destino)``).
        int_display_width: Ancho de visualización de los enteros de MariaDB/MySQL.
        charset: Juego de caracteres de MariaDB/MySQL.
        oracle_length_semantics: ``"CHAR"`` o ``"BYTE"``.
        oracle_max_string_size: 4000 o 32767.
        target_version: Versión del destino, o ``None``.
    """

    number_fallback: str
    numeric_fallback: str
    int_display_width: int = 11
    charset: str = "utf8mb4"
    oracle_length_semantics: str = "CHAR"
    oracle_max_string_size: int = 4000
    target_version: str | None = None


__all__: list[str] = ["WriterOptions"]
