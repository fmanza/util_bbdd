"""Transformer PostgreSQL → MariaDB.

Responsabilidades:
  - Tipo de cada columna: el escritor de tipos del par (``_SOURCE_ENGINE``/``_TARGET_ENGINE``, v2 de
    TY-11), o el del planificador.
  - Verificar longitud de identificadores (max 64 chars en MariaDB).
  - Manejar CHARACTER VARYING sin límite (char_length=None) → LONGTEXT.
  - Marcar FKs externas (ref_table fuera del schema) con aviso.
  - Preservar la flag auto_increment (SERIAL); MariaDBDDLEmitter emitirá AUTO_INCREMENT.
  - Poblar MigrationWarning por cada decisión no trivial.
  - Vistas: pass-through v1 (sin reescritura SQL); warning indicando revisión manual.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace

from .._compat.identifier_rules import MAX_MARIADB_IDENTIFIER_LENGTH, check_identifier
from .._types.writers import WriterOptions
from ..ir.models import (
    CanonicalView,
    MigrationWarning,
)
from ._base_transformer import BaseTransformer


class PostgreSQLToMariaDBTransformer(BaseTransformer):
    """Transforma IR PostgreSQL a IR MariaDB.

    El campo ``CanonicalColumn.source_type`` contiene el tipo fuente PostgreSQL
    (DATA_TYPE de INFORMATION_SCHEMA en uppercase); el nombre del campo es histórico.

    Args:
        numeric_fallback: Tipo destino del ``NUMERIC`` sin precisión.
        charset: Charset MariaDB de la tabla; fija la longitud máxima de ``VARCHAR`` (9.3.0).
    """

    def __init__(self, numeric_fallback: str | None = None, charset: str = "utf8mb4") -> None:
        #: Tipo destino del ``NUMERIC`` sin precisión; ``None``: la precisión y escala de siempre (38, 10).
        self._numeric_fallback = numeric_fallback
        self._charset = charset

    MAX_IDENTIFIER_LENGTH = MAX_MARIADB_IDENTIFIER_LENGTH
    _TARGET_DIALECT = "MariaDB"
    _TARGET_FAMILY = "mariadb"
    _SOURCE_ENGINE = "postgresql"
    _TARGET_ENGINE = "mariadb"

    def _writer_options(self) -> WriterOptions:
        """Opciones del escritor propio: las del constructor (R-5 de TY-11)."""
        return replace(super()._writer_options(), numeric_fallback=self._numeric_fallback, charset=self._charset)

    def _transform_view(self, view: CanonicalView) -> CanonicalView:
        result = deepcopy(view)
        adapted_name, id_warn = check_identifier(view.name, self.MAX_IDENTIFIER_LENGTH)
        if id_warn:
            result.name = adapted_name
            result.warnings.append(
                MigrationWarning(
                    table=view.name,
                    column=None,
                    category="IDENTIFIER",
                    target_type=adapted_name,
                    message=id_warn,
                    severity="WARNING",
                )
            )
        result.warnings.append(
            MigrationWarning(
                table=view.name,
                column=None,
                category="VIEW",
                target_type="VIEW",
                code="VIEW_PASSTHROUGH",
                message=(
                    "Vista PostgreSQL emitida sin reescritura de SQL dialect-específico (v1 pass-through); "
                    "revisar manualmente funciones PostgreSQL (NOW(), CURRENT_TIMESTAMP, "
                    "COALESCE, EXTRACT, GENERATE_SERIES, etc.) para compatibilidad MariaDB"
                ),
                severity="WARNING",
            )
        )
        return result


__all__: list[str] = ["PostgreSQLToMariaDBTransformer"]
