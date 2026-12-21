"""Interruptor del motor de tipos de ``migrate``: v1 (mapas y transformers por par) o v2 (lector y escritor).

Privado (R-3 de TY-11, D-1). ``UTIL_BBDD_TYPE_ENGINE=v2`` activa v2 en los destinos que ya tienen escritor
(``V2_TARGETS``); en el resto, y sin la variable, todo sigue en v1. El planificador lee la variable al crearse; R-4
cambiará el valor por defecto.
"""

from __future__ import annotations

import os

from dataclasses import dataclass
from typing import Literal

from ..ir.models import CanonicalColumn
from .capabilities import TypeCapabilities, type_capabilities
from .readers import read_column
from .writers import WRITERS, ColumnType, WriterOptions

TypeEngine = Literal["v1", "v2"]

#: Variable de entorno del interruptor.
ENV_VAR = "UTIL_BBDD_TYPE_ENGINE"
#: Destinos con escritor de v2 (se añaden por etapa: R-3a PostgreSQL, R-3b SQL Server, R-3c MariaDB/MySQL, R-3d Oracle).
V2_TARGETS: frozenset[str] = frozenset({"postgresql", "sqlserver", "mariadb", "mysql", "oracle"})
_FAMILY = {"mysql": "mariadb"}


def type_engine() -> TypeEngine:
    """Motor de tipos de ``UTIL_BBDD_TYPE_ENGINE``: ``"v1"`` sin la variable o vacía, ``"v2"`` con ``v2``.

    Raises:
        ValueError: Otro valor (un error al probar v2 no debe acabar en v1 sin avisar).
    """
    value = os.environ.get(ENV_VAR, "").strip().lower()
    if value in ("", "v1"):
        return "v1"
    if value == "v2":
        return "v2"
    raise ValueError(f"{ENV_VAR}={value!r} no es válido: v1 o v2")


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


def type_writer(
    engine: TypeEngine, source_engine: str, target_engine: str, options: WriterOptions
) -> TypeWriter | None:
    """``TypeWriter`` del par, o ``None`` si el plan va con v1.

    v1 con ``engine="v1"``, con un destino fuera de ``V2_TARGETS`` y entre MariaDB y MySQL (copian el tipo completo:
    fuera de TY-11).
    """
    source, target = source_engine.strip().lower(), target_engine.strip().lower()
    if engine == "v1" or target not in V2_TARGETS:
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


__all__: list[str] = ["ENV_VAR", "V2_TARGETS", "TypeEngine", "TypeWriter", "type_engine", "type_writer"]
