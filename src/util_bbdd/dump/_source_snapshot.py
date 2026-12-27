"""Conexiones con las que el volcado lee los datos del origen, con o sin foto única (ADR-007, 9.10.0).

Todas las lecturas de datos de la carga (recuentos, límites de PK, muestras y tablas) piden aquí su conexión:

- :class:`DirectReads` (``read_consistency="off"``): una conexión nueva cada vez, como siempre.
- :class:`SharedSnapshot` (PostgreSQL): una transacción exporta su foto y cada lector la importa; admite paralelo.
- :class:`SingleSnapshot` (MySQL, MariaDB, SQL Server, Oracle y SQLite): una sola transacción lee todas las tablas, una
  tras otra.

La foto nunca se reabre: si se pierde su conexión, las lecturas que faltan dan error.
"""

from __future__ import annotations

import logging
import threading

from collections.abc import Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import Any, Literal, NoReturn, Protocol

from sqlalchemy import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError

from .._core.exceptions import DumpError
from ..bulk._support.dialect import MYSQL_FAMILY
from ..bulk._support.pool import pool_capacity
from ..metadata import facts
from ._models import ConsistentReadMode, DumpConfig
from ._sql_utils import error_message, quote_table

_log = logging.getLogger("util_bbdd.dump.source_snapshot")

_MODES: dict[str, ConsistentReadMode] = {
    "postgresql": "shared",
    "mysql": "single",
    "mariadb": "single",
    "mssql": "single",
    "oracle": "single",
    "sqlite": "single",
}

type _Reason = Literal[
    "unsupported_engine",
    "same_file",
    "in_memory",
    "snapshot_isolation_off",
    "sys_user",
    "pool_too_small",
    "open_failed",
]


def snapshot_mode(cfg: DumpConfig) -> ConsistentReadMode | None:
    """Modo en que se leería el origen con una foto única; ``None`` con ``read_consistency="off"``."""
    return _MODES.get(cfg.source_engine.dialect.name) if cfg.read_consistency == "snapshot" else None


class SourceReads(Protocol):
    """Quién entrega las conexiones de lectura del origen."""

    @property
    def mode(self) -> ConsistentReadMode | None: ...

    def connect(self) -> AbstractContextManager[Connection]: ...

    def close(self) -> None: ...


class DirectReads:
    """``read_consistency="off"``: cada lectura abre su conexión y ve el origen en su momento."""

    mode: ConsistentReadMode | None = None

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def connect(self) -> AbstractContextManager[Connection]:
        return self._engine.connect()

    def close(self) -> None:
        """Nada que cerrar: cada lectura cierra la suya."""


class _Snapshot:
    """Base de las dos fotos: guarda la conexión que la mantiene viva y la suelta una sola vez."""

    _holder: Connection

    def close(self) -> None:
        """Termina la transacción del origen (idempotente). Un fallo al cerrar no tapa el resultado de la carga."""
        if self._holder.closed:
            return
        try:
            self._holder.close()  # deshace la transacción y devuelve la conexión
        except SQLAlchemyError as exc:
            _log.warning("No se pudo cerrar con normalidad la foto del origen: %s", error_message(exc))
            if not self._holder.closed:
                self._holder.invalidate()
                self._holder.close()


class SharedSnapshot(_Snapshot):
    """PostgreSQL: ``pg_export_snapshot()`` en una transacción y ``SET TRANSACTION SNAPSHOT`` en cada lector."""

    mode: ConsistentReadMode | None = "shared"

    def __init__(self, engine: Engine, tables: Sequence[str]) -> None:
        self._engine = engine
        self._holder = engine.connect().execution_options(isolation_level="REPEATABLE READ")
        try:
            # La conexión que guarda la foto no hace nada durante la carga: sin esto, el servidor podría cerrarla.
            self._holder.exec_driver_sql("SET LOCAL idle_in_transaction_session_timeout = 0")
            if tables:
                # Antes de la primera lectura, que es cuando se fija la foto: un TRUNCATE posterior dejaría la tabla vacía.
                self._holder.exec_driver_sql(f"LOCK TABLE {', '.join(tables)} IN ACCESS SHARE MODE")
            identifier = str(self._holder.exec_driver_sql("SELECT pg_export_snapshot()").scalar_one())
        except BaseException:
            self.close()
            raise
        self._import_sql = "SET TRANSACTION SNAPSHOT '" + identifier.replace("'", "''") + "'"

    @contextmanager
    def connect(self) -> Iterator[Connection]:
        with self._engine.connect() as raw:
            conn = raw.execution_options(isolation_level="REPEATABLE READ")
            conn.exec_driver_sql(self._import_sql)
            yield conn


