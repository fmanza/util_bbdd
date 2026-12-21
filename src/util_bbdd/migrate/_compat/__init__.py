"""Tablas de compatibilidad entre motores de bases de datos.

Los mapas de tipos por par (``type_map_*.py``, motor de tipos v1) se retiraron en 9.4.0 (R-5 de TY-11): el tipo de cada
columna lo deciden los lectores y escritores de ``migrate/_types``.
"""

from .identifier_rules import check_identifier, find_case_insensitive_collisions, truncate_identifier

__all__: list[str] = ["check_identifier", "find_case_insensitive_collisions", "truncate_identifier"]
