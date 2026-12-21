"""Motor de tipos v2 de ``migrate`` (TY-11), privado (módulos internos; el interruptor se documenta como respaldo).

- :mod:`.canonical`: ``CanonicalType``, qué es un tipo independientemente del motor.
- :mod:`.capabilities`: ``TypeCapabilities``, qué admite cada motor destino por versión y opciones.
- :mod:`.readers`: columna del IR del origen → ``CanonicalType`` (R-2).
- :mod:`.writers`: ``CanonicalType`` → tipo de la columna destino, un escritor por destino (R-3).
- :mod:`.engine`: interruptor ``UTIL_BBDD_TYPE_ENGINE`` (v2 por defecto desde R-4) y ``TypeWriter``, que une lector y escritor.

Con v2 (por defecto) el tipo lo deciden lector y escritor en los destinos de ``engine.V2_TARGETS``; con v1, el
respaldo hasta R-5, los transformers con los ``type_map_*`` de ``_compat``. La puerta de equivalencia (``tests/unit/migrate/test_gate_*.py``)
exige que los dos den lo mismo.
"""

from .canonical import CanonicalType, TypeKind
from .capabilities import TypeCapabilities, type_capabilities

__all__: list[str] = ["CanonicalType", "TypeCapabilities", "TypeKind", "type_capabilities"]
