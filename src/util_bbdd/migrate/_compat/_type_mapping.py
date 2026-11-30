"""Definición única de una entrada de los mapas de tipos ``type_map_<origen>_to_<destino>.py`` (6.0.0).

Hasta 5.10.0 cada mapa tenía su propia dataclass con los mismos siete campos y otro nombre para el tipo destino
(``oracle_type``, ``pg_type``, ``ss_type``…). Los nombres de clase de cada mapa siguen existiendo como alias y los nombres
de campo antiguos, como propiedades de solo lectura (son privados de ``_compat``, pero los usan tests y transformers).
"""

from __future__ import annotations

from dataclasses import dataclass

from ..ir.models import WarningSeverity


@dataclass(frozen=True, slots=True)
class TypeMapping:
    """Mapeo de un tipo origen (sin parámetros, en mayúsculas) a su tipo destino.

    Attributes:
        source_base: Tipo origen sin parámetros (``DATA_TYPE`` en mayúsculas).
        target_type: Tipo destino base; longitud, precisión y escala las resuelve el transformer.
        warning_msg: Aviso ``TYPE`` que acompaña al mapeo (``None`` = sin aviso).
        proposals: Alternativas en texto para el aviso (las aplicables con ``type_overrides`` están en
            ``type_choices.py``).
        requires_ddl_comment: Si el DDL lleva ``ddl_comment`` junto a la columna.
        ddl_comment: Comentario DDL de la columna.
        severity: Severidad del aviso.
    """

    source_base: str
    target_type: str
    warning_msg: str | None = None
    proposals: tuple[str, ...] = ()
    requires_ddl_comment: bool = False
    ddl_comment: str | None = None
    severity: WarningSeverity = "INFO"

    # Nombres de campo hasta 5.10.0 (solo lectura)
    @property
    def oracle_base(self) -> str:
        return self.source_base

    @property
    def oracle_type(self) -> str:
        return self.target_type

    @property
    def mariadb_type(self) -> str:
        return self.target_type

    @property
    def pg_type(self) -> str:
        return self.target_type

    @property
    def sqlserver_type(self) -> str:
        return self.target_type

    @property
    def ss_type(self) -> str:
        return self.target_type


__all__: list[str] = ["TypeMapping"]
