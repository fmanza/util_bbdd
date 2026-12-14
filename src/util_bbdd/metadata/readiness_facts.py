"""Hechos del catálogo para el readiness (8.0.0, D14-1): implementación de ``connection._advisory.ReadinessFacts``.

``connection`` (capa 4) declara el Protocol y no puede importar ``metadata`` (capa 5): los managers y ``BulkCrud``
pasan :class:`CatalogReadinessFacts` como fábrica (``facts=CatalogReadinessFacts``). El SQL vive en
``metadata/<motor>/`` (ADR-003). Cada método devuelve ``None`` si el dato no aplica al motor o no se puede leer.
"""

from __future__ import annotations

import logging

from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from . import facts as _facts
from .oracle.tables import fetch_default_tablespace_quota_sql
from .sqlserver.common import fetch_log_space_sql

logger: logging.Logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class LogSpace:
    """Uso del log de SQL Server (cumple ``connection._advisory.LogSpace``)."""

    used_percent: float
    percent_growth: bool


@dataclass(frozen=True, slots=True)
class TablespaceQuota:
    """Cuota de Oracle en el tablespace por defecto (cumple ``connection._advisory.TablespaceQuota``)."""

    tablespace: str
    unlimited: bool
    max_bytes: int | None
    used_bytes: int


class CatalogReadinessFacts:
    """:class:`~util_bbdd.connection._advisory.ReadinessFacts` sobre una ``Connection`` de SQLAlchemy.

    Example:
        >>> report = EngineReadinessAdvisor().assess("postgresql", params, engine=engine, facts=CatalogReadinessFacts)
    """

    def __init__(self, connection: Any) -> None:
        self._conn: Any = connection
        self._dialect: str = str(connection.dialect.name)

    def temp_tables_privilege(self) -> bool | None:
        """PostgreSQL (``TEMP``) y MySQL/MariaDB (``CREATE TEMPORARY TABLES``, ``None`` si un rol lo decide)."""
        if self._dialect not in ("postgresql", "mysql", "mariadb"):
            return None
        try:
            return _facts.temp_tables_privilege(self._conn)
        except SQLAlchemyError as exc:
            logger.debug(f"temp_tables_privilege: {type(exc).__name__}")
            return None

    def compatibility_level(self) -> int | None:
        """SQL Server: nivel de compatibilidad de la base de datos actual."""
        if self._dialect != "mssql":
            return None
        try:
            value = _facts.compatibility_level(self._conn)
        except SQLAlchemyError as exc:
            logger.debug(f"compatibility_level: {type(exc).__name__}")
            return None
        return None if value is None else int(value)

    def log_space(self) -> LogSpace | None:
        """SQL Server: uso del log y si crece en porcentaje; ``None`` sin ``VIEW DATABASE STATE``."""
        if self._dialect != "mssql":
            return None
        try:
            row = self._conn.execute(text(fetch_log_space_sql())).fetchone()
        except SQLAlchemyError as exc:
            logger.debug(f"log_space: {type(exc).__name__}")
            return None
        if row is None or row[0] is None:
            return None
        return LogSpace(used_percent=float(row[0]), percent_growth=bool(row[1]))

    def tablespace_quota(self) -> TablespaceQuota | None:
        """Oracle: cuota del usuario en su tablespace por defecto."""
        if self._dialect != "oracle":
            return None
        try:
            row = self._conn.execute(text(fetch_default_tablespace_quota_sql())).fetchone()
        except SQLAlchemyError as exc:
            logger.debug(f"tablespace_quota: {type(exc).__name__}")
            return None
        if row is None:
            return None
        max_bytes = None if row[2] is None else int(row[2])
        unlimited = bool(int(row[1] or 0)) or max_bytes == -1
        return TablespaceQuota(
            tablespace=str(row[0]),
            unlimited=unlimited,
            max_bytes=None if unlimited else max_bytes,
            used_bytes=int(row[3] or 0),
        )


__all__: list[str] = ["CatalogReadinessFacts", "LogSpace", "TablespaceQuota"]
