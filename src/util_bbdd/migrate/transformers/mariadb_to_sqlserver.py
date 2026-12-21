"""Transformer MariaDB → SQL Server.

Responsabilidades:
  - Tipo de cada columna: el escritor de tipos del par (``_SOURCE_ENGINE``/``_TARGET_ENGINE``, v2 de
    TY-11), o el del planificador.
  - Verificar longitud de identificadores (max 128 chars en SQL Server).
  - Marcar FKs externas (ref_table fuera del schema) con aviso.
  - Preservar la flag auto_increment; SQLServerDDLEmitter emitirá IDENTITY(1,1).
  - Poblar MigrationWarning por cada decisión no trivial.
  - Vistas: pass-through v1 (sin reescritura SQL); warning indicando revisión manual.
"""

from __future__ import annotations

from .._compat.identifier_rules import MAX_SQLSERVER_IDENTIFIER_LENGTH
from ._base_transformer import BaseTransformer


class MariaDBToSQLServerTransformer(BaseTransformer):
    """Transforma IR MariaDB a IR SQL Server.

    El campo ``CanonicalColumn.source_type`` contiene el tipo fuente MariaDB
    (DATA_TYPE de INFORMATION_SCHEMA); el nombre del campo es histórico.
    """

    MAX_IDENTIFIER_LENGTH = MAX_SQLSERVER_IDENTIFIER_LENGTH
    _TARGET_DIALECT = "SQL Server"
    _TARGET_FAMILY = "sqlserver"
    _SOURCE_ENGINE = "mariadb"
    _TARGET_ENGINE = "sqlserver"


__all__: list[str] = ["MariaDBToSQLServerTransformer"]
