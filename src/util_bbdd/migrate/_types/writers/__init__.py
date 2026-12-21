"""Escritores de tipos (R-3 de TY-11): ``CanonicalType`` → tipo de la columna en el motor destino.

Un escritor por familia destino, con la misma firma (``Writer``). Cada uno decide solo el tipo de la columna (tipo,
comentario DDL, avisos de tipo y si se omite); el resto lo siguen haciendo los transformers. Los textos de v1 están en
``_messages_<destino>.py``. No importan v1 (``_compat`` ni ``transformers``).

Destinos con escritor: PostgreSQL (R-3a), SQL Server (R-3b), MariaDB/MySQL (R-3c; un solo escritor, ``"mariadb"``) y Oracle
(R-3d).
"""

from __future__ import annotations

from typing import Protocol

from ...ir.models import CanonicalColumn
from ..canonical import CanonicalType
from ..capabilities import TypeCapabilities
from . import mariadb, oracle, postgresql, sqlserver
from ._options import WriterOptions
from ._result import ColumnType


class Writer(Protocol):
    """Firma de ``write`` de cada escritor."""

    def __call__(
        self,
        canonical: CanonicalType,
        column: CanonicalColumn,
        caps: TypeCapabilities,
        options: WriterOptions,
        *,
        source_engine: str,
        table: str,
    ) -> ColumnType: ...


#: Familia destino → escritor.
WRITERS: dict[str, Writer] = {
    "postgresql": postgresql.write,
    "sqlserver": sqlserver.write,
    "mariadb": mariadb.write,
    "oracle": oracle.write,
}

__all__: list[str] = ["WRITERS", "ColumnType", "Writer", "WriterOptions"]
