"""Motor de tipos de ``migrate`` (v2 de TY-11), privado: el único desde R-5 (9.4.0), que retiró los mapas de v1.

- :mod:`.canonical`: ``CanonicalType``, qué es un tipo independientemente del motor.
- :mod:`.capabilities`: ``TypeCapabilities``, qué admite cada motor destino por versión y opciones.
- :mod:`.readers`: columna del IR del origen → ``CanonicalType`` (R-2).
- :mod:`.writers`: ``CanonicalType`` → tipo de la columna destino, un escritor por destino (R-3).
- :mod:`.engine`: ``TypeWriter``, que une lector y escritor para un plan o un transformer.

El tipo lo deciden lector y escritor en los destinos de ``engine.V2_TARGETS``; MariaDB ↔ MySQL copian el tipo. La
puerta de tipos (``tests/unit/migrate/test_gate_*.py``) fija lo que dan.
"""

from .canonical import CanonicalType, TypeKind
from .capabilities import TypeCapabilities, type_capabilities

__all__: list[str] = ["CanonicalType", "TypeCapabilities", "TypeKind", "type_capabilities"]
