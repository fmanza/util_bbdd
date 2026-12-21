"""Transformer SQL Server → Oracle.

Responsabilidades:
  - Tipo de cada columna: el escritor de tipos del par (``_SOURCE_ENGINE``/``_TARGET_ENGINE``, v2 de
    TY-11), o el del planificador.
  - Verificar longitud de identificadores (max 30 chars en Oracle 12.1 y anteriores).
  - Detectar char_length=-1 (MAX en SQL Server) y mapear a CLOB/BLOB según tipo.
  - Marcar FKs externas (ref_table fuera del schema) con aviso.
  - Preservar la flag auto_increment (IDENTITY) para que OracleDDLEmitter genere SEQUENCE+TRIGGER.
  - Poblar MigrationWarning por cada decisión no trivial.
  - Vistas: pass-through v1 (sin reescritura SQL); warning indicando revisión manual.
"""

from __future__ import annotations

from .._compat.identifier_rules import MAX_ORACLE_IDENTIFIER_LENGTH
from ..ir.models import (
    CanonicalFK,
    CanonicalTable,
    MigrationWarning,
)
from ._base_transformer import BaseTransformer
from ._oracle_strings import OracleTextMixin


class SQLServerToOracleTransformer(OracleTextMixin, BaseTransformer):
    """Transforma IR SQL Server a IR Oracle.

    El campo ``CanonicalColumn.source_type`` contiene el tipo fuente SQL Server
    (DATA_TYPE de INFORMATION_SCHEMA); el nombre del campo es histórico.
    """

    MAX_IDENTIFIER_LENGTH = MAX_ORACLE_IDENTIFIER_LENGTH
    _TARGET_DIALECT = "Oracle"
    _TARGET_FAMILY = "oracle"
    _SOURCE_ENGINE = "sqlserver"
    _TARGET_ENGINE = "oracle"

    def _extra_fk_warnings(self, table_name: str, fk: CanonicalFK, target_table: CanonicalTable) -> None:
        if fk.on_update and fk.on_update.upper() not in ("NO ACTION", "RESTRICT", ""):
            target_table.warnings.append(
                MigrationWarning(
                    table=table_name,
                    column=None,
                    category="FOREIGN_KEY",
                    target_type="FK (ON UPDATE ignorado)",
                    code="FK_ON_UPDATE_IGNORED",
                    message=(
                        f"FK '{fk.name}': ON UPDATE {fk.on_update} no soportado en Oracle; "
                        "la cláusula será omitida — Oracle solo soporta ON DELETE CASCADE/SET NULL"
                    ),
                    severity="WARNING",
                )
            )


__all__: list[str] = ["SQLServerToOracleTransformer"]
