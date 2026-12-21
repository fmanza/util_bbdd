"""``TypeWriter``: el lector del origen y el escritor del destino de un plan de ``migrate`` (v2 de TY-11).

Desde R-5 de TY-11 es el único motor de tipos: los mapas por par de v1 y ``UTIL_BBDD_TYPE_ENGINE`` se retiraron. Si la
variable sigue definida, el planificador la ignora con un aviso (``ENV_VAR``).
"""

from __future__ import annotations

from dataclasses import dataclass

from ..ir.models import CanonicalColumn
from .capabilities import TypeCapabilities, type_capabilities
from .readers import read_column
from .writers import WRITERS, ColumnType, WriterOptions

#: Variable de entorno del antiguo interruptor de v1 (retirado en R-5 de TY-11): el planificador avisa si está definida.
ENV_VAR = "UTIL_BBDD_TYPE_ENGINE"
#: Destinos con escritor de v2 (se añaden por etapa: R-3a PostgreSQL, R-3b SQL Server, R-3c MariaDB/MySQL, R-3d Oracle).
V2_TARGETS: frozenset[str] = frozenset({"postgresql", "sqlserver", "mariadb", "mysql", "oracle"})
_FAMILY = {"mysql": "mariadb"}


@dataclass(frozen=True, slots=True)
class TypeWriter:
    """Lector del origen y escritor del destino de un plan, con las capacidades y las opciones ya resueltas."""

    source_engine: str
    caps: TypeCapabilities
    options: WriterOptions

    def column_type(self, table: str, column: CanonicalColumn) -> ColumnType:
        """Tipo destino de ``column`` (columna del IR del origen de la tabla ``table``)."""
        canonical = read_column(self.source_engine, column)
        writer = WRITERS[self.caps.family]
        return writer(canonical, column, self.caps, self.options, source_engine=self.source_engine, table=table)


def type_writer(source_engine: str, target_engine: str, options: WriterOptions) -> TypeWriter | None:
    """``TypeWriter`` del par, o ``None`` con un destino fuera de ``V2_TARGETS`` o entre MariaDB y MySQL.

    MariaDB ↔ MySQL copian el tipo completo (``MySQLFamilyTransformer``): fuera de TY-11.
    """
    source, target = source_engine.strip().lower(), target_engine.strip().lower()
    if target not in V2_TARGETS:
        return None
    family = _FAMILY.get(target, target)
    if _FAMILY.get(source, source) == family:
        return None
    if family == "oracle":
        caps = type_capabilities(
            target,
            version=options.target_version,
            max_string_size=options.oracle_max_string_size,
            length_semantics=options.oracle_length_semantics,
        )
    elif family == "mariadb":
        caps = type_capabilities(target, version=options.target_version, charset=options.charset)
    else:
        caps = type_capabilities(target, version=options.target_version)
    return TypeWriter(source_engine=source, caps=caps, options=options)


__all__: list[str] = ["ENV_VAR", "V2_TARGETS", "TypeWriter", "type_writer"]
