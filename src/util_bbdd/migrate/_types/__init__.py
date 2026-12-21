"""Motor de tipos v2 de ``migrate`` (TY-11), privado: no es API pública hasta R-4.

- :mod:`.canonical`: ``CanonicalType``, qué es un tipo independientemente del motor.
- :mod:`.capabilities`: ``TypeCapabilities``, qué admite cada motor destino por versión y opciones.
- :mod:`.readers`: columna del IR del origen → ``CanonicalType`` (R-2).
- :mod:`.writers`: ``CanonicalType`` → tipo de la columna destino, un escritor por destino (R-3).
- :mod:`.engine`: interruptor ``UTIL_BBDD_TYPE_ENGINE`` (v1 por defecto) y ``TypeWriter``, que une lector y escritor.

Con v1 (por defecto) los transformers deciden el tipo con los ``type_map_*`` de ``_compat``; con v2, en los destinos
de ``engine.V2_TARGETS``, con lector y escritor. La puerta de equivalencia (``tests/unit/migrate/test_gate_*.py``)
exige que los dos den lo mismo.
"""

from .canonical import CanonicalType, TypeKind
from .capabilities import TypeCapabilities, type_capabilities

__all__: list[str] = ["CanonicalType", "TypeCapabilities", "TypeKind", "type_capabilities"]
