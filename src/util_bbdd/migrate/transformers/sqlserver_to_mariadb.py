"""Transformer SQL Server → MariaDB.

Responsabilidades:
  - Tipo de cada columna: el escritor de tipos del par (``_SOURCE_ENGINE``/``_TARGET_ENGINE``, v2 de
    TY-11), o el del planificador.
  - Verificar longitud de identificadores (max 64 chars en MariaDB).
  - Detectar char_length=-1 (MAX en SQL Server) y mapear a TEXT/LONGTEXT/LONGBLOB.
  - Marcar FKs externas (ref_table fuera del schema) con aviso.
  - Preservar la flag auto_increment (IDENTITY); MariaDBDDLEmitter emitirá AUTO_INCREMENT.
  - Poblar MigrationWarning por cada decisión no trivial.
  - Vistas: pass-through v1 (sin reescritura SQL); warning indicando revisión manual.
"""

from __future__ import annotations

from dataclasses import replace

from .._compat.identifier_rules import MAX_MARIADB_IDENTIFIER_LENGTH
from .._types.writers import WriterOptions
from ._base_transformer import BaseTransformer


class SQLServerToMariaDBTransformer(BaseTransformer):
    """Transforma IR SQL Server a IR MariaDB.

    El campo ``CanonicalColumn.source_type`` contiene el tipo fuente SQL Server
    (DATA_TYPE de INFORMATION_SCHEMA); el nombre del campo es histórico.

    Args:
        charset: Charset MariaDB de la tabla; fija la longitud máxima de ``VARCHAR`` (9.3.0).
    """

    MAX_IDENTIFIER_LENGTH = MAX_MARIADB_IDENTIFIER_LENGTH
    _TARGET_DIALECT = "MariaDB"
    _TARGET_FAMILY = "mariadb"
    _SOURCE_ENGINE = "sqlserver"
    _TARGET_ENGINE = "mariadb"

    def _writer_options(self) -> WriterOptions:
        """Opciones del escritor propio: las del constructor (R-5 de TY-11)."""
        return replace(super()._writer_options(), charset=self._charset)

    def __init__(self, charset: str = "utf8mb4") -> None:
        self._charset = charset


__all__: list[str] = ["SQLServerToMariaDBTransformer"]
