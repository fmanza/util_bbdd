"""Cuánto paralelismo admite el volcado: tablas a la vez y rangos de PK por tabla, según el pool y el motor de destino.

Separado de ``orchestrator`` en 9.9.2 (división de ficheros grandes) sin cambios de comportamiento.
"""

from __future__ import annotations

import logging

from collections.abc import Callable
from typing import Literal

from sqlalchemy import Engine

from util_bbdd.bulk import RangePartitioner
from util_bbdd.bulk._execution.parallel_planner import SINGLE_WRITER_DIALECTS, ParallelPlanner, PlanInput
from util_bbdd.bulk._support.dialect import MYSQL_FAMILY
from util_bbdd.bulk.options import ParallelOptions

from .._core.exceptions import DumpError
from ._models import DumpConfig

# Mismo logger que antes de separar este código de ``orchestrator``: los registros no cambian de nombre.
_log = logging.getLogger("util_bbdd.dump.orchestrator")


def compute_range_bounds(lo: int, hi: int, n: int) -> list[tuple[int, int, bool]]:
    """Divide [lo, hi] en hasta ``n`` rangos contiguos ``(low, high, is_last)``.

    Para rangos no finales: ``pk >= low AND pk < high`` (high exclusivo). Para el
    último: ``pk >= low AND pk <= hi`` (inclusivo). Sin solapes ni huecos.
    """
    if hi < lo:
        return []
    # Los rangos inclusivos de RangePartitioner, con el límite superior exclusivo salvo en el último (mismo SQL).
    return [
        (low, high, True) if high == hi else (low, high + 1, False)
        for low, high in RangePartitioner.partition_ranges(lo, hi, max(1, n))
    ]


