"""Motor de tipos v2 de ``migrate`` (TY-11), privado: no es API pública hasta R-4.

- :mod:`.canonical`: ``CanonicalType``, qué es un tipo independientemente del motor.
- :mod:`.capabilities`: ``TypeCapabilities``, qué admite cada motor destino por versión y opciones.

v1 (los ``type_map_*`` de ``_compat`` y los transformers por par) no lo usa todavía; la puerta de equivalencia
(``tests/unit/migrate/test_gate_*.py``) fija lo que v2 tendrá que reproducir.
"""

from .canonical import CanonicalType, TypeKind
from .capabilities import TypeCapabilities, type_capabilities

__all__: list[str] = ["CanonicalType", "TypeCapabilities", "TypeKind", "type_capabilities"]
