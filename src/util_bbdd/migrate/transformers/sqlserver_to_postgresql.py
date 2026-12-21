"""Transformer SQL Server → PostgreSQL.

Responsabilidades:
  - Tipo de cada columna: el escritor de tipos del par (``_SOURCE_ENGINE``/``_TARGET_ENGINE``, v2 de
    TY-11), o el del planificador.
  - Verificar longitud de identificadores (max 63 chars en PostgreSQL).
  - Detectar char_length=-1 (MAX en SQL Server) y mapear a TEXT/BYTEA.
  - Marcar FKs externas (ref_table fuera del schema) con aviso.
  - Preservar la flag auto_increment (IDENTITY); PostgreSQLDDLEmitter emitirá SERIAL/BIGSERIAL.
  - Poblar MigrationWarning por cada decisión no trivial.
  - Vistas: pass-through v1 (sin reescritura SQL); warning indicando revisión manual.
"""

from __future__ import annotations

from .._compat.identifier_rules import MAX_POSTGRESQL_IDENTIFIER_LENGTH
from ._base_transformer import BaseTransformer


class SQLServerToPostgreSQLTransformer(BaseTransformer):
    """Transforma IR SQL Server a IR PostgreSQL.

    El campo ``CanonicalColumn.source_type`` contiene el tipo fuente SQL Server
    (DATA_TYPE de INFORMATION_SCHEMA); el nombre del campo es histórico.
    """

    MAX_IDENTIFIER_LENGTH = MAX_POSTGRESQL_IDENTIFIER_LENGTH
    _TARGET_DIALECT = "PostgreSQL"
    _TARGET_FAMILY = "postgresql"
    _SOURCE_ENGINE = "sqlserver"
    _TARGET_ENGINE = "postgresql"


__all__: list[str] = ["SQLServerToPostgreSQLTransformer"]
