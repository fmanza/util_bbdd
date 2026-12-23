"""Avisos del volcado por el motor o su configuración: origen SQLite, lotes con LOB y pool de MariaDB/MySQL.

Separado de ``orchestrator`` en 9.9.2 (división de ficheros grandes) sin cambios de comportamiento.
"""

from __future__ import annotations

import logging

from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.sql import sqltypes

from util_bbdd.bulk._support.dialect import MYSQL_FAMILY

from ..metadata.reflection import TableMetadata
from ._models import DumpConfig

# Mismo logger que antes de separar este código de ``orchestrator``: los registros no cambian de nombre.
_log = logging.getLogger("util_bbdd.dump.orchestrator")


def warn_sqlite_source(source: Engine, target: Engine) -> None:
    """Advierte de un origen SQLite: sin tipos, fechas y DECIMAL no llegan como ``datetime``/``Decimal``.

    PD-07 (performance-audit de dump 2026-09-25): SQLite no tiene tipos de columna, así que el driver entrega las
    fechas como texto y los DECIMAL como ``float``. Un destino servidor convierte el texto; un destino SQLite rechaza
    las fechas como texto (``SQLite DateTime type only accepts Python datetime…``) y los DECIMAL pierden precisión.
    Desde 4.4.0 (G33) el texto ISO se convierte al leer (``DumpOrchestrator._typed_chunks``); el aviso queda por los DECIMAL y
    las fechas que no son ISO.
    """
    if source.dialect.name != "sqlite":
        return
    _log.warning(sqlite_source_message(target.dialect.name))


def sqlite_source_message(target_dialect: str) -> str:
    """Texto del aviso de origen SQLite (log de ``__init__`` y ``SQLITE_SOURCE`` de ``plan``).

    Desde 4.4.0 (G33) el texto ISO de las columnas de fecha u hora se convierte al leer; un valor que no es ISO
    llega como texto (un destino servidor lo intenta convertir; uno SQLite lo rechaza).
    """
    dates = (
        "las fechas que no están en texto ISO llegan como texto y el destino SQLite las rechaza"
        if target_dialect == "sqlite"
        else "las fechas que no están en texto ISO llegan como texto y las convierte el destino"
    )
    return (
        "Origen SQLite (sin tipos de columna): los DECIMAL se leen como float y pueden perder precisión; las "
        f"columnas DATE/DATETIME/TIME en texto ISO se convierten al leer, y {dates}."
    )


def warn_large_batch_with_lobs(cfg: DumpConfig, target: TableMetadata, batch: int, dst_tables: list[str]) -> None:
    """Advierte si el lote de escritura es alto para MariaDB/MySQL y alguna tabla destino tiene columnas LOB/JSON.

    Filas con TEXT/BLOB/JSON extensos pueden producir paquetes INSERT que superen ``max_allowed_packet`` del
    servidor (16 MB por defecto en MariaDB antiguas), con ``Lost connection to server during query`` (error 2013).
    Paso 2.3 del roadmap de dump (2026-09-26): antes se avisaba en todos los volcados a estos motores, aunque ninguna
    tabla tuviera esas columnas (sin ellas, lotes de 5000 no dieron errores).
    """
    engine = cfg.target_engine
    if engine.dialect.name not in MYSQL_FAMILY or cfg.max_chunk_bytes is not None:
        return  # con max_chunk_bytes el lote ya se acota por bytes (L2.5)
    if batch <= 1000:
        return
    lob_tables: list[str] = []
    for table in dst_tables:
        try:
            columns = target.get("columns", table)
        except SQLAlchemyError:
            continue
        if any(isinstance(col["type"], (sqltypes.Text, sqltypes.LargeBinary, sqltypes.JSON)) for col in columns):
            lob_tables.append(table)
    if not lob_tables:
        return
    _log.warning(
        "Lote de escritura de %d filas con destino %s y columnas TEXT/BLOB/JSON en %s: puede causar 'Lost "
        "connection to server during query' (max_allowed_packet excedido). Considera write_batch_size=500 o menos, "
        "o aumentar max_allowed_packet en el servidor.",
        batch,
        engine.dialect.name,
        ", ".join(lob_tables[:5]) + (f" y {len(lob_tables) - 5} más" if len(lob_tables) > 5 else ""),
    )


def warn_pool_config(engine: Engine) -> None:
    """Emite warnings si el engine MariaDB/MySQL destino carece de configuración de pool robusta.

    El driver nativo ``mariadb+mariadbconnector`` tiene casos donde ``ping()`` retorna éxito
    pero la siguiente query falla con ``InterfaceError: Server has gone away``. Mitigaciones:
    - ``pool_pre_ping=True``: SQLAlchemy verifica la conexión antes de usarla.
    - ``pool_recycle=3600``: fuerza rotación de conexiones cada hora.

    Engines creados vía ``SyncDatabaseManager.get_sqlalchemy_engine()`` ya incluyen ambas.
    """
    if engine.dialect.name not in MYSQL_FAMILY:
        return
    pre_ping: bool = getattr(engine.pool, "_pre_ping", False)
    if not pre_ping:
        _log.warning(
            "El engine destino (%s) no tiene pool_pre_ping=True. "
            "Crea el engine con create_engine(url, pool_pre_ping=True, pool_recycle=3600) "
            "o usa SyncDatabaseManager.get_sqlalchemy_engine().",
            engine.dialect.name,
        )
    recycle: int = getattr(engine.pool, "_recycle", -1)
    if recycle < 0:
        _log.warning(
            "El engine destino (%s) no tiene pool_recycle configurado. "
            "Sin rotación de conexiones, 'Server has gone away' puede ocurrir en volcados largos. "
            "Añade pool_recycle=3600 al create_engine() o usa SyncDatabaseManager.get_sqlalchemy_engine().",
            engine.dialect.name,
        )