class SingleSnapshot(_Snapshot):
    """Resto de motores: una transacción con la foto y todas las lecturas por su conexión, de una en una."""

    mode: ConsistentReadMode | None = "single"

    def __init__(self, engine: Engine, tables: Sequence[str]) -> None:
        self._dialect = engine.dialect.name
        self._turn = threading.RLock()
        self._holder = engine.connect()
        try:
            self._begin(tables)
            self._marker = self._transaction()
        except BaseException:
            self.close()
            raise

    def _begin(self, tables: Sequence[str]) -> None:
        """Abre la transacción y fija la foto en este momento, no en la primera lectura."""
        conn = self._holder
        if self._dialect in MYSQL_FAMILY:
            conn = self._holder = conn.execution_options(isolation_level="REPEATABLE READ")
            conn.exec_driver_sql("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
        elif self._dialect == "mssql":
            conn = self._holder = conn.execution_options(isolation_level="SNAPSHOT")
            if tables:  # SQL Server fija la foto al leer datos por primera vez, no al abrir la transacción
                conn.exec_driver_sql(f"SELECT TOP 1 1 FROM {tables[0]}").fetchall()
        elif self._dialect == "oracle":
            # Un engine en AUTOCOMMIT confirmaría tras cada sentencia y la foto se perdería sin error.
            conn = self._holder = conn.execution_options(isolation_level="READ COMMITTED")
            conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        else:
            conn.exec_driver_sql("BEGIN")
            if tables:  # como en SQL Server: BEGIN no fija nada hasta la primera lectura
                conn.exec_driver_sql(f"SELECT 1 FROM {tables[0]} LIMIT 1").fetchall()

    def _transaction(self) -> Any:
        """Identidad de la transacción abierta; cambia si el servidor la cerró por un error. ``None``: no se puede saber."""
        if self._dialect == "mssql":
            newer = (self._holder.dialect.server_version_info or (0,)) >= (13,)
            sql = f"SELECT @@TRANCOUNT, {'CURRENT_TRANSACTION_ID()' if newer else '0'}"
            return tuple(self._holder.exec_driver_sql(sql).one())
        if self._dialect == "sqlite":
            return bool(getattr(self._holder.connection.dbapi_connection, "in_transaction", True))
        return None

    @contextmanager
    def connect(self) -> Iterator[Connection]:
        with self._turn:
            if self._holder.closed or self._holder.invalidated or self._transaction() != self._marker:
                raise DumpError(
                    "Se perdió la conexión que mantenía la lectura consistente del origen: el resto de las tablas no se "
                    "lee, porque sería de otro momento.",
                    code="DUMP_CONSISTENT_READ_LOST",
                )
            yield self._holder


def _fail(cfg: DumpConfig, reason: _Reason, message: str) -> NoReturn:
    raise DumpError(
        f"read_consistency='snapshot' no se puede garantizar con el origen {cfg.source_engine.dialect.name}: {message}",
        code="DUMP_CONSISTENT_READ_UNAVAILABLE",
        params={"engine": cfg.source_engine.dialect.name, "reason": reason},
    )


def check_available(cfg: DumpConfig) -> None:
    """Comprueba lo que se puede saber sin abrir la foto; no hace nada con ``read_consistency="off"``.

    Raises:
        DumpError: ``DUMP_CONSISTENT_READ_UNAVAILABLE``, con el motor y el motivo.
    """
    if cfg.read_consistency != "snapshot":
        return
    engine = cfg.source_engine
    dialect = engine.dialect.name
    if dialect not in _MODES:
        _fail(cfg, "unsupported_engine", "el motor no está soportado.")
    if dialect == "sqlite":
        _check_sqlite(cfg)
    elif dialect == "postgresql":
        capacity = pool_capacity(engine)
        needed = (
            3 if engine.pool is cfg.target_engine.pool else 2
        )  # la que guarda la foto, la que lee y, si es el mismo, la que escribe
        if capacity is not None and capacity < needed:
            _fail(
                cfg,
                "pool_too_small",
                f"hacen falta al menos {needed} conexiones (pool_size + max_overflow) en el origen.",
            )
    elif dialect == "mssql":
        with engine.connect() as conn:
            enabled = facts.snapshot_isolation_enabled(conn)
        if not enabled:
            _fail(
                cfg,
                "snapshot_isolation_off",
                "la base de datos no tiene activada la opción ALLOW_SNAPSHOT_ISOLATION. Debe activarla su administrador.",
            )
    elif dialect == "oracle":
        with engine.connect() as conn:
            user = conn.exec_driver_sql("SELECT SYS_CONTEXT('USERENV', 'SESSION_USER') FROM DUAL").scalar()
        if user == "SYS":
            _fail(cfg, "sys_user", "Oracle no la admite con el usuario SYS.")


def _check_sqlite(cfg: DumpConfig) -> None:
    source, target = cfg.source_engine.url.database, cfg.target_engine.url.database
    if not source or source == ":memory:" or "mode=memory" in source:
        _fail(cfg, "in_memory", "la base de datos está en memoria.")
    if cfg.target_engine.dialect.name == "sqlite" and target and Path(source).resolve() == Path(target).resolve():
        _fail(cfg, "same_file", "el origen y el destino son el mismo fichero y la lectura bloquearía la escritura.")


def open_reads(cfg: DumpConfig, tables: Sequence[str]) -> SourceReads:
    """Abre las lecturas del volcado; con ``"snapshot"``, la foto queda fijada al volver.

    Raises:
        DumpError: ``DUMP_CONSISTENT_READ_UNAVAILABLE`` si la foto no se puede abrir.
    """
    mode = snapshot_mode(cfg)
    if mode is None:
        return DirectReads(cfg.source_engine)
    quoted = [quote_table(table, cfg.source_schema, cfg.source_engine) for table in tables]
    try:
        kind = SharedSnapshot if mode == "shared" else SingleSnapshot
        return kind(cfg.source_engine, quoted)
    except SQLAlchemyError as exc:
        _fail(cfg, "open_failed", error_message(exc))


__all__: list[str] = [
    "DirectReads",
    "SharedSnapshot",
    "SingleSnapshot",
    "SourceReads",
    "check_available",
    "open_reads",
    "snapshot_mode",
]