class LoadLimits:
    """Topes de paralelismo de un volcado; ``pool_capacity`` da la capacidad del pool de un engine (o ``None``)."""

    def __init__(self, cfg: DumpConfig, pool_capacity: Callable[[Engine], int | None]) -> None:
        self._cfg = cfg
        self._pool_capacity = pool_capacity

    def max_workers(self, requested: int) -> int:
        """Clampa los workers a la capacidad real de pool de ambos engines.

        Devuelve ``min(requested, capacidad_origen, capacidad_destino)`` (:meth:`_known_pool_capacity`); degrada con
        warning si el pool no alcanza ``requested``. Si la capacidad no es determinable
        (pool sin ``size()``), respeta ``requested``. Con destino SQLite devuelve siempre 1.
        """
        if requested <= 1:
            return 1
        if self._single_writer_target("max_parallel_tables", requested):
            return 1
        cap = self._known_pool_capacity()
        if cap is not None and requested > cap:
            _log.warning(
                "max_parallel_tables=%d excede la capacidad del pool (%d%s); se degrada a %d. "
                "Aumenta pool_size/max_overflow para mayor paralelismo.",
                requested,
                cap,
                self._shared_note(),
                cap,
            )
            return cap
        return requested

    def range_count(self, requested: int | Literal["auto"], table_workers: int) -> int:
        """Clampa el nº de rangos para que ``table_workers * rangos`` no exceda el pool (1 con destino SQLite).

        Con ``"auto"`` devuelve el tope por tabla (``ParallelOptions().max_workers``, recortado por el pool sin avisar):
        el número de cada tabla lo decide :meth:`plan_pk_ranges` cuando se conocen sus filas. Si el motor de destino no
        gana con rangos en ningún volumen medido, devuelve 1 (sin el ``MIN/MAX`` de cada tabla) y lo dice una vez (INFO).
        """
        if requested == "auto":
            return self._auto_range_ceiling(table_workers)
        if requested <= 1:
            return 1
        if self._single_writer_target("parallel_pk_ranges", requested):
            return 1
        self._warn_slow_pk_ranges(requested)
        cap = self._known_pool_capacity()
        if cap is not None:
            allowed = max(1, cap // max(table_workers, 1))
            if requested > allowed:
                _log.warning(
                    "parallel_pk_ranges=%d con %d tablas en paralelo excede la capacidad del pool (%d%s); "
                    "se degrada a %d rangos.",
                    requested,
                    table_workers,
                    cap,
                    self._shared_note(),
                    allowed,
                )
                return allowed
        return requested

    def _auto_range_ceiling(self, table_workers: int) -> int:
        """Tope de rangos por tabla con ``parallel_pk_ranges="auto"``; 1 si el destino no gana con rangos (ver arriba)."""
        dialect: str = self._cfg.target_engine.dialect.name
        if dialect in SINGLE_WRITER_DIALECTS:
            return 1
        rule = ParallelPlanner.rule("source", dialect, "insert")
        if rule is None or rule.workers <= 1:
            reason = "sin medición" if rule is None else rule.evidence
            _log.info("parallel_pk_ranges='auto' con destino %s: sin rangos de PK (%s).", dialect, reason)
            return 1
        ceiling = ParallelOptions().max_workers
        cap = self._known_pool_capacity()
        return ceiling if cap is None else max(1, min(ceiling, cap // max(table_workers, 1)))

    def _known_pool_capacity(self) -> int | None:
        """Cargas a la vez que admiten los pools de origen y destino (``size + max_overflow``), o ``None``.

        Cada carga lee con una conexión y escribe con otra: si el pool es el mismo, caben la mitad (10.8.0). Antes se
        agotaba y las tablas quedaban en error por tiempo de espera, con el destino ya vaciado.
        """
        source = self._pool_capacity(self._cfg.source_engine)
        if source and self._cfg.read_consistency == "snapshot" and self._cfg.source_engine.dialect.name == "postgresql":
            source = max(1, source - 1)  # la conexión que guarda la foto
        capacities = [source, source if self.shares_pool() else self._pool_capacity(self._cfg.target_engine)]
        known = [c for c in capacities if c is not None and c > 0]
        if not known:
            return None
        return max(1, min(known) // 2) if self.shares_pool() else min(known)

    def shares_pool(self) -> bool:
        """``True`` si el origen y el destino sacan las conexiones del mismo pool."""
        pool = getattr(self._cfg.source_engine, "pool", None)
        return pool is not None and pool is getattr(self._cfg.target_engine, "pool", None)

    def _shared_note(self) -> str:
        return ": origen y destino lo comparten y cada carga usa dos conexiones" if self.shares_pool() else ""

    def check_shared_pool(self) -> None:
        """Con un solo pool, hacen falta al menos dos conexiones: una para leer y otra para escribir.

        No se comprueba con ``server_side_copy="auto"`` (una tabla copiada en el servidor usa una) ni en SQLite, que lee y
        escribe por la misma.

        Raises:
            DumpError: ``DUMP_POOL_TOO_SMALL``. No se ha tocado el destino.
        """
        cfg = self._cfg
        if not self.shares_pool() or cfg.server_side_copy == "auto" or cfg.target_engine.dialect.name == "sqlite":
            return
        capacity = self._pool_capacity(cfg.target_engine)
        if capacity is not None and capacity < 2:
            raise DumpError(
                "El origen y el destino comparten un pool de una sola conexión libre y cada tabla necesita dos: una para "
                "leer y otra para escribir. Aumenta pool_size o max_overflow. No se ha tocado el destino.",
                code="DUMP_POOL_TOO_SMALL",
                params={"capacity": capacity},
            )

    def plan_pk_ranges(self, src_table: str, rows: int, ceiling: int) -> int:
        """Rangos de PK de una tabla con ``parallel_pk_ranges="auto"`` (``ParallelPlanner``, cada hilo lee del origen).

        ``rows`` son las filas del origen (``COUNT(*)``) o, sin recuento, la cota ``MAX − MIN + 1``. El motivo va al log.
        """
        plan = ParallelPlanner.plan(
            PlanInput(
                dialect=self._cfg.target_engine.dialect.name,
                operation="insert",
                options=ParallelOptions(mode="auto", max_workers=max(1, ceiling)),
                rows=rows,
                workload="source",
            )
        )
        _log.info(
            "%s: %d rango(s) de PK (parallel_pk_ranges='auto', %d filas): %s",
            src_table,
            plan.workers,
            rows,
            "; ".join(plan.reasons),
        )
        return plan.workers

    def _warn_slow_pk_ranges(self, requested: int) -> None:
        """Avisa si ``parallel_pk_ranges > 1`` con destino MySQL/MariaDB, donde la carga por rangos es más lenta.

        Q4 (performance-audit de dump 2026-09-26): a 3,5M filas, 4 rangos tardan +84 % a +94 % frente a la carga
        secuencial (que solapa lectura y escritura), también con 2 y 4 GB de redo log. No se fuerza a 1: es más lento, no
        incorrecto.
        """
        dialect = self._cfg.target_engine.dialect.name
        if dialect not in MYSQL_FAMILY:
            return
        _log.warning(
            "parallel_pk_ranges=%d con destino %s: la carga por rangos de PK es más lenta que la secuencial en este "
            "motor (medido: casi el doble de tiempo a 3,5M filas). Se recomienda parallel_pk_ranges=1.",
            requested,
            dialect,
        )

    def _single_writer_target(self, option: str, requested: int) -> bool:
        """``True`` (con WARNING) si el destino admite un solo escritor a la vez (SQLite) y se pidió paralelismo.

        PD-06 (performance-audit de dump 2026-09-25): con destino SQLite, las particiones o tablas en paralelo chocaban
        con ``database is locked``; la tabla quedaba en ``error`` y a medio cargar (1,5M de 2M filas con 4 rangos).
        """
        if self._cfg.target_engine.dialect.name not in SINGLE_WRITER_DIALECTS:
            return False
        _log.warning(
            "%s=%d no se aplica con destino SQLite (admite un solo escritor a la vez); se carga sin paralelismo.",
            option,
            requested,
        )
        return True
