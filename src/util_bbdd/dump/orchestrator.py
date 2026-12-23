"""Orquestador de volcado de datos entre esquemas/bases de datos.

Punto de entrada público: ``DumpOrchestrator(config).run() → DumpResult``; vista previa sin escribir:
``DumpOrchestrator(config).plan() → DumpPlan`` (4.4.0).

Flujo (5 fases):
  1. Análisis: orden de carga topológico (FK), tablas y columnas faltantes.
  2. Desactivación de constraints en destino.
  3. Limpieza del destino (si ``truncate_target=True``).
  4. Carga de datos (best-effort, continúa ante errores).
  5. Rehabilitación de constraints + sincronización PK + informe Excel.

La documentación pública (``docs/api/dump.md``, ``docs/functional/dump_data_export.md``) y los docstrings de
``DumpConfig``/``DumpResult`` numeran las mismas etapas del 1 al 7 (introspección, análisis FK, constraints,
limpieza, carga, rehabilitación con la sincronización de PK como «Fase 6a», informe). Los comentarios y el log de
este módulo usan la agrupación en 5 fases de arriba: la «Fase 5a» del log es la «Fase 6a» de la documentación.

Nota de rendimiento: el volcado **no** ejecuta una comparación de esquemas
(``SchemaComparator``). La introspección se limita a lo imprescindible para la
carga (tablas, columnas y FKs de origen); las columnas presentes en origen y
ausentes en destino se derivan durante la carga (``TableDumpResult.skipped_columns``)
y alimentan directamente el informe Excel, evitando la cascada N+1 de comparar
índices, FKs de destino, comentarios y vistas que no intervienen en el volcado.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid

from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, Literal

import pandas as pd

from sqlalchemy import Engine, Inspector, Integer, literal, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.sql import sqltypes

from util_bbdd._core.batching import resolve_write_batch_size
from util_bbdd.audit.counters import AuditCounters
from util_bbdd.audit.events import AuditEvent
from util_bbdd.audit.readiness import ReadinessBlock
from util_bbdd.bulk import BulkCrud, ParallelBulkLoader, RangePartitioner
from util_bbdd.bulk._execution.parallel_planner import SINGLE_WRITER_DIALECTS, ParallelPlanner, PlanInput
from util_bbdd.bulk._support.dialect import MYSQL_FAMILY
from util_bbdd.bulk._support.iterables import close_if_closable
from util_bbdd.bulk._support.pool import pool_capacity
from util_bbdd.bulk._support.validation import is_generated_column
from util_bbdd.bulk.options import (
    AuditOptions,
    BatchOptions,
    BulkOptions,
    ExecutionOptions,
    ParallelOptions,
    RejectOptions,
)

from .._core.exceptions import AuditError, DumpConstraintError, DumpError, DumpPlanChangedError, DumpReportError
from .._core.i18n import Translator
from ..bulk._support.secondary_indexes import resolve_index_mode
from ..connection.performance_advisor import EngineReadinessAdvisor
from ..metadata import facts
from ..metadata.column_types import oracle_data_types
from ..metadata.reflection import (
    MetadataKind,
    TableMetadata,
    inspector_for,
    prefetch_table_metadata,
    table_names,
)
from ..metadata.row_estimates import estimate_row_counts
from ..progress import ProgressReporter
from . import _audit_summary, _fk_graph
from ._audit_events import DumpAuditEvents, DumpAuditWriter
from ._constraints import (
    _JOURNALED_DIALECTS,
    _SUPPORTED_DIALECTS as _SUPPORTED_CONSTRAINT_DIALECTS,
    JOURNAL_FILENAME,
    ConstraintManager,
    ConstraintResult,
)
from ._indexes import IndexManager
from ._models import (
    DumpAuditSummary,
    DumpConfig,
    DumpPlan,
    DumpPlanTable,
    DumpPlanWarning,
    DumpResult,
    IndexActionResult,
    PKSyncResult,
    ServerCopyStatus,
    TableDumpResult,
)
from ._same_server import Location, location, same_server
from ._server_copy import copy_table, same_dialect
from ._source_reader import (
    _PREFETCH_SOURCE_DIALECTS,
    TemporalParser,
    _execute_read as _execute_read,  # re-export (R10a): tests y llamadores previos
    _parse_temporal_text,
    _prefetch,
    _read_chunks,
    _rebatch,
    _sqlite_temporal_parsers,
)
from ._sql_utils import error_message, quote_identifier, quote_table
from ._value_policies import (
    ChunkPolicy,
    as_text,
    blocks_server_copy,
    build_chunk_policy,
    is_bfile,
    is_unsupported,
    only_for_python,
    projection,
    type_warnings,
)
from .reporters import DumpReporter

if TYPE_CHECKING:
    from ..progress import CancellationToken, ProgressCallback

_AuditCounters = AuditCounters  # contadores de auditoría del volcado (BulkCrud + ParallelLoadResult)


# Re-exportaciones para compatibilidad con importadores que usan orchestrator directamente
__all__: list[str] = ["DumpConfig", "DumpOrchestrator", "DumpResult", "TableDumpResult"]


# ---------------------------------------------------------------------------
# Orquestador principal
# ---------------------------------------------------------------------------


@dataclass
class _ReadPlan:
    """Lectura de una tabla del origen (L3.1/L3.2): proyecciones, columnas que no se leen y política de valores."""

    expressions: dict[str, str] = field(default_factory=dict)
    skip: set[str] = field(default_factory=set)
    policy: ChunkPolicy = field(default_factory=lambda: ChunkPolicy(""))
    #: Alguna columna necesita convertirse: la tabla no se puede copiar dentro del servidor.
    blocks_server_copy: bool = False


_TYPE_WARNING_CODES = frozenset(
    {"TYPE_NARROWING", "TYPE_LOB_TO_VARCHAR", "TYPE_TZ_LOSS", "TYPE_UNSUPPORTED_SOURCE", "ORACLE_EMPTY_STRING"}
)


@dataclass(frozen=True)
class _Analysis:
    """Fase 1 del volcado (tablas, orden y metadatos), común a :meth:`DumpOrchestrator.plan` y ``run``."""

    src_tables: list[str]
    dst_lower: dict[str, str]
    missing_in_dst: list[str]
    load_order: list[str]
    cycles: list[list[str]]
    src_to_dst: dict[str, str]
    effective_src_order: list[str]
    effective_dst_order: list[str]


class DumpOrchestrator:
    """Orquesta el volcado de datos de un esquema/base de datos a otro.

    Ejemplo::

        from sqlalchemy import create_engine
        from util_bbdd.dump import DumpConfig, DumpOrchestrator

        config = DumpConfig(
            source_engine=create_engine("postgresql+psycopg2://..."),
            target_engine=create_engine("mssql+pymssql://..."),
            source_schema="public",
            target_schema="dbo",
            output_dir=Path("reports"),
            truncate_target=True,  # vaciar el destino antes de cargar; por defecto (5.0.0) no se vacía
        )
        result = DumpOrchestrator(config).run()
        print(result.report)
    """

    logger: ClassVar[logging.Logger] = logging.getLogger(__name__)

    # Contadores de auditoría de los ParallelBulkLoader del volcado (se reinician en _reset_audit_tracking).
    _loader_audit: _AuditCounters
    #: Metadatos de las tablas del volcado leídos por lotes al empezar (D2, ADR-003); sin ellos, tabla a tabla.
    _src_meta: TableMetadata | None = None
    _dst_meta: TableMetadata | None = None

    def __init__(self, config: DumpConfig) -> None:
        self._cfg = config
        self._src_insp: Inspector = inspector_for(config.source_engine)
        self._dst_insp: Inspector = inspector_for(config.target_engine)
        self._src_meta = self._dst_meta = None
        self._warn_pool_config(config.target_engine)
        self._warn_sqlite_source(config.source_engine, config.target_engine)
        self._reset_audit_tracking()
        #: run_id de los eventos de ``audit_sink`` del volcado en curso (None sin destino).
        self._audit_run_id: str | None = None
        #: Escritor de ``audit_sink`` del volcado en curso y tablas cuyo evento ya se escribió (G6, 4.4.0).
        self._audit_writer: DumpAuditWriter | None = None
        self._audit_tables_written: set[str] = set()
        #: Filas estimadas del origen por tabla (``row_count_mode="estimate"``); vacío con el modo exacto.
        self._source_estimates: dict[str, int | None] = {}
        #: Origen SQLite: columnas de fecha u hora por tabla y su conversión desde texto ISO (G33, 4.4.0).
        self._temporal_parsers: dict[str, dict[str, TemporalParser]] = {}
        #: Lectura de cada tabla (L3.1/L3.2): expresión por columna, columnas omitidas y política de valores.
        self._read_plans: dict[str, _ReadPlan] = {}
        #: Origen y destino son el mismo servidor (D-1, 9.6.0): ``None`` hasta que haga falta saberlo.
        self._is_same_server: bool | None = None
        self._source_location: Location | None = None
        #: Tablas destino que se pidió vaciar y no se pudo, con el motivo: no se cargan (D-3, 9.6.0).
        self._cleanup_errors: dict[str, str] = {}
        #: Qué pasó con la copia en el servidor de cada tabla del origen.
        self._server_copy_status: dict[str, ServerCopyStatus] = {}
        #: Progreso y cancelación del ``run()`` en curso (G1, 4.4.0) y tablas terminadas / por cargar.
        self._progress = ProgressReporter("dump")
        self._tables_done = 0
        self._tables_total = 0

    # ------------------------------------------------------------------
    # Punto de entrada
    # ------------------------------------------------------------------

    def run(
        self,
        *,
        on_progress: ProgressCallback | None = None,
        cancel_token: CancellationToken | None = None,
        expected_fingerprint: str | None = None,
    ) -> DumpResult:
        """Ejecuta el volcado completo y retorna el resultado con el informe.

        ``expected_fingerprint`` (9.1.0): la :meth:`DumpPlan.fingerprint` de la vista previa revisada. Si se indica,
        ``run`` planifica una sola vez (el mismo análisis sirve para comparar y para cargar) y, si la huella cambió,
        lanza :class:`~util_bbdd.exceptions.DumpPlanChangedError` antes de escribir nada en el destino. Ahorra al
        llamador repetir ``plan()`` para comprobarlo.

        Progreso y cancelación (G1 de util_bbdd_web, 4.4.0), con el contrato de :mod:`util_bbdd.progress`, operación
        ``"dump"``: fase ``"tables"`` (un evento ``0`` de N al empezar la carga y uno por tabla terminada, con su nombre)
        y fase ``"rows"`` (uno por lote escrito de cada tabla: filas escritas de la tabla, total del ``COUNT(*)`` del
        origen o ``None`` sin ``collect_row_counts``). La cancelación se comprueba antes de desactivar constraints,
        antes de cada tabla y entre lotes; lanza ``OperationCancelledError`` **después** de reconstruir los índices y
        reactivar las constraints. La tabla en curso se deshace (salvo los lotes ya confirmados con
        ``commit_every_n_chunks``); las terminadas quedan cargadas. Con ``parallel_pk_ranges`` la carga de una tabla por
        rangos no se interrumpe a mitad: se comprueba antes de la tabla y no emite eventos ``"rows"``. Una cancelación
        que llega tras el último lote de la última tabla no interrumpe nada: el volcado termina con normalidad.

        Con ``DumpConfig.audit_sink``, escribe en él el evento de cada tabla al terminar su carga (4.4.0; antes, todos al
        final) y, al terminar (también si falla), los de las tablas sin destino, constraints, índices y contadores PK y
        un ``run`` de cierre, con el ``run_id`` del volcado (``DumpResult.audit_run_id``). Un evento de tabla que no se
        pudo escribir se reintenta al final.

        Raises:
            DumpError: Si falla el análisis inicial de carga (introspección de tablas
                de origen/destino) — un fallo no recuperable de orquestación, a
                diferencia de los fallos por tabla individual durante la carga
                (best-effort, reflejados en ``TableDumpResult.error_msg``).
            DumpReportError: Si falla la generación del informe Excel, ya terminada la carga. ``exc.result`` lleva el
                ``DumpResult`` completo (su ``report`` es la ruta prevista, sin crear).
            OperationCancelledError: Si ``cancel_token`` se canceló (``phase``: ``"tables"`` o ``"rows"``).
            DumpPlanChangedError: Si ``expected_fingerprint`` no es la huella del plan actual (no se escribe nada).
        """
        analysis: _Analysis | None = None
        if expected_fingerprint is not None:
            analysis = self._analysis()
            actual = self._plan_from(analysis).fingerprint()
            if actual != expected_fingerprint:
                raise DumpPlanChangedError(
                    "El volcado cambió desde la vista previa (tablas, columnas, orden o ciclos): repite la vista previa.",
                    expected=expected_fingerprint,
                    actual=actual,
                )
        if self._cfg.type_check == "strict":
            analysis = analysis or self._analysis()
            found = [w for w in self._plan_from(analysis).warnings if w.code in _TYPE_WARNING_CODES]
            if found:
                raise DumpError(
                    f"type_check='strict': {len(found)} aviso(s) de tipos; el primero: {found[0].table}: "
                    f"{found[0].message}",
                    code="DUMP_TYPE_CHECK_FAILED",
                    params={"warnings": len(found)},
                )
        self._progress = ProgressReporter("dump", on_progress, cancel_token, self.logger)
        sink = self._cfg.audit_sink
        self._audit_tables_written = set()
        if sink is None:
            self._audit_run_id = None
            self._audit_writer = None
            return self._run_dump(analysis)
        self._audit_run_id = uuid.uuid4().hex
        writer = self._audit_writer = DumpAuditWriter(sink)
        started = time.perf_counter()
        try:
            result = self._run_dump(analysis)
        except DumpReportError as exc:
            self._write_dump_events(writer, exc.result, exc, time.perf_counter() - started)
            raise
        except Exception as exc:
            self._write_dump_events(writer, None, exc, time.perf_counter() - started)
            raise
        self._write_dump_events(writer, result, None, time.perf_counter() - started)
        return result

    def plan(self) -> DumpPlan:
        """Vista previa del volcado sin escribir en el destino (G29 de util_bbdd_web, 4.4.0).

        Lee lo mismo que el análisis de :meth:`run` (tablas de origen y destino y FK del origen, con el mismo orden
        topológico) y las columnas de las tablas con destino. No desactiva constraints, no limpia ni carga, no cuenta
        filas y no escribe informe ni auditoría. ``plan().load_order`` es el ``DumpResult.load_order`` que daría
        ``run()`` con el mismo catálogo.

        Returns:
            El plan: orden de carga, ciclos, tablas sin destino, columnas por tabla y avisos.

        Raises:
            DumpError: Si falla la introspección de origen o destino.

        Example:
            >>> plan = DumpOrchestrator(config).plan()  # doctest: +SKIP
            >>> [w.code for w in plan.warnings]  # doctest: +SKIP
            ['MISSING_TARGET']
        """
        return self._plan_from(self._analysis())

    def _analysis(self) -> _Analysis:
        """Fase 1: tablas de origen y destino, orden topológico, ciclos y metadatos precargados."""
        src_tables, dst_lower, missing_in_dst, load_order, cycles = self._analyze_dump_phase()
        src_to_dst, effective_src_order, effective_dst_order = self._compute_load_order(
            src_tables, dst_lower, load_order
        )
        self._check_target_collisions(src_to_dst)
        self._check_not_onto_itself(src_to_dst)
        self._prefetch_metadata(effective_src_order, effective_dst_order)
        return _Analysis(
            src_tables,
            dst_lower,
            missing_in_dst,
            load_order,
            cycles,
            src_to_dst,
            effective_src_order,
            effective_dst_order,
        )

    @staticmethod
    def _check_target_collisions(src_to_dst: dict[str, str]) -> None:
        """Dos tablas del origen no pueden ir a la misma del destino: la segunda pisaría a la primera (D-7, 9.6.0)."""
        sources: dict[str, list[str]] = {}
        for src, dst in src_to_dst.items():
            sources.setdefault(dst, []).append(src)
        for dst, names in sources.items():
            if len(names) > 1:
                raise DumpError(
                    f"Las tablas {', '.join(sorted(names))} del origen van a la misma tabla del destino ({dst}): sus "
                    "nombres solo cambian en mayúsculas. Vuélcalas por separado o crea en el destino una tabla para cada una.",
                    code="DUMP_TARGET_COLLISION",
                    params={"target": dst, "tables": sorted(names)},
                )

    def _check_not_onto_itself(self, src_to_dst: dict[str, str]) -> None:
        """Origen y destino no pueden ser la misma tabla: vaciarla borraría el origen (D-1, 9.6.0)."""
        cfg = self._cfg
        if not src_to_dst or cfg.source_engine.dialect.name != cfg.target_engine.dialect.name:
            return
        try:
            origin = location(cfg.source_engine, cfg.source_schema)
            target = location(cfg.target_engine, cfg.target_schema)
        except (SQLAlchemyError, KeyError) as exc:  # KeyError: motor sin comprobación (p. ej. HSQLDB)
            self.logger.debug("Sin comprobar si origen y destino son la misma tabla: %s", exc)
            return
        self._source_location = origin
        same = sorted(src for src, dst in src_to_dst.items() if origin.table_key(src) == target.table_key(dst))
        if same and self._same_server():
            raise DumpError(
                f"El origen y el destino son la misma tabla ({', '.join(same[:5])}{'…' if len(same) > 5 else ''}): "
                "revisa la conexión o el schema de destino.",
                code="DUMP_SAME_SOURCE_AND_TARGET",
                params={"tables": same},
            )

    def _same_server(self) -> bool:
        """:func:`same_server` de este volcado, comprobado una vez."""
        if self._is_same_server is None:
            self._is_same_server = same_server(self._cfg.source_engine, self._cfg.target_engine)
        return self._is_same_server

    def _outside_children(self, tables: Sequence[str]) -> dict[str, list[str]]:
        """Tablas de ``tables`` (destino) con hijas por FK que no están entre ellas: ``{tabla: [hijas]}`` (D-4, 9.6.0)."""
        inside = {t.lower() for t in tables}
        found: dict[str, list[str]] = {}
        for child, parent, same_schema in self._target_fk_edges():
            if parent.lower() in inside and not (same_schema and child.split(".")[-1].lower() in inside):
                found.setdefault(parent.lower(), []).append(child)
        return {t: sorted(found[t.lower()]) for t in tables if t.lower() in found}

    def _target_fk_edges(self) -> list[tuple[str, str, bool]]:
        """``[(hija, referenciada, si la hija es del schema destino)]`` de las FK hacia el schema destino; ``[]`` si falla."""
        cfg = self._cfg
        dialect = cfg.target_engine.dialect.name
        try:
            if dialect not in _SUPPORTED_CONSTRAINT_DIALECTS:
                referred = _fk_graph.referred_tables(
                    table_names(self._dst_insp, cfg.target_schema), self._dst_insp, cfg.target_schema
                )
                return [(child, parent, True) for child, parents in referred.items() for parent in parents if parent]
            here = location(cfg.target_engine, cfg.target_schema)
            schema = (here.schema or here.database or "").lower()
            with cfg.target_engine.connect() as conn:
                edges = facts.schema_fk_edges(conn, cfg.target_schema)
        except SQLAlchemyError as exc:
            self.logger.warning("No se pudo comprobar si hay tablas hijas fuera del volcado: %s", error_message(exc))
            return []
        return [
            (child if owner.lower() == schema else f"{owner}.{child}", parent, owner.lower() == schema)
            for owner, child, parent in edges
        ]

    def _outside_children_warnings(self, analysis: _Analysis) -> list[DumpPlanWarning]:
        """Avisos ``TRUNCATE_OUTSIDE_CHILDREN`` del plan (D-4, 9.6.0)."""
        if not self._cfg.truncate_target:
            return []
        source_of = {dst: src for src, dst in analysis.src_to_dst.items()}
        dialect = self._cfg.target_engine.dialect.name
        effect = (
            "si se vacía, sus filas quedan huérfanas"
            if dialect in MYSQL_FAMILY or dialect == "sqlite"
            else "el destino puede no dejar vaciarla y entonces no se carga"
        )
        return [
            DumpPlanWarning(
                "TRUNCATE_OUTSIDE_CHILDREN",
                f"Tablas del destino que no se vuelcan y dependen de ella por FK: {', '.join(children)}; {effect}.",
                source_of.get(table, table),
            )
            for table, children in self._outside_children(analysis.effective_dst_order).items()
        ]

    def _plan_from(self, analysis: _Analysis) -> DumpPlan:
        """:meth:`plan` sobre un análisis ya hecho."""
        cfg = self._cfg
        src_tables, missing_in_dst, load_order, cycles = (
            analysis.src_tables,
            analysis.missing_in_dst,
            analysis.load_order,
            analysis.cycles,
        )
        src_to_dst, effective_src_order = analysis.src_to_dst, analysis.effective_src_order
        in_cycle = {t for group in cycles for t in group}
        position_of = {t: i for i, t in enumerate(effective_src_order)}
        warnings: list[DumpPlanWarning] = []
        try:
            referred = _fk_graph.referred_tables(src_tables, self._src_insp, cfg.source_schema)
            inside = {t.lower() for t in src_tables}
            tables = tuple(
                self._plan_table(
                    t, src_to_dst.get(t), position_of.get(t, -1), t in in_cycle, referred.get(t, []), inside, warnings
                )
                for t in load_order
            )
        except SQLAlchemyError as exc:
            raise DumpError(f"Error analizando columnas de origen/destino para el volcado: {exc}") from exc
        warnings.extend(
            DumpPlanWarning("FK_CYCLE", f"Tablas con FK circular (se cargan al final): {', '.join(group)}.")
            for group in cycles
        )
        warnings.extend(self._outside_children_warnings(analysis))
        dialect = cfg.target_engine.dialect.name
        constraints_managed = dialect in _SUPPORTED_CONSTRAINT_DIALECTS
        if not constraints_managed:
            warnings.append(
                DumpPlanWarning(
                    "CONSTRAINTS_NOT_MANAGED",
                    f"El destino {dialect} no admite desactivar constraints: se carga con ellas activas.",
                )
            )
        if cfg.source_engine.dialect.name == "sqlite":
            warnings.append(DumpPlanWarning("SQLITE_SOURCE", DumpOrchestrator._sqlite_source_message(dialect)))
        return DumpPlan(
            load_order=load_order,
            cycles=cycles,
            missing_target=missing_in_dst,
            tables=tables,
            warnings=tuple(warnings),
            constraints_managed=constraints_managed,
        )

    def _plan_table(
        self,
        src_table: str,
        dst_table: str | None,
        position: int,
        in_cycle: bool,
        referred: list[str],
        inside: set[str],
        warnings: list[DumpPlanWarning],
    ) -> DumpPlanTable:
        """Entrada de :meth:`plan` para una tabla; añade a ``warnings`` los avisos de la tabla.

        ``referred`` son las tablas a las que apunta por FK e ``inside``, las del volcado en minúsculas.
        """
        outside = tuple(sorted({r for r in referred if r and r.lower() not in inside}))
        if outside:
            warnings.append(
                DumpPlanWarning(
                    "OUTSIDE_REFERENCES",
                    f"Tiene FK hacia tablas que no se vuelcan (sus filas deben existir en el destino): "
                    f"{', '.join(outside)}.",
                    src_table,
                )
            )
        if dst_table is None:
            warnings.append(
                DumpPlanWarning("MISSING_TARGET", "La tabla no existe en el destino: no se carga.", src_table)
            )
            return DumpPlanTable(src_table, None, position, in_cycle, outside_references=outside)
        common, skipped, name_map = self._common_columns(src_table, dst_table)
        generated = self._generated_target_columns(src_table, dst_table)
        if self._cfg.type_check != "off":
            warnings.extend(self._type_check_warnings(src_table, dst_table, common, name_map))
        source_lower = {c.lower() for c in common + skipped + generated}
        required = tuple(
            c["name"]
            for c in self._side_meta("dst").get("columns", dst_table)
            if c["name"].lower() not in source_lower and DumpOrchestrator._is_required(c)
        )
        if not common:
            warnings.append(
                DumpPlanWarning(
                    "NO_COMMON_COLUMNS", "Ninguna columna del origen existe en el destino: no se carga.", src_table
                )
            )
        elif skipped:
            warnings.append(
                DumpPlanWarning(
                    "SKIPPED_COLUMNS",
                    f"Columnas del origen sin destino (no se copian): {', '.join(skipped)}.",
                    src_table,
                )
            )
        if generated:
            warnings.append(
                DumpPlanWarning(
                    "GENERATED_TARGET_COLUMNS",
                    f"Columnas que calcula el motor en el destino (no se copian): {', '.join(generated)}.",
                    src_table,
                )
            )
        if required and common:
            warnings.append(
                DumpPlanWarning(
                    "REQUIRED_TARGET_COLUMNS",
                    f"Columnas obligatorias del destino que el origen no tiene (la carga fallará): {', '.join(required)}.",
                    src_table,
                )
            )
        return DumpPlanTable(src_table, dst_table, position, in_cycle, tuple(skipped), required, outside)

    @staticmethod
    def _is_required(column: Any) -> bool:
        """Columna del destino que necesita un valor en cada INSERT: sin nulos, sin valor por defecto y no generada."""
        return (
            not column.get("nullable", True)
            and column.get("default") is None
            and column.get("autoincrement") is not True
            and not column.get("identity")
            and not column.get("computed")
        )

    def _init_dump_run(self) -> tuple[Path, Path | None, datetime]:
        """Inicializa paths y auditoría para el volcado."""
        cfg = self._cfg
        output_dir: Path = cfg.output_dir  # Path por DumpConfig (PathField, T-09); antes se revalidaba aquí
        bulk_audit_path: Path | None = cfg.bulk_audit_path
        dump_inicio = datetime.now()
        self._reset_audit_tracking()
        # 3.4 (PF-08): tamaño del CSV de auditoría al empezar; el resumen solo lee lo añadido desde aquí.
        self._audit_start_offset = DumpOrchestrator._file_size(bulk_audit_path)
        self._audit_start_identity = DumpOrchestrator._file_identity(bulk_audit_path)
        if bulk_audit_path is None and cfg.audit_sink is None:
            # M-4 (audit-code de ParallelBulkLoader 2026-09-25): un aviso por volcado, no uno por BulkCrud creada.
            self.logger.info("Auditoría bulk deshabilitada en el volcado (bulk_audit_path=None).")
        return output_dir, bulk_audit_path, dump_inicio

    def _engine_readiness(self) -> list[ReadinessBlock]:
        """Condiciones de origen y destino (``EngineReadinessAdvisor``) para la hoja «Condiciones del motor».

        Se verifican al empezar, una vez por engine en el proceso: el ``BulkCrud`` del destino reutiliza la verificación
        y no la repite. Nunca lanza: un motor que no se puede verificar sale con su aviso y el volcado sigue.
        """
        cfg = self._cfg
        tr = Translator(cfg.locale)
        roles: list[tuple[str, Engine]] = (
            [(tr.t("dump.role.source_and_target"), cfg.target_engine)]
            if cfg.source_engine is cfg.target_engine
            else [(tr.t("dump.role.source"), cfg.source_engine), (tr.t("dump.role.target"), cfg.target_engine)]
        )
        advisor = EngineReadinessAdvisor()
        blocks: list[ReadinessBlock] = []
        for role, engine in roles:
            try:
                blocks.append((f"{role} · {advisor.describe_engine(engine)}", advisor.engine_report(engine)))
            except Exception as exc:
                self.logger.warning(
                    "No se pudieron verificar las condiciones del motor (%s): %s", role, type(exc).__name__
                )
                blocks.append((role, None))
        return blocks

    def _analyze_dump_phase(self) -> tuple[list[str], dict[str, str], list[str], list[str], list[list[str]]]:
        """FASE 1: Análisis de carga. Retorna (src_tables, dst_lower, missing_in_dst, load_order, cycles)."""
        cfg = self._cfg
        try:
            src_tables = self._get_source_tables()
            _dst_names = table_names(self._dst_insp, cfg.target_schema)
        except SQLAlchemyError as exc:
            raise DumpError(f"Error analizando tablas de origen/destino para el volcado: {exc}") from exc

        # Comparación case-insensitive: motores distintos pueden devolver distinto case
        dst_lower: dict[str, str] = {}
        for _t in _dst_names:
            _key = _t.lower()
            if _key in dst_lower:
                self.logger.warning(
                    "Colisión de nombre en destino (case): '%s' y '%s' colisionan al normalizar; se usará '%s'.",
                    dst_lower[_key],
                    _t,
                    dst_lower[_key],
                )
            else:
                dst_lower[_key] = _t
        # D-7 (9.6.0): con «Foo» y «foo» en el destino, cada tabla del origen va a la de su mismo nombre.
        if len(dst_lower) < len(_dst_names):
            dst_lower.update({_t: _t for _t in _dst_names})

        missing_in_dst: list[str] = [t for t in src_tables if t.lower() not in dst_lower]
        load_order, cycles = DumpOrchestrator._topological_sort(src_tables, self._src_insp, cfg.source_schema)
        return src_tables, dst_lower, missing_in_dst, load_order, cycles

    def _compute_load_order(
        self,
        src_tables: list[str],
        dst_lower: dict[str, str],
        load_order: list[str],
    ) -> tuple[dict[str, str], list[str], list[str]]:
        """Calcula src_to_dst y órdenes efectivos."""
        # src_to_dst: nombre_origen → nombre_canonical_destino
        src_to_dst: dict[str, str] = {
            t: dst_lower.get(t, dst_lower[t.lower()]) for t in src_tables if t.lower() in dst_lower
        }
        # Orden topológico filtrado a tablas presentes en destino
        effective_src_order: list[str] = [t for t in load_order if t in src_to_dst]
        effective_dst_order: list[str] = [src_to_dst[t] for t in effective_src_order]
        return src_to_dst, effective_src_order, effective_dst_order

    def _execute_load_phases(
        self,
        effective_src_order: list[str],
        effective_dst_order: list[str],
        src_to_dst: dict[str, str],
        cycles: list[list[str]],
        missing_in_dst: list[str],
    ) -> tuple[list[TableDumpResult], IndexManager | None, BulkCrud, ConstraintManager]:
        """Ejecuta Fases 2-4: constraints, cleanup y carga."""
        cfg = self._cfg
        table_results: list[TableDumpResult] = []
        constraint_mgr = ConstraintManager(
            cfg.target_engine,
            cfg.target_schema,
            validate_fks_after=cfg.validate_fks_after,
            journal_path=self._constraints_journal_path(),
        )
        index_mgr: IndexManager | None = None
        progress = self._reporter()
        progress.check("tables")  # G1: cancelado antes de empezar, sin tocar el destino
        self._tables_done, self._tables_total = 0, len(effective_src_order)
        progress.emit("tables", 0, self._tables_total)

        # Fases 2-4 dentro del ConstraintManager (enable_all garantizado en __exit__)
        with constraint_mgr:
            # FASE 2: Deshabilitar constraints (usando nombres canónicos del destino)
            constraint_mgr.disable_all(tables=effective_dst_order)

            # FASE 2b: Deshabilitar índices secundarios (opt-in). El IndexManager se anida
            # dentro del ConstraintManager para que su rebuild (__exit__) se ejecute ANTES
            # de la rehabilitación de constraints, que se beneficia de índices presentes.
            with ExitStack() as index_stack:
                if cfg.manage_indexes:
                    mode = resolve_index_mode(cfg.manage_indexes, "manage_indexes") or "secondary"
                    index_mgr = index_stack.enter_context(IndexManager(cfg.target_engine, cfg.target_schema, mode))
                    index_mgr.disable_all(tables=effective_dst_order)

                # FASE 3: Limpieza del destino (usando nombres canónicos del destino)
                if cfg.truncate_target:
                    self._cleanup(list(reversed(effective_dst_order)), skip=set(missing_in_dst))

                # FASE 4: Carga (best-effort)
                cycle_set = {t for group in cycles for t in group}
                # Concurrencia efectiva: tablas en paralelo y rangos de PK por tabla,
                # ambos acotados a la capacidad real del pool (tablas * rangos <= capacidad).
                table_workers = self._resolve_max_workers(cfg.max_parallel_tables)
                self._effective_pk_ranges = self._resolve_range_count(cfg.parallel_pk_ranges, table_workers)
                crud = self._make_worker_crud()
                if cfg.max_parallel_tables > 1:
                    table_results.extend(self._load_parallel(effective_src_order, src_to_dst, cycle_set, table_workers))
                else:
                    table_results.extend(self._load_sequential(effective_src_order, src_to_dst, cycle_set, crud))
                # Reflejar en la crud compartida las tablas cargadas para la Fase 5a (PK sync): las cargadas en otros
                # hilos o por rangos de PK (ParallelBulkLoader, con sus propias BulkCrud) no están en su caché. PD-11
                # (2026-09-26): antes solo se hacía con max_parallel_tables > 1 y con rangos no se sincronizaba nada.
                self._reflect_loaded_tables(crud, table_results, src_to_dst)

        # Añadir tablas faltantes al resultado (informativo)
        table_results.extend(
            TableDumpResult(
                table_name=table,
                source_rows=self._missing_table_rows(table),
                target_rows_before=0,
                target_rows_after=0,
                status="missing_target",
                skipped_columns=[],
                load_order_position=-1,
            )
            for table in missing_in_dst
        )
        return table_results, index_mgr, crud, constraint_mgr

    def _missing_table_rows(self, table: str) -> int:
        """Filas de una tabla que no se vuelca (informativo): con ``collect_row_counts`` y sin recorrerla si se estima."""
        cfg = self._cfg
        if not cfg.collect_row_counts:
            return -1
        estimate = self._estimate_source_rows([table]).get(table) if cfg.row_count_mode == "estimate" else None
        return estimate if estimate is not None else self._safe_count(cfg.source_engine, table, cfg.source_schema)

    def _constraints_journal_path(self) -> Path | None:
        """Ruta del diario de constraints (G31, 4.4.0) si el destino lo lleva; ``None`` si no.

        Raises:
            DumpConstraintError: Si ya hay un diario en ``output_dir``: un volcado anterior no terminó y puede haber
                dejado constraints desactivadas. Se comprueba antes de tocar el destino.
        """
        if self._cfg.target_engine.dialect.name not in _JOURNALED_DIALECTS:
            return None
        path = self._cfg.output_dir / JOURNAL_FILENAME
        if path.exists():
            raise DumpConstraintError(
                f"Hay un diario de constraints pendiente en {path}: un volcado anterior no terminó y puede haber dejado "
                "constraints desactivadas en el destino. Reactívalas con util_bbdd.dump.restore_constraints(engine, "
                "ruta) (o borra el diario si ya están activas) antes de volver a volcar."
            )
        return path

    def _load_sequential(
        self, effective_src_order: list[str], src_to_dst: dict[str, str], cycle_set: set[str], crud: BulkCrud
    ) -> list[TableDumpResult]:
        """Carga las tablas secuencialmente."""
        results: list[TableDumpResult] = []
        for position, src_t in enumerate(effective_src_order):
            dst_t = src_to_dst[src_t]
            self._reporter().check("tables")
            result = self._process_table(src_t, dst_t, position, src_t in cycle_set, crud)
            results.append(result)
            self._table_finished(result)
            self.logger.info(
                "  [%d/%d] %s → %s (%d filas)",
                position + 1,
                len(effective_src_order),
                src_t,
                result.status,
                result.target_rows_after,
            )
        return results

    def _safe_summarize_audit(self, bulk_audit_path: Path | None, dump_inicio: datetime) -> DumpAuditSummary | None:
        """Resumen seguro de auditoría (captura errores)."""
        # Resumen de auditoría antes del informe, que lo incluye en la hoja "Auditoría Bulk". Las cargas y sus
        # sesiones de auditoría ya han terminado; la sincronización de PK no audita.
        # El resumen es informativo: un fallo inesperado no debe impedir el informe (la carga ya terminó).
        try:
            return self._summarize_audit(bulk_audit_path, dump_inicio)
        except Exception as exc:
            self.logger.warning("No se pudo resumir la auditoría del volcado: %s", exc, exc_info=True)
            return None

    def _generate_dump_report(
        self,
        dump_result: DumpResult,
        table_results: list[TableDumpResult],
        missing_tables: list[str],
        constraint_results: list[ConstraintResult],
        cycles: list[list[str]],
        index_results: list[IndexActionResult] | None,
        audit_summary: DumpAuditSummary | None,
        pk_sync_results: list[PKSyncResult] | None,
        constraint_reactivation_error: str | None,
        output_dir: Path,
        engine_readiness: list[ReadinessBlock] | None = None,
    ) -> Path:
        """Genera el informe Excel (FASE 5b)."""
        # La hoja "Columnas Inexistentes" se deriva de TableDumpResult.skipped_columns; no requiere comparación de
        # esquemas.
        try:
            return DumpReporter(output_dir, Translator(self._cfg.locale)).generate(
                table_results=table_results,
                missing_tables=missing_tables,
                constraint_results=constraint_results,
                cycles=cycles,
                index_results=index_results,
                audit_summary=audit_summary,
                pk_sync_results=pk_sync_results,
                constraint_reactivation_error=constraint_reactivation_error,
                engine_readiness=engine_readiness,
            )
        except DumpReportError as exc:
            # Sin esto, un fallo del informe perdía el resultado de una carga ya completada.
            dump_result.report = exc.output_path or output_dir
            exc.result = dump_result
            # Sin traza: la excepción se relanza y la lleva; el llamador la registraría dos veces.
            self.logger.error("Volcado completado, pero sin informe Excel: %s", exc)
            raise

    def _write_dump_events(
        self, writer: DumpAuditWriter, result: DumpResult | None, error: BaseException | None, elapsed_s: float
    ) -> None:
        """Eventos finales del volcado (elementos de ``result`` y ``run`` de cierre) en ``audit_sink``.

        Nunca lanza: ``DumpAuditWriter.write`` construye y escribe dentro de su ``try`` (fallo = ERROR en el log).
        """
        cfg = self._cfg
        run_id = self._audit_run_id

        def build() -> list[AuditEvent]:
            engine = cfg.target_engine.dialect.name
            events = (
                []
                if result is None
                else DumpAuditEvents.result_events(
                    result,
                    engine=engine,
                    namespace=cfg.target_schema,
                    run_id=run_id,
                    written_tables=getattr(self, "_audit_tables_written", set()),
                )
            )
            events.append(
                DumpAuditEvents.run(
                    engine=engine,
                    namespace=cfg.target_schema,
                    run_id=run_id,
                    elapsed_s=elapsed_s,
                    result=result,
                    error=error,
                )
            )
            return events

        writer.write(build)

    def _table_finished(self, result: TableDumpResult) -> None:
        """Una tabla terminó de cargarse; siempre en el hilo principal (4.4.0).

        Emite el progreso ``"tables"`` (G1) y escribe el evento ``table`` de ``audit_sink`` (G6). Si el evento no se
        puede escribir, la tabla no se marca y va con los del final (:meth:`_write_dump_events`).
        """
        self._tables_done = getattr(self, "_tables_done", 0) + 1
        self._reporter().emit("tables", self._tables_done, getattr(self, "_tables_total", None), result.table_name)
        writer: DumpAuditWriter | None = getattr(self, "_audit_writer", None)
        if writer is None:
            return
        cfg = self._cfg
        engine = cfg.target_engine.dialect.name
        run_id = self._audit_run_id
        if writer.write(
            lambda: [DumpAuditEvents.table(result, engine=engine, namespace=cfg.target_schema, run_id=run_id)]
        ):
            self._audit_tables_written.add(result.table_name)

    def _reporter(self) -> ProgressReporter:
        """Progreso y cancelación del ``run()`` en curso; uno inerte en instancias creadas sin ``__init__`` (tests)."""
        reporter: ProgressReporter | None = getattr(self, "_progress", None)
        return reporter if reporter is not None else ProgressReporter("dump")

    def _track_batches(self, chunks: Iterator[pd.DataFrame], table: str, total: int | None) -> Iterator[pd.DataFrame]:
        """Lotes de ``table`` hacia ``BulkCrud``: comprueba la cancelación antes de cada uno y emite ``"rows"`` (G1).

        El evento de un lote sale cuando la carga pide el siguiente, es decir, cuando ya lo ha enviado. Se consume en
        el hilo que escribe (después de ``_prefetch``), así que la cancelación interrumpe la carga, no el hilo lector.
        """
        progress = self._reporter()
        written = 0
        for chunk in chunks:
            progress.check("rows")
            yield chunk
            written += len(chunk)
            progress.emit("rows", written, total, table)

    def _run_dump(self, analysis: _Analysis | None = None) -> DumpResult:
        """Cuerpo de :meth:`run` (mismas excepciones); ``analysis``, el de la comprobación de la huella si la hubo."""
        output_dir, bulk_audit_path, dump_inicio = self._init_dump_run()
        engine_readiness = self._engine_readiness()
        if analysis is None:
            analysis = self._analysis()
        self._source_estimates = self._estimate_source_rows(analysis.effective_src_order)
        src_tables, missing_in_dst, load_order, cycles = (
            analysis.src_tables,
            analysis.missing_in_dst,
            analysis.load_order,
            analysis.cycles,
        )
        src_to_dst, effective_src_order, effective_dst_order = (
            analysis.src_to_dst,
            analysis.effective_src_order,
            analysis.effective_dst_order,
        )
        self._temporal_parsers = self._sqlite_temporal_columns(src_to_dst, effective_src_order)
        self._read_plans = self._build_read_plans(src_to_dst, effective_src_order)
        self._warn_large_batch_with_lobs(effective_dst_order)
        self.logger.info(
            "Volcado: %d tablas origen, %d en destino, %d faltantes, %d ciclos FK.",
            len(src_tables),
            len(effective_src_order),
            len(missing_in_dst),
            len(cycles),
        )
        table_results, index_mgr, crud, constraint_mgr = self._execute_load_phases(
            effective_src_order, effective_dst_order, src_to_dst, cycles, missing_in_dst
        )
        constraint_results: list[ConstraintResult] = constraint_mgr.constraint_results
        constraint_reactivation_error: str | None = constraint_mgr.reactivation_error
        index_results: list[IndexActionResult] | None = index_mgr.index_results if index_mgr is not None else None
        # FASE 5a: Resincronizar contadores PK en destino (si está habilitado)
        pk_sync_results: list[PKSyncResult] | None = self._sync_pk_sequences(
            crud=crud, effective_dst_order=effective_dst_order
        )
        audit_summary = self._safe_summarize_audit(bulk_audit_path, dump_inicio)
        dump_result = DumpResult(
            table_results=table_results,
            constraint_results=constraint_results,
            load_order=load_order,
            cycles_detected=cycles,
            report=output_dir,  # se sustituye por la ruta del informe
            audit_summary=audit_summary,
            pk_sync_results=pk_sync_results,
            index_results=index_results,
            audit_run_id=self._audit_run_id,
            constraint_reactivation_error=constraint_reactivation_error,
            constraints_journal=(
                constraint_mgr.journal_path
                if constraint_mgr.journal_path is not None and constraint_mgr.journal_path.exists()
                else None
            ),
        )
        dump_result.report = self._generate_dump_report(
            dump_result,
            table_results,
            missing_in_dst,
            constraint_results,
            cycles,
            index_results,
            audit_summary,
            pk_sync_results,
            constraint_reactivation_error,
            output_dir,
            engine_readiness,
        )
        return dump_result

    # ------------------------------------------------------------------
    # Fase 3: Limpieza del destino
    # ------------------------------------------------------------------

    def _cleanup(self, reversed_order: list[str], skip: set[str]) -> None:
        """Borra o trunca las tablas destino antes de cargar.

        Para SQL Server: TRUNCATE TABLE en tablas sin FK entrantes (instantáneo)
        y DELETE FROM en las referenciadas. Si TRUNCATE falla (FK de esquema
        externo no detectada), reintenta con DELETE via ``_cleanup_table``.
        Para SQLite: DELETE FROM siempre (no tiene TRUNCATE; un DELETE sin WHERE es su equivalente).
        Para PostgreSQL: un único TRUNCATE con todas las tablas (rechaza truncar una tabla referenciada por FK salvo
        que las que la referencian vayan en la misma sentencia); si falla, tabla a tabla.
        Para otros motores: TRUNCATE TABLE siempre.

        Una tabla que no se pudo vaciar y tiene filas queda en ``_cleanup_errors`` y no se carga (D-3, 9.6.0): cargarla
        duplicaba filas o chocaba con las que había.
        """
        self._cleanup_errors = {}
        cfg = self._cfg
        dialect = cfg.target_engine.dialect.name
        mssql_referenced: frozenset[str] = (
            self._get_dst_fk_referenced_tables(cfg.target_schema) if dialect == "mssql" else frozenset()
        )
        tables = [t for t in reversed_order if t not in skip]
        with cfg.target_engine.connect() as conn:
            if dialect == "postgresql" and len(tables) > 1:
                blocked = self._not_truncatable_together(tables)
                together = [t for t in tables if t not in blocked]
                if len(together) > 1 and self._truncate_together(conn, together):
                    tables = [t for t in tables if t in blocked]
            for table in tables:
                # SQLite no tiene TRUNCATE TABLE: fallaba con un WARNING, el destino no se limpiaba y la carga chocaba
                # con las PK existentes (o duplicaba filas en tablas sin PK).
                use_delete = dialect == "sqlite" or (dialect == "mssql" and table.lower() in mssql_referenced)
                self._cleanup_table(conn, table, cfg.target_schema, use_delete, dialect)

    def _not_truncatable_together(self, tables: list[str]) -> set[str]:
        """PostgreSQL: tablas que harían fallar el ``TRUNCATE`` conjunto (9.6.0).

        Las que tienen una hija fuera del volcado y, en cadena, las que referencian esas: la sentencia exige que vayan en
        ella todas las que apuntan a cada tabla. Antes una sola hacía que no se vaciara ninguna de las referenciadas.
        """
        blocked = set(self._outside_children(tables))
        if not blocked:
            return blocked
        by_lower = {t.lower(): t for t in tables}
        edges = [(child.lower(), parent.lower()) for child, parent, same in self._target_fk_edges() if same]
        pending = [t.lower() for t in blocked]
        while pending:
            current = pending.pop()
            for child, parent in edges:
                if child == current and parent in by_lower and by_lower[parent] not in blocked:
                    blocked.add(by_lower[parent])
                    pending.append(parent)
        return blocked

    def _cleanup_failed(self, conn: Any, table: str, quoted: str, exc: SQLAlchemyError) -> None:
        """Anota que ``table`` no se pudo vaciar, salvo que ya estuviera vacía."""
        try:
            has_rows = conn.execute(select(literal(1)).select_from(text(quoted)).limit(1)).first() is not None
        except SQLAlchemyError:
            has_rows = True
        conn.rollback()
        if not has_rows:
            self.logger.debug("'%s' no se pudo vaciar, pero no tenía filas.", table)
            return
        self._cleanup_errors[table] = error_message(exc)
        self.logger.warning("No se pudo vaciar '%s': no se carga. %s", table, error_message(exc))

    def _truncate_together(self, conn: Any, tables: list[str]) -> bool:
        """PostgreSQL: ``TRUNCATE TABLE t1, t2, …`` en una sentencia. Devuelve ``False`` (con rollback) si falla.

        PD-03 (performance-audit de dump 2026-09-25): tabla a tabla, PostgreSQL rechaza truncar las tablas referenciadas
        por FK aunque la hija esté vacía y con los triggers desactivados; el destino conservaba sus filas y la carga
        chocaba con la PK. Sin CASCADE: una FK desde una tabla ajena al volcado hace fallar la sentencia en lugar de
        vaciar esa tabla, y entonces se vuelve a la limpieza tabla a tabla.
        """
        target = self._cfg.target_engine
        quoted = ", ".join(quote_table(t, self._cfg.target_schema, target) for t in tables)
        try:
            conn.execute(text(f"TRUNCATE TABLE {quoted}"))
            conn.commit()
            self.logger.debug("Limpiadas %d tablas con un único TRUNCATE.", len(tables))
            return True
        except SQLAlchemyError as exc:
            conn.rollback()
            self.logger.warning("TRUNCATE conjunto falló (%s); se limpia tabla a tabla.", exc)
            return False

    def _cleanup_table(
        self,
        conn: Any,
        table: str,
        schema: str | None,
        use_delete: bool,
        dialect: str,
    ) -> None:
        """Ejecuta DELETE o TRUNCATE en una tabla; reintenta con DELETE si TRUNCATE falla en mssql."""
        quoted = quote_table(table, schema, self._cfg.target_engine)
        sql = f"DELETE FROM {quoted}" if use_delete else f"TRUNCATE TABLE {quoted}"
        try:
            conn.execute(text(sql))
            conn.commit()
            self.logger.debug("Limpiada tabla '%s' (%s).", table, "DELETE" if use_delete else "TRUNCATE")
        except SQLAlchemyError as exc:
            conn.rollback()
            # Oracle (9.6.0): rechaza TRUNCATE si hay una FK activa hacia la tabla, aunque la hija esté vacía. DELETE sí
            # respeta esa FK. En PostgreSQL no valdría: con los triggers desactivados dejaría hijas huérfanas.
            if not use_delete and dialect in ("mssql", "oracle"):
                self._cleanup_table_delete_fallback(conn, table, quoted)
            else:
                self._cleanup_failed(conn, table, quoted, exc)

    def _cleanup_table_delete_fallback(self, conn: Any, table: str, quoted: str) -> None:
        """Retry DELETE tras TRUNCATE fallido en SQL Server y Oracle (FK de una tabla ajena al volcado)."""
        try:
            conn.execute(text(f"DELETE FROM {quoted}"))
            conn.commit()
            self.logger.debug("Limpiada tabla '%s' (DELETE fallback).", table)
        except SQLAlchemyError as exc:
            conn.rollback()
            self._cleanup_failed(conn, table, quoted, exc)

    def _get_dst_fk_referenced_tables(self, schema: str | None) -> frozenset[str]:
        """Devuelve el conjunto (lowercase) de tablas destino con FK entrantes.

        Sólo se invoca para SQL Server. Permite usar TRUNCATE TABLE en tablas
        sin referencias FK entrantes. Si falla, devuelve frozenset vacío y el
        retry DELETE en _cleanup actúa como safety net.
        """
        try:
            tables = table_names(self._dst_insp, schema)
            referred = DumpOrchestrator._referred_tables(tables, self._dst_insp, schema)
            return frozenset(ref.lower() for refs in referred.values() for ref in refs if ref)
        except SQLAlchemyError:
            self.logger.warning(
                "No se pudo determinar tablas con FK entrantes en destino SQL Server; "
                "se intentará TRUNCATE y se aplicará fallback DELETE en caso de error."
            )
            return frozenset()

    # ------------------------------------------------------------------
    # Fase 4: Carga de tabla individual
    # ------------------------------------------------------------------

    def _process_table(
        self, src_table: str, dst_table: str, position: int, in_cycle: bool, crud: BulkCrud
    ) -> TableDumpResult:
        common_cols, skipped_cols, col_name_map = self._common_columns(src_table, dst_table)
        pk_range_col = self._detect_pk_range_col(src_table, common_cols) if self._pk_ranges_requested() else None
        return self._process_table_with_columns(
            src_table, dst_table, position, in_cycle, crud, common_cols, skipped_cols, col_name_map, pk_range_col
        )

    def _process_table_with_columns(
        self,
        src_table: str,
        dst_table: str,
        position: int,
        in_cycle: bool,
        crud: BulkCrud,
        common_cols: list[str],
        skipped_cols: list[str],
        col_name_map: dict[str, str],
        pk_range_col: str | None = None,
    ) -> TableDumpResult:
        """Carga una tabla con sus columnas comunes ya resueltas.

        La introspección (``_common_columns``, ``pk_range_col``, vía Inspector no
        thread-safe) se calcula fuera de este método para poder precomputarla en serie
        antes de paralelizar. Este método solo abre conexiones propias (origen/destino),
        por lo que es seguro de ejecutar en un hilo dedicado con su propia instancia ``crud``.

        Si ``pk_range_col`` está presente y ``_effective_pk_ranges > 1``, la carga se
        particiona por rangos de esa PK entera y se ejecuta en paralelo (Incremento 3b).
        """
        cfg = self._cfg
        read_plan = getattr(self, "_read_plans", {}).get(src_table)
        if read_plan is not None and read_plan.skip:
            common_cols = [c for c in common_cols if c not in read_plan.skip]

        if not common_cols:
            if cfg.collect_row_counts:
                src_count, tgt_count = self._pair_counts(src_table, dst_table)
            else:
                src_count = tgt_count = -1
            return TableDumpResult(
                table_name=src_table,
                source_rows=src_count,
                target_rows_before=tgt_count,
                target_rows_after=tgt_count,
                status="skipped",
                skipped_columns=skipped_cols,
                load_order_position=position,
                in_cycle=in_cycle,
            )

        if cfg.collect_row_counts:
            source_rows, target_rows_before = self._pair_counts(src_table, dst_table)
        else:
            source_rows = target_rows_before = -1
        estimated = self._source_estimates.get(src_table) is not None

        cleanup_error = self._cleanup_errors.get(dst_table)
        if cleanup_error is not None:
            return TableDumpResult(
                table_name=src_table,
                source_rows=source_rows,
                target_rows_before=target_rows_before,
                target_rows_after=target_rows_before,
                status="error",
                skipped_columns=skipped_cols,
                load_order_position=position,
                in_cycle=in_cycle,
                error_msg=f"No se pudo vaciar la tabla en el destino y no se ha cargado: {cleanup_error}",
                source_rows_estimated=estimated,
            )

        # bulk_insert_from_df → reflect_table espera nombre lógico sin quoting de dialecto
        # (schema.tabla o solo tabla). quote_table genera backticks/corchetes que reflect_table
        # no puede procesar, pues los pasa literalmente a SQLAlchemy Table().
        dest_table_logical = f"{cfg.target_schema}.{dst_table}" if cfg.target_schema else dst_table

        n_ranges: int = getattr(self, "_effective_pk_ranges", 1)
        copied = self._copy_in_server(src_table, common_cols, col_name_map, dest_table_logical, crud, source_rows)
        error_msgs: list[str]
        if copied:
            error_msgs, rows_rejected = [], 0
        elif pk_range_col is not None and n_ranges > 1:
            error_msgs, rows_rejected = self._load_in_pk_ranges(
                src_table,
                common_cols,
                col_name_map,
                pk_range_col,
                dest_table_logical,
                n_ranges,
                crud=crud,
                rows_hint=source_rows,
            )
        else:
            # La BulkCrud se reutiliza entre las tablas del hilo: sus rechazos de esta tabla, por diferencia.
            rejected_before: int = crud.rows_rejected
            error_msgs = self._load_whole_table(
                src_table,
                common_cols,
                col_name_map,
                dest_table_logical,
                crud,
                rows_total=source_rows if source_rows >= 0 else None,
            )
            rows_rejected = crud.rows_rejected - rejected_before
        if rows_rejected:
            self.logger.warning(
                "%s: %d filas rechazadas en %s (on_error='isolate')", src_table, rows_rejected, cfg.rejects_csv_path
            )

        target_rows_after = (
            self._safe_count(cfg.target_engine, dst_table, cfg.target_schema) if cfg.collect_row_counts else -1
        )
        status: Literal["success", "error"] = "error" if error_msgs else "success"

        result = TableDumpResult(
            table_name=src_table,
            source_rows=source_rows,
            target_rows_before=target_rows_before,
            target_rows_after=target_rows_after,
            status=status,
            skipped_columns=skipped_cols,
            load_order_position=position,
            in_cycle=in_cycle,
            error_msg="; ".join(error_msgs),
            rows_rejected=rows_rejected,
            server_copy=self._server_copy_status.get(src_table),
            source_rows_estimated=estimated,
        )
        if result.row_difference:
            self.logger.warning(
                "%s: el destino tiene %+d filas respecto a lo esperado (%d que había + %d del origen − %d apartadas)",
                src_table,
                result.row_difference,
                target_rows_before,
                source_rows,
                rows_rejected,
            )
        return result

    def _select_list(self, src_table: str, common_cols: list[str]) -> str:
        """Columnas del ``SELECT`` del origen: cada una citada o con su proyección (``expr AS columna``, L3.1)."""
        engine = self._cfg.source_engine
        expressions = getattr(self, "_read_plans", {}).get(src_table, _ReadPlan()).expressions
        parts: list[str] = []
        for column in common_cols:
            quoted = quote_identifier(column, engine)
            expr = expressions.get(column)
            parts.append(f"{expr} AS {quoted}" if expr else quoted)
        return ", ".join(parts)

    def _source_raw_types(self, src_table: str) -> dict[str, str]:
        """Tipos del catálogo de Oracle de las columnas que SQLAlchemy no reconoce (``NullType``); vacío en otros."""
        cfg = self._cfg
        if cfg.source_engine.dialect.name != "oracle":
            return {}
        return oracle_data_types(cfg.source_engine, cfg.source_schema, src_table)

    def _build_read_plans(self, src_to_dst: dict[str, str], tables: list[str]) -> dict[str, _ReadPlan]:
        """Proyecciones, columnas omitidas y políticas de cada tabla (L3.1/L3.2), en serie (``Inspector``)."""
        cfg = self._cfg
        src_dialect = cfg.source_engine.dialect.name
        dst_dialect = cfg.target_engine.dialect.name
        plans: dict[str, _ReadPlan] = {}
        for table in tables:
            dst_table = src_to_dst.get(table)
            if dst_table is None:
                continue
            try:
                src_cols = self._side_meta("src").get("columns", table)
                dst_by_lower = {c["name"].lower(): c for c in self._side_meta("dst").get("columns", dst_table)}
            except SQLAlchemyError:
                continue
            raw_types = (
                self._source_raw_types(table)
                if any(isinstance(c.get("type"), sqltypes.NullType) for c in src_cols)
                else {}
            )
            plan = _ReadPlan()
            pairs: list[tuple[Any, Any]] = []
            for column in src_cols:
                name = column["name"]
                quoted = quote_identifier(name, cfg.source_engine)
                raw = raw_types.get(name.lower())
                if cfg.bfile_mode == "skip" and is_bfile(src_dialect, column):
                    plan.skip.add(name)
                    continue
                target = dst_by_lower.get(name.lower())
                expr = projection(
                    src_dialect, quoted, column, raw, cfg.timezone_policy, target=target, target_dialect=dst_dialect
                )
                if expr is None and is_unsupported(src_dialect, column, raw):
                    if cfg.unsupported_columns == "skip":
                        plan.skip.add(name)
                        continue
                    if cfg.unsupported_columns == "as_text":
                        expr = as_text(src_dialect, quoted)
                if expr is not None:
                    plan.expressions[name] = expr
                if target is not None:
                    pairs.append((column, target))
                    plan.blocks_server_copy |= blocks_server_copy(expr, column, target)
            plan.policy = build_chunk_policy(
                table,
                src_dialect,
                dst_dialect,
                pairs,
                timezone_policy=cfg.timezone_policy,
                empty_string_policy=cfg.empty_string_policy,
                nan_policy=cfg.nan_policy,
                zero_date_policy=cfg.zero_date_policy,
                bfile_mode=cfg.bfile_mode,
                isolate=cfg.on_error == "isolate",
            )
            plan.blocks_server_copy |= any(
                src["name"] in plan.policy.transforms and not only_for_python(src, dst) for src, dst in pairs
            )
            if plan.expressions or plan.skip or plan.policy.transforms:
                plans[table] = plan
        return plans

    def _type_check_warnings(
        self, src_table: str, dst_table: str, common: list[str], name_map: dict[str, str]
    ) -> list[DumpPlanWarning]:
        """Avisos de tipos de la tabla (L3.1): pareja a pareja y, con ``profile_data``, mirando los datos."""
        cfg = self._cfg
        src_by_name = {c["name"]: c for c in self._side_meta("src").get("columns", src_table)}
        dst_by_lower = {c["name"].lower(): c for c in self._side_meta("dst").get("columns", dst_table)}
        found: list[DumpPlanWarning] = []
        src_dialect = cfg.source_engine.dialect.name
        unknown = [c for c in src_by_name.values() if isinstance(c.get("type"), sqltypes.NullType)]
        raw_types = self._source_raw_types(src_table) if unknown else {}
        for column in unknown:
            name = column["name"]
            if is_unsupported(src_dialect, column, raw_types.get(name.lower())):
                found.append(
                    DumpPlanWarning(
                        "TYPE_UNSUPPORTED_SOURCE",
                        f"{name}: tipo que el volcado no sabe leer (unsupported_columns='{cfg.unsupported_columns}').",
                        src_table,
                    )
                )
        for name in common:
            src, dst = src_by_name.get(name), dst_by_lower.get(name_map.get(name, name).lower())
            if src is None or dst is None:
                continue
            for code, message in type_warnings(
                src,
                dst,
                cfg.target_engine.dialect.name,
                empty_string_policy=cfg.empty_string_policy,
                source_dialect=src_dialect,
                timezone_policy=cfg.timezone_policy,
            ):
                if code == "TYPE_NARROWING" and cfg.profile_data and self._fits(src_table, name, dst):
                    continue
                found.append(DumpPlanWarning(code, f"{message}.", src_table))  # type: ignore[arg-type]
        return found

    def _fits(self, src_table: str, column: str, dst: Any) -> bool:
        """``profile_data``: el texto más largo de la columna del origen cabe en la columna del destino."""
        cfg = self._cfg
        length = getattr(dst.get("type"), "length", None)
        if not length:
            return False
        # D-9 (9.6.0): LENGTH de MySQL/MariaDB cuenta bytes y daba por largo un texto con tildes que sí cabía.
        source_dialect = cfg.source_engine.dialect.name
        fn = "LEN" if source_dialect == "mssql" else "CHAR_LENGTH" if source_dialect in MYSQL_FAMILY else "LENGTH"
        quoted = quote_identifier(column, cfg.source_engine)
        sql = f"SELECT MAX({fn}({quoted})) FROM {quote_table(src_table, cfg.source_schema, cfg.source_engine)}"
        try:
            with cfg.source_engine.connect() as conn:
                longest = conn.execute(text(sql)).scalar()
        except SQLAlchemyError:
            return False
        return longest is None or int(longest) <= int(length)

    #: Filas de la muestra con que :meth:`_table_chunk_size` estima el tamaño de fila.
    _CHUNK_SAMPLE_ROWS: ClassVar[int] = 32

    def _table_chunk_size(self, conn: Any, src_table: str, sql: str) -> int:
        """Filas por lote de lectura de ``src_table``: ``chunk_size`` o, con ``max_chunk_bytes`` (L2.5), las que caben.

        Lee una muestra de :attr:`_CHUNK_SAMPLE_ROWS` filas (``LIMIT``/``TOP``/``ROWNUM``) y estima los bytes por
        fila (longitud de ``bytes`` y ``str``; 8 por cualquier otro valor). El lote de la tabla es
        ``max_chunk_bytes // bytes_por_fila`` (al menos 1, como mucho ``chunk_size``). Se decide antes de abrir la
        lectura porque los búferes del driver (``arraysize``, ``max_row_buffer``) se dimensionan con él.
        """
        cfg = self._cfg
        limit = cfg.max_chunk_bytes
        if limit is None:
            return cfg.chunk_size
        n = self._CHUNK_SAMPLE_ROWS
        dialect = conn.dialect.name
        if dialect == "mssql":
            sample_sql = sql.replace("SELECT ", f"SELECT TOP {n} ", 1)
        elif dialect == "oracle":
            sample_sql = f"SELECT * FROM ({sql}) WHERE ROWNUM <= {n}"  # Oracle 11 no tiene FETCH FIRST
        else:
            sample_sql = f"{sql} LIMIT {n}"
        try:
            rows = conn.execute(text(sample_sql)).fetchall()
        except SQLAlchemyError:
            self.logger.debug("%s: sin muestra para max_chunk_bytes; chunk_size=%d", src_table, cfg.chunk_size)
            return cfg.chunk_size
        if not rows:
            return cfg.chunk_size
        sizes = [sum(len(v) if isinstance(v, (bytes, bytearray, memoryview, str)) else 8 for v in row) for row in rows]
        per_row = max(1, sum(sizes) // len(sizes))
        size = max(1, min(cfg.chunk_size, limit // per_row))
        if size < cfg.chunk_size:
            self.logger.info(
                "%s: lotes de %d filas (max_chunk_bytes=%d, ~%d bytes por fila)", src_table, size, limit, per_row
            )
        return size

    def _copy_in_server(
        self,
        src_table: str,
        common_cols: list[str],
        col_name_map: dict[str, str],
        dest_table_logical: str,
        crud: BulkCrud,
        rows_total: int,
    ) -> bool:
        """Copia la tabla dentro del servidor (``server_side_copy="auto"``, L2.1); ``False`` si va por la vía normal.

        El motivo queda en ``TableDumpResult.server_copy``.
        """
        cfg = self._cfg
        if cfg.server_side_copy != "auto":
            return False
        obstacle = self._server_copy_obstacle(src_table)
        self._server_copy_status[src_table] = obstacle or "rejected_by_engine"  # hasta que la copia termine
        if obstacle is not None:
            return False
        progress = self._reporter()
        progress.check("rows")
        table = crud.reflect_table(dest_table_logical)
        # common_cols ya excluye las columnas que calcula el destino (TY-08).
        pairs = [(src, col_name_map.get(src, src)) for src in common_cols]
        pairs = [(src, dst) for src, dst in pairs if dst in table.c]
        if not pairs:
            return False
        rows = copy_table(
            cfg.target_engine,
            table,
            self._source_location.qualified(src_table, cfg.source_engine)
            if self._source_location is not None
            else quote_table(src_table, cfg.source_schema, cfg.source_engine),
            [quote_identifier(src, cfg.source_engine) for src, _dst in pairs],
            [dst for _src, dst in pairs],
        )
        if rows is None:
            return False
        self._server_copy_status[src_table] = "applied"
        self.logger.info("%s: %d filas copiadas en el servidor (server_side_copy)", src_table, rows)
        written = rows if rows >= 0 else max(rows_total, 0)
        progress.emit("rows", written, rows_total if rows_total >= 0 else None, src_table)
        return True

    def _server_copy_obstacle(self, src_table: str) -> ServerCopyStatus | None:
        """Por qué la tabla no se puede copiar dentro del servidor, o ``None`` si se puede intentar (9.6.0)."""
        cfg = self._cfg
        if cfg.on_error != "raise":
            return "isolate"
        if not same_dialect(cfg.source_engine, cfg.target_engine):
            return "different_engine"
        read_plan = self._read_plans.get(src_table)
        if read_plan is not None and read_plan.blocks_server_copy:
            return "value_conversion"
        return None if self._same_server() else "different_server"

    def _load_whole_table(
        self,
        src_table: str,
        common_cols: list[str],
        col_name_map: dict[str, str],
        dest_table_logical: str,
        crud: BulkCrud,
        rows_total: int | None = None,
    ) -> list[str]:
        """Lee la tabla origen completa y la inserta por chunks. Devuelve mensajes de error.

        Delega en ``bulk_insert_from_chunks``, que resuelve columnas de inserción y
        estrategia de identidad **una sola vez** para toda la tabla (en lugar de
        re-resolverlas por chunk como haría un bucle de ``bulk_insert_from_df``) y
        gestiona su propia ``bulk_session`` atómica. El renombrado de columnas se
        aplica de forma perezosa por chunk mediante un generador, manteniendo el
        streaming desde el origen sin materializar la tabla completa.

        ``rows_total``: filas del origen para el progreso ``"rows"`` (G1); ``None`` si no se contaron. Una cancelación
        entre lotes (``OperationCancelledError``) no es un error de la tabla: se propaga y la carga se deshace.
        """
        cfg = self._cfg
        cols_quoted = self._select_list(src_table, common_cols)
        table_quoted = quote_table(src_table, cfg.source_schema, cfg.source_engine)
        sql = f"SELECT {cols_quoted} FROM {table_quoted}"
        error_msgs: list[str] = []
        try:
            with cfg.source_engine.connect() as conn:
                chunk_size = self._table_chunk_size(conn, src_table, sql)
                chunks = self._typed_chunks(src_table, _read_chunks(conn, sql, chunk_size))
                renamed: Iterator[pd.DataFrame] = (chunk[common_cols].rename(columns=col_name_map) for chunk in chunks)
                write_batch = self._resolve_write_batch_size()
                if write_batch > chunk_size and chunk_size == cfg.chunk_size:
                    renamed = _rebatch(renamed, write_batch)
                tracked: Iterator[pd.DataFrame] | None = None
                try:
                    if cfg.source_engine.dialect.name in _PREFETCH_SOURCE_DIALECTS:
                        renamed = _prefetch(renamed)
                    tracked = self._track_batches(renamed, src_table, rows_total)
                    crud.bulk_insert_from_chunks(
                        tracked, dest_table_logical, override_identity=self._override_identity()
                    )
                except (SQLAlchemyError, ValueError, AuditError, OSError, DumpError) as exc:
                    # DumpError (9.6.0): una política de valores rechazó un dato (NaN, hora fuera de rango…). Es un error
                    # de esta tabla, como dice su documentación; antes detenía el volcado entero.
                    # AuditError/OSError: con bulk_audit_strict un fallo al escribir la auditoría deshace la tabla;
                    # queda como error de esa tabla, como cualquier otro fallo de carga, y el volcado sigue.
                    error_msgs.append(error_message(exc))
                finally:
                    # A1 (audit-code 2026-09-26): si la escritura falla, el for de bulk_insert_from_chunks no cierra el
                    # generador; sin esto, el with devolvía la conexión al pool con el hilo de _prefetch aún usándola.
                    # Cerrarlo espera al hilo lector (join) antes de salir del with. Se cierran las dos capas: cerrar
                    # el seguimiento de lotes (G1) no cierra el generador que envuelve.
                    if tracked is not None:
                        close_if_closable(tracked)
                    close_if_closable(renamed)
        except (SQLAlchemyError, ValueError, pd.errors.DatabaseError) as exc:
            error_msgs.append(f"Error leyendo origen: {error_message(exc)}")
        return error_msgs

    # ------------------------------------------------------------------
    # Fase 4 (paralela): carga por rangos de PK (Incremento 3b)
    # ------------------------------------------------------------------

    def _load_in_pk_ranges(
        self,
        src_table: str,
        common_cols: list[str],
        col_name_map: dict[str, str],
        pk_col: str,
        dest_table_logical: str,
        n_ranges: int,
        *,
        crud: BulkCrud | None = None,
        rows_hint: int | None = None,
    ) -> tuple[list[str], int]:
        """Particiona la tabla por rangos contiguos de ``pk_col`` y los carga en paralelo.

        Devuelve los errores de los rangos y las filas rechazadas (``on_error="isolate"``). Con
        ``parallel_pk_ranges="auto"``, ``n_ranges`` es el tope: el número de rangos lo decide ``ParallelPlanner`` con la
        cota de filas ``MAX − MIN + 1`` (o ``rows_hint``, el ``COUNT(*)`` del origen de ``collect_row_counts``, si es menor:
        con huecos en la PK la cota sobrestima); si sale 1, la tabla se carga entera con ``crud`` (o una ``BulkCrud``
        nueva). ``rows_hint`` negativo o ``None``: sin recuento, solo la cota.

        Responsabilidad de ``dump`` (política): calcular los rangos a partir del origen
        (MIN/MAX + bounds) y construir un *lector* por rango. El mecanismo de inserción
        paralela (un hilo y una ``BulkCrud`` por partición) lo aporta
        ``bulk.ParallelBulkLoader``. Los rangos son disjuntos por PK ⇒ sin colisión.
        """
        cfg = self._cfg
        pk_q = quote_identifier(pk_col, cfg.source_engine)
        table_quoted = quote_table(src_table, cfg.source_schema, cfg.source_engine)

        try:
            with cfg.source_engine.connect() as conn:
                row = conn.execute(text(f"SELECT MIN({pk_q}), MAX({pk_q}) FROM {table_quoted}")).one()
        except (SQLAlchemyError, ValueError) as exc:
            return [f"Error calculando rango PK: {error_message(exc)}"], 0

        if row[0] is None or row[1] is None:
            return [], 0  # tabla vacía

        lo, hi = int(row[0]), int(row[1])
        if getattr(self, "_auto_pk_ranges", False):
            rows: int = hi - lo + 1
            if rows_hint is not None and rows_hint >= 0:
                rows = min(rows, rows_hint)
            n_ranges = self._plan_pk_ranges(src_table, rows, n_ranges)
            if n_ranges <= 1:
                worker = crud if crud is not None else self._make_worker_crud()
                rejected_before: int = worker.rows_rejected
                errors = self._load_whole_table(
                    src_table,
                    common_cols,
                    col_name_map,
                    dest_table_logical,
                    worker,
                    rows_total=rows_hint if rows_hint is not None and rows_hint >= 0 else None,
                )
                return errors, worker.rows_rejected - rejected_before
        bounds = DumpOrchestrator._compute_range_bounds(lo, hi, n_ranges)
        cols_quoted = self._select_list(src_table, common_cols)
        write_batch = self._resolve_write_batch_size()
        with cfg.source_engine.connect() as probe_conn:
            chunk_size = self._table_chunk_size(probe_conn, src_table, f"SELECT {cols_quoted} FROM {table_quoted}")
        rebatch = write_batch > chunk_size and chunk_size == cfg.chunk_size

        def _make_reader(low: int, high: int, is_last: bool) -> Callable[[], Iterator[pd.DataFrame]]:
            op = "<=" if is_last else "<"
            sql = f"SELECT {cols_quoted} FROM {table_quoted} WHERE {pk_q} >= :lo AND {pk_q} {op} :hi"

            def _reader() -> Iterator[pd.DataFrame]:
                with cfg.source_engine.connect() as conn:
                    chunks = (
                        chunk[common_cols].rename(columns=col_name_map)
                        for chunk in self._typed_chunks(
                            src_table, _read_chunks(conn, sql, chunk_size, {"lo": low, "hi": high})
                        )
                    )
                    yield from _rebatch(chunks, write_batch) if rebatch else chunks

            return _reader

        options = self._bulk_options()
        loader = ParallelBulkLoader(
            cfg.target_engine,
            batch=options.batch,
            audit=options.audit,
            rejects=options.rejects,
            execution=options.execution,
            parallel=ParallelOptions(max_workers=n_ranges),
        )
        readers = [_make_reader(lo, hi, last) for lo, hi, last in bounds]
        result = loader.load(dest_table_logical, readers, override_identity=self._override_identity())
        with self._audit_lock:
            self._loader_audit = self._loader_audit + _AuditCounters.of(result)
        return [error_message(e) for e in result.partition_errors], result.rows_rejected

    @staticmethod
    def _compute_range_bounds(lo: int, hi: int, n: int) -> list[tuple[int, int, bool]]:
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

    def _detect_pk_range_col(self, src_table: str, common_cols: list[str]) -> str | None:
        """Devuelve el nombre de la PK si es una única columna entera presente en ``common_cols``.

        Usa el Inspector de origen (no thread-safe): debe invocarse en serie, nunca en hilos.
        ``None`` si no hay PK de columna única entera o no está en las columnas comunes.
        """
        source = self._side_meta("src")
        try:
            pk = source.get("pk", src_table)
        except SQLAlchemyError:
            return None
        cols = pk.get("constrained_columns") or []
        if len(cols) != 1 or cols[0] not in common_cols:
            return None
        pk_col = cols[0]
        try:
            for column in source.get("columns", src_table):
                if column["name"] == pk_col:
                    return pk_col if isinstance(column.get("type"), Integer) else None
        except SQLAlchemyError:
            return None
        return None

    def _override_identity(self) -> bool:
        """``True`` con destino PostgreSQL: el volcado copia los valores de identity del origen (copia fiel, PD-05).

        Sin ``override_identity``, ``bulk`` rechaza las columnas ``GENERATED ALWAYS AS IDENTITY`` y la tabla quedaba en
        error sin cargar nada (``BULK_IDENTITY_ALWAYS_NEEDS_OVERRIDE``). Con COPY (psycopg 3, 7.2.0) no cuesta nada:
        1M filas en 5,1 s con ``ALWAYS`` y con ``BY DEFAULT``. En el resto de motores ``bulk`` lo ignora.
        """
        return self._cfg.target_engine.dialect.name == "postgresql"

    def _pk_ranges_requested(self) -> bool:
        """``True`` si ``parallel_pk_ranges`` pide particionar por rangos de PK (``"auto"`` o un entero > 1)."""
        ranges = self._cfg.parallel_pk_ranges
        return ranges == "auto" or ranges > 1

    def _resolve_range_count(self, requested: int | Literal["auto"], table_workers: int) -> int:
        """Clampa el nº de rangos para que ``table_workers * rangos`` no exceda el pool (1 con destino SQLite).

        Con ``"auto"`` devuelve el tope por tabla (``ParallelOptions().max_workers``, recortado por el pool sin avisar):
        el número de cada tabla lo decide :meth:`_plan_pk_ranges` cuando se conocen sus filas. Si el motor de destino no
        gana con rangos en ningún volumen medido, devuelve 1 (sin el ``MIN/MAX`` de cada tabla) y lo dice una vez (INFO).
        """
        self._auto_pk_ranges = requested == "auto"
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
                self.logger.warning(
                    "parallel_pk_ranges=%d con %d tablas en paralelo excede la capacidad del pool (%d); "
                    "se degrada a %d rangos.",
                    requested,
                    table_workers,
                    cap,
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
            self.logger.info("parallel_pk_ranges='auto' con destino %s: sin rangos de PK (%s).", dialect, reason)
            return 1
        ceiling = ParallelOptions().max_workers
        cap = self._known_pool_capacity()
        return ceiling if cap is None else max(1, min(ceiling, cap // max(table_workers, 1)))

    def _known_pool_capacity(self) -> int | None:
        """Menor capacidad conocida de los pools de origen y destino (``size + max_overflow``), o ``None``."""
        capacities = [
            DumpOrchestrator._pool_capacity(self._cfg.source_engine),
            DumpOrchestrator._pool_capacity(self._cfg.target_engine),
        ]
        known = [c for c in capacities if c is not None and c > 0]
        return min(known) if known else None

    def _plan_pk_ranges(self, src_table: str, rows: int, ceiling: int) -> int:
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
        self.logger.info(
            "%s: %d rango(s) de PK (parallel_pk_ranges='auto', %d filas): %s",
            src_table,
            plan.workers,
            rows,
            "; ".join(plan.reasons),
        )
        return plan.workers

    # ------------------------------------------------------------------
    # Fase 4 (paralela): carga por niveles topológicos
    # ------------------------------------------------------------------

    def _load_parallel(
        self,
        effective_src_order: list[str],
        src_to_dst: dict[str, str],
        cycle_set: set[str],
        workers: int,
    ) -> list[TableDumpResult]:
        """Carga las tablas en paralelo por nivel topológico FK.

        Tablas de un mismo nivel (sin dependencia FK mutua) se cargan concurrentemente
        (hasta ``workers`` a la vez), cada una con su propia ``BulkCrud`` (no thread-safe).
        Las tablas en ciclos FK se cargan secuencialmente al final. Las columnas comunes y
        la PK de rango se precomputan en serie (Inspector no thread-safe). Resultados
        ordenados por posición de carga.
        """
        cfg = self._cfg
        position_of: dict[str, int] = {t: i for i, t in enumerate(effective_src_order)}

        noncycle = [t for t in effective_src_order if t not in cycle_set]
        cycle_tables = [t for t in effective_src_order if t in cycle_set]
        levels = DumpOrchestrator._topological_levels(noncycle, self._src_insp, cfg.source_schema)

        results: list[TableDumpResult] = []

        for level in levels:
            self._reporter().check("tables")
            # Precomputar columnas y PK de rango en serie (Inspector no es thread-safe)
            precomputed = {src_t: self._precompute_table_meta(src_t, src_to_dst[src_t]) for src_t in level}
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = {
                    pool.submit(
                        self._load_one_table,
                        src_t,
                        src_to_dst[src_t],
                        position_of[src_t],
                        False,
                        precomputed[src_t],
                    ): src_t
                    for src_t in level
                }
                for future in as_completed(futures):
                    result = future.result()
                    results.append(result)
                    self._table_finished(result)
                    self.logger.info(
                        "  (par) %s → %s (%d filas)", futures[future], result.status, result.target_rows_after
                    )

        # Ciclos FK: secuencial con una única crud
        if cycle_tables:
            cycle_crud = self._make_worker_crud()
            for src_t in cycle_tables:
                self._reporter().check("tables")
                dst_t = src_to_dst[src_t]
                common_cols, skipped_cols, col_name_map, pk_col = self._precompute_table_meta(src_t, dst_t)
                result = self._process_table_with_columns(
                    src_t, dst_t, position_of[src_t], True, cycle_crud, common_cols, skipped_cols, col_name_map, pk_col
                )
                results.append(result)
                self._table_finished(result)
                self.logger.info("  (ciclo) %s → %s (%d filas)", src_t, result.status, result.target_rows_after)

        results.sort(key=lambda r: r.load_order_position)
        return results

    def _precompute_table_meta(
        self, src_table: str, dst_table: str
    ) -> tuple[list[str], list[str], dict[str, str], str | None]:
        """Calcula en serie (Inspector no thread-safe) columnas comunes + PK de rango."""
        common_cols, skipped_cols, col_name_map = self._common_columns(src_table, dst_table)
        pk_col = self._detect_pk_range_col(src_table, common_cols) if self._pk_ranges_requested() else None
        return common_cols, skipped_cols, col_name_map, pk_col

    def _load_one_table(
        self,
        src_table: str,
        dst_table: str,
        position: int,
        in_cycle: bool,
        meta: tuple[list[str], list[str], dict[str, str], str | None],
    ) -> TableDumpResult:
        """Tarea de hilo: carga una tabla con su propia ``BulkCrud`` y metadatos precomputados."""
        self._reporter().check("tables")  # G1: las tareas del nivel que aún no empezaron no cargan nada
        crud = self._make_worker_crud()
        common_cols, skipped_cols, col_name_map, pk_col = meta
        return self._process_table_with_columns(
            src_table, dst_table, position, in_cycle, crud, common_cols, skipped_cols, col_name_map, pk_col
        )

    def _reflect_loaded_tables(
        self,
        crud: BulkCrud,
        table_results: list[TableDumpResult],
        src_to_dst: dict[str, str],
    ) -> None:
        """Refleja en ``crud`` las tablas efectivamente cargadas (para la Fase 5a PK sync).

        Bajo carga paralela las ``BulkCrud`` por hilo no pueblan la caché de ``crud``.
        Se reflejan aquí las tablas con carga intentada (``success``/``error``), usando la
        misma convención de nombre lógico que la ruta secuencial, para que
        ``_sync_pk_sequences`` opere sin cambios.
        """
        schema = self._cfg.target_schema
        for res in table_results:
            if res.status not in ("success", "error"):
                continue
            dst = src_to_dst.get(res.table_name)
            if dst is None:
                continue
            dest_logical = f"{schema}.{dst}" if schema else dst
            try:
                crud.reflect_table(dest_logical)
            except SQLAlchemyError as exc:
                self.logger.debug("No se pudo reflejar '%s' para PK sync: %s", dest_logical, exc)

    def _make_worker_crud(self) -> BulkCrud:
        """Crea una ``BulkCrud`` del volcado (la principal o una dedicada por hilo).

        La auditoría es concurrente-segura: ``AuditCsvRepository`` serializa las
        escrituras al mismo CSV mediante un lock por-ruta, por lo que cada worker
        puede registrar inserts en ``bulk_audit_path`` sin intercalar filas. La instancia
        queda registrada para sumar sus contadores de auditoría al resumen del volcado.
        """
        # run() avisa una vez por volcado de la auditoría deshabilitada (for_worker quita el aviso de cada BulkCrud).
        options = self._bulk_options()
        crud = BulkCrud(self._cfg.target_engine, **options.for_worker(run_id=options.audit.run_id).as_kwargs())
        with self._audit_lock:
            self._audit_cruds.append(crud)
        return crud

    def _bulk_options(self) -> BulkOptions:
        """Opciones comunes de las ``BulkCrud`` y los ``ParallelBulkLoader`` del volcado (R15: antes repetidas en los dos).

        v3.0.0: único punto de traducción de los campos planos de ``DumpConfig`` a los paquetes de ``bulk``.
        """
        cfg = self._cfg
        return BulkOptions(
            batch=BatchOptions(
                chunk_size=self._resolve_write_batch_size(), commit_every_n_chunks=cfg.commit_every_n_chunks
            ),
            # F5 (sesión 2026-10-02c): eventos de auditoría con el run_id del volcado.
            audit=AuditOptions(
                csv_path=cfg.bulk_audit_path,
                strict=cfg.bulk_audit_strict,
                sink=cfg.audit_sink,
                run_id=getattr(self, "_audit_run_id", None),  # tests que crean la instancia sin __init__
            ),
            # Fase 4 (sesión 2026-10-01u): filas que el destino no admite, al CSV de rechazos.
            rejects=RejectOptions(on_error=cfg.on_error, csv_path=cfg.rejects_csv_path, max_rejects=cfg.max_rejects),
            # PD-05: copia fiel del origen; Q9: bulk no usa las FK de la tabla destino.
            # L3.2: nan_policy="keep" escribe los NaN en lugar de NULL.
            execution=ExecutionOptions(
                strip_strings=False,
                reflect_foreign_keys=False,
                keep_nan=cfg.nan_policy == "keep",
                coerce_to_table=False,
            ),
        )

    def _resolve_write_batch_size(self) -> int:
        """Filas por lote de escritura: ``write_batch_size`` si se fijó; si no, 20 000 con destino PostgreSQL (sin
        ``commit_every_n_chunks``, para no cambiar cada cuántas filas se confirma) y ``chunk_size`` en el resto (Q5).

        Refactor v0.30.1: lógica centralizada en _core.batching.resolve_write_batch_size() (motor-específico).
        """
        cfg = self._cfg
        if cfg.write_batch_size is not None:
            return cfg.write_batch_size
        return resolve_write_batch_size(
            db_type=None,
            chunk_size=cfg.chunk_size,
            commit_every_n_chunks=cfg.commit_every_n_chunks,
            target_engine=cfg.target_engine,
        )

    def _reset_audit_tracking(self) -> None:
        """Reinicia los contadores de auditoría del volcado (``BulkCrud`` creadas y loaders paralelos)."""
        self._audit_lock = threading.Lock()
        self._audit_cruds: list[BulkCrud] = []
        self._loader_audit = _AuditCounters()

    def _audit_counters(self) -> _AuditCounters:
        """Contadores de auditoría del volcado: los de cada ``BulkCrud`` y los de los loaders paralelos.

        Las ``BulkCrud`` internas de ``ParallelBulkLoader`` no están en ``_audit_cruds``: llegan solo por su resultado.
        """
        with self._audit_lock:
            total = self._loader_audit
            for crud in self._audit_cruds:
                total = total + _AuditCounters.of(crud)
            return total

    def _summarize_audit(self, audit_path: Path | None, desde: datetime) -> DumpAuditSummary | None:
        """``_build_audit_summary`` con los contadores acumulados durante el volcado."""
        counters = self._audit_counters()
        return DumpOrchestrator._build_audit_summary(
            audit_path,
            desde,
            audit_failures=counters.audit_failures,
            audited_rows=counters.audited_rows,
            unaudited_committed_rows=counters.unaudited_committed_rows,
            audit_uncommitted_records=counters.audit_uncommitted_records,
            start_offset=self._audit_offset_if_same_file(audit_path),
        )

    def _audit_offset_if_same_file(self, audit_path: Path | None) -> int | None:
        """Desplazamiento de inicio del CSV, o ``None`` (leerlo entero) si ya no es el mismo fichero.

        Si el CSV tenía una cabecera no válida, la primera escritura lo aparta y crea otro con la misma ruta: el tamaño
        del inicio no sirve para el nuevo, que puede crecer más y hacer que se leyera desde mitad de sus filas.
        """
        offset: int | None = getattr(self, "_audit_start_offset", None)
        if offset is None:
            return None
        if DumpOrchestrator._file_identity(audit_path) != getattr(self, "_audit_start_identity", None):
            return None
        return offset

    def _resolve_max_workers(self, requested: int) -> int:
        """Clampa los workers a la capacidad real de pool de ambos engines.

        Devuelve ``min(requested, capacidad_origen, capacidad_destino)``; degrada con
        warning si el pool no alcanza ``requested``. Si la capacidad no es determinable
        (pool sin ``size()``), respeta ``requested``. Con destino SQLite devuelve siempre 1.
        """
        if requested <= 1:
            return 1
        if self._single_writer_target("max_parallel_tables", requested):
            return 1
        capacities = [
            DumpOrchestrator._pool_capacity(self._cfg.source_engine),
            DumpOrchestrator._pool_capacity(self._cfg.target_engine),
        ]
        known = [c for c in capacities if c is not None and c > 0]
        if known:
            cap = min(known)
            if requested > cap:
                self.logger.warning(
                    "max_parallel_tables=%d excede la capacidad del pool (%d); se degrada a %d. "
                    "Aumenta pool_size/max_overflow para mayor paralelismo.",
                    requested,
                    cap,
                    cap,
                )
                return cap
        return requested

    def _warn_slow_pk_ranges(self, requested: int) -> None:
        """Avisa si ``parallel_pk_ranges > 1`` con destino MySQL/MariaDB, donde la carga por rangos es más lenta.

        Q4 (performance-audit de dump 2026-09-26): a 3,5M filas, 4 rangos tardan +84 % a +94 % frente a la carga
        secuencial (que solapa lectura y escritura), también con 2 y 4 GB de redo log. No se fuerza a 1: es más lento, no
        incorrecto.
        """
        dialect = self._cfg.target_engine.dialect.name
        if dialect not in MYSQL_FAMILY:
            return
        self.logger.warning(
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
        self.logger.warning(
            "%s=%d no se aplica con destino SQLite (admite un solo escritor a la vez); se carga sin paralelismo.",
            option,
            requested,
        )
        return True

    @staticmethod
    def _pool_capacity(engine: Engine) -> int | None:
        """Capacidad del pool (``size + max_overflow``) o ``None`` si no es determinable (:func:`pool_capacity`)."""
        return pool_capacity(engine)

    # ------------------------------------------------------------------
    # Fase 5a: Resincronización de contadores PK
    # ------------------------------------------------------------------

    def _sync_pk_sequences(
        self,
        crud: BulkCrud,
        effective_dst_order: list[str],
    ) -> list[PKSyncResult] | None:
        """Resincroniza los contadores PK en el destino tras la carga masiva.

        Usa las tablas ya reflejadas en ``crud._table_cache`` para evitar una segunda
        ronda de introspección. Si ``DumpConfig.sync_pk_sequences=False``, retorna ``None``.
        Los errores por tabla se capturan en ``PKSyncResult.status="error"`` y no
        interrumpen el volcado.
        """
        if not self._cfg.sync_pk_sequences:
            return None

        # PD-02 (performance-audit de dump 2026-09-25): la caché usa el nombre lógico de la carga ("esquema.tabla" con
        # target_schema); filtrar con el nombre sin esquema no encontraba nada y la Fase 5a no sincronizaba ninguna tabla.
        schema = self._cfg.target_schema
        logical_names = [f"{schema}.{t}" if schema else t for t in effective_dst_order]
        tables = [t for t in logical_names if t in crud._table_cache]
        if not tables:
            self.logger.debug("PK sync: no hay tablas en caché para sincronizar (load vacío).")
            return None

        results = crud.sync_pk_sequences(tables, allow_rewind=self._cfg.truncate_target)

        synced = sum(1 for r in results if r.status == "synced")
        no_rows = sum(1 for r in results if r.status == "no_rows")
        skipped = sum(1 for r in results if r.status == "skipped")
        unsupported = sum(1 for r in results if r.status == "unsupported")
        errors = sum(1 for r in results if r.status == "error")

        self.logger.info(
            "Fase 5a (PK sync): synced=%d, no_rows=%d, skipped=%d, unsupported=%d, errors=%d",
            synced,
            no_rows,
            skipped,
            unsupported,
            errors,
        )
        for r in results:
            if r.status == "error":
                self.logger.warning("  PK sync error %s.%s: %s", r.table_name, r.column_name, r.error_msg)

        return results or None

    # ------------------------------------------------------------------
    # Helpers internos
    # ------------------------------------------------------------------

    def _get_source_tables(self) -> list[str]:
        if self._cfg.tables is not None:
            return sorted(self._cfg.tables)
        names = table_names(self._src_insp, self._cfg.source_schema)
        table_filter = self._cfg.table_filter
        if table_filter is None:
            return names
        selected = [name for name in names if table_filter.matches(name)]
        if not selected:
            raise DumpError(
                f"Ninguna tabla del origen casa con el filtro de tablas (incluir={list(table_filter.include)}, "
                f"excluir={list(table_filter.exclude)})"
            )
        return selected

    def _side_meta(self, side: str) -> TableMetadata:
        """Metadatos precargados de un lado (``"src"``/``"dst"``) o, sin precarga, consulta tabla a tabla."""
        meta = self._src_meta if side == "src" else self._dst_meta
        if meta is not None:
            return meta
        if side == "src":
            return TableMetadata(self._src_insp, self._cfg.source_schema)
        return TableMetadata(self._dst_insp, self._cfg.target_schema)

    def _prefetch_metadata(self, src_tables: list[str], dst_tables: list[str]) -> None:
        """Columnas y PK de origen y columnas de destino de todas las tablas del volcado, por lotes (D2).

        Antes, cada tabla consultaba sus columnas en origen y destino (y su PK con ``parallel_pk_ranges``). Lo que
        no se pueda precargar se consulta tabla a tabla al pedirlo, con el mismo error que antes.
        """
        cfg = self._cfg
        src_kinds: list[MetadataKind] = ["columns", "pk"] if self._pk_ranges_requested() else ["columns"]
        try:
            self._src_meta = prefetch_table_metadata(self._src_insp, cfg.source_schema, src_tables, kinds=src_kinds)
            self._dst_meta = prefetch_table_metadata(self._dst_insp, cfg.target_schema, dst_tables, kinds=["columns"])
        except SQLAlchemyError as exc:
            self.logger.debug("Precarga de metadatos fallida (%s); se consultan tabla a tabla.", exc)

    def _sqlite_temporal_columns(
        self, src_to_dst: dict[str, str], src_tables: list[str]
    ) -> dict[str, dict[str, TemporalParser]]:
        """Con origen SQLite, columnas de fecha u hora de cada tabla y su conversión desde texto ISO (G33, 4.4.0).

        Se calcula en serie tras la precarga de metadatos: la carga paralela solo lee el resultado (el ``Inspector`` no
        es thread-safe). Una tabla cuyas columnas no se pueden leer se carga sin conversión, como antes. Qué columnas se
        convierten depende también del tipo en el destino (:func:`_sqlite_temporal_parsers`).
        """
        if self._cfg.source_engine.dialect.name != "sqlite":
            return {}
        parsers: dict[str, dict[str, TemporalParser]] = {}
        for table in src_tables:
            try:
                found = _sqlite_temporal_parsers(
                    self._side_meta("src").get("columns", table),
                    self._side_meta("dst").get("columns", src_to_dst[table]),
                )
            except SQLAlchemyError:
                continue
            if found:
                parsers[table] = found
        return parsers

    def _typed_chunks(self, src_table: str, chunks: Iterator[pd.DataFrame]) -> Iterator[pd.DataFrame]:
        """``chunks`` con las fechas en texto de un origen SQLite convertidas (:meth:`_sqlite_temporal_columns`)."""
        parsers = getattr(self, "_temporal_parsers", {}).get(src_table)
        typed = _parse_temporal_text(chunks, parsers) if parsers else chunks
        read_plan = getattr(self, "_read_plans", {}).get(src_table)
        if read_plan is None or not read_plan.policy.transforms:
            return typed
        return (read_plan.policy.apply(chunk) for chunk in typed)

    def _common_columns(self, src_table: str, dst_table: str) -> tuple[list[str], list[str], dict[str, str]]:
        """Retorna (columnas_comunes_origen, columnas_omitidas, mapa_origen→destino).

        El mapa permite renombrar el DataFrame antes del INSERT cuando la BD
        destino tiene el mismo nombre de columna en distinto case (p.ej. origen
        ``UserID`` → destino ``userid`` en una BD case-sensitive).
        Acepta nombres distintos para origen (``src_table``) y destino (``dst_table``)
        para soportar motores con diferente sensibilidad a mayúsculas.
        """
        src = [c["name"] for c in self._side_meta("src").get("columns", src_table)]
        dst_by_lower = {c["name"].lower(): c["name"] for c in self._side_meta("dst").get("columns", dst_table)}
        generated = {name.lower() for name in self._generated_target_columns(src_table, dst_table)}
        common = [name for name in src if name.lower() in dst_by_lower and name.lower() not in generated]
        skipped = [name for name in src if name.lower() not in dst_by_lower]
        name_map = {name: dst_by_lower[name.lower()] for name in common}
        return common, skipped, name_map

    def _generated_target_columns(self, src_table: str, dst_table: str) -> list[str]:
        """Columnas del origen cuyo destino calcula el motor (TY-08, 9.1.0): no se leen ni se escriben.

        Columnas calculadas y ``rowversion`` del destino (:func:`is_generated_column`). No cuentan como omitidas
        (``skipped_columns``) para que :meth:`DumpPlan.fingerprint` no cambie.
        """
        dst_generated = {
            c["name"].lower() for c in self._side_meta("dst").get("columns", dst_table) if is_generated_column(c)
        }
        if not dst_generated:
            return []
        return [
            c["name"] for c in self._side_meta("src").get("columns", src_table) if c["name"].lower() in dst_generated
        ]

    def _pair_counts(self, src_table: str, dst_table: str) -> tuple[int, int]:
        """``COUNT(*)`` del origen y del destino a la vez (9.1.0, D-03): el del destino en un hilo, con su engine.

        Antes eran dos consultas seguidas por tabla; con motores distintos (o un origen remoto) cada una espera a su
        servidor. Cada lado usa una conexión de su propio pool. Con el mismo engine en los dos lados o con SQLite (una
        base en memoria no se comparte entre hilos) se cuentan uno tras otro.
        """
        cfg = self._cfg
        estimate = self._source_estimates.get(src_table)
        if estimate is not None:
            return estimate, self._safe_count(cfg.target_engine, dst_table, cfg.target_schema)
        if cfg.source_engine is cfg.target_engine or "sqlite" in (
            cfg.source_engine.dialect.name,
            cfg.target_engine.dialect.name,
        ):
            return (
                self._safe_count(cfg.source_engine, src_table, cfg.source_schema),
                self._safe_count(cfg.target_engine, dst_table, cfg.target_schema),
            )
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="dump-count") as pool:
            target = pool.submit(self._safe_count, cfg.target_engine, dst_table, cfg.target_schema)
            source = self._safe_count(cfg.source_engine, src_table, cfg.source_schema)
            return source, target.result()

    def _estimate_source_rows(self, tables: list[str]) -> dict[str, int | None]:
        """Filas estimadas del origen con ``row_count_mode="estimate"`` (una consulta); ``{}`` si no aplica o falla."""
        cfg = self._cfg
        if not cfg.collect_row_counts or cfg.row_count_mode != "estimate":
            return {}
        try:
            return estimate_row_counts(cfg.source_engine, cfg.source_schema, tables)
        except SQLAlchemyError as exc:
            self.logger.warning("Sin filas estimadas del origen (%s): se cuentan con COUNT(*)", type(exc).__name__)
            return {}

    def _safe_count(self, engine: Engine, table: str, schema: str | None) -> int:
        try:
            return DumpOrchestrator._count_rows(engine, table, schema)
        except SQLAlchemyError:
            return -1

    # ------------------------------------------------------------------
    # Helpers estáticos: conteo, grafo FK y orden topológico
    # ------------------------------------------------------------------

    @staticmethod
    def _count_rows(engine: Engine, table: str, schema: str | None) -> int:
        """Cuenta filas de una tabla usando una conexión del engine dado."""
        quoted = quote_table(table, schema, engine)
        with engine.connect() as conn:
            result = conn.execute(text(f"SELECT COUNT(*) FROM {quoted}"))
            # SQLAlchemy 2.1: un text() sin columnas tipadas infiere un resultado sin tipo y mypy pide la anotación.
            val: Any = result.scalar_one()
            return int(val) if val is not None else 0

    _build_fk_graph = staticmethod(_fk_graph.build_fk_graph)

    _referred_tables = staticmethod(_fk_graph.referred_tables)

    _topological_levels = staticmethod(_fk_graph.topological_levels)

    _topological_sort = staticmethod(_fk_graph.topological_sort)

    _find_cycle_components = staticmethod(_fk_graph.find_cycle_components)

    _build_cycle_adj = staticmethod(_fk_graph.build_cycle_adj)

    _bfs_component = staticmethod(_fk_graph.bfs_component)

    _file_size = staticmethod(_audit_summary.file_size)

    _file_identity = staticmethod(_audit_summary.file_identity)

    _read_audit_csv = staticmethod(_audit_summary.read_audit_csv)

    _build_audit_summary = staticmethod(_audit_summary.build_audit_summary)

    @staticmethod
    def _warn_sqlite_source(source: Engine, target: Engine) -> None:
        """Advierte de un origen SQLite: sin tipos, fechas y DECIMAL no llegan como ``datetime``/``Decimal``.

        PD-07 (performance-audit de dump 2026-09-25): SQLite no tiene tipos de columna, así que el driver entrega las
        fechas como texto y los DECIMAL como ``float``. Un destino servidor convierte el texto; un destino SQLite rechaza
        las fechas como texto (``SQLite DateTime type only accepts Python datetime…``) y los DECIMAL pierden precisión.
        Desde 4.4.0 (G33) el texto ISO se convierte al leer (:meth:`_typed_chunks`); el aviso queda por los DECIMAL y
        las fechas que no son ISO.
        """
        if source.dialect.name != "sqlite":
            return
        DumpOrchestrator.logger.warning(DumpOrchestrator._sqlite_source_message(target.dialect.name))

    @staticmethod
    def _sqlite_source_message(target_dialect: str) -> str:
        """Texto del aviso de origen SQLite (log de ``__init__`` y ``SQLITE_SOURCE`` de :meth:`plan`).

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

    def _warn_large_batch_with_lobs(self, dst_tables: list[str]) -> None:
        """Advierte si el lote de escritura es alto para MariaDB/MySQL y alguna tabla destino tiene columnas LOB/JSON.

        Filas con TEXT/BLOB/JSON extensos pueden producir paquetes INSERT que superen ``max_allowed_packet`` del
        servidor (16 MB por defecto en MariaDB antiguas), con ``Lost connection to server during query`` (error 2013).
        Paso 2.3 del roadmap de dump (2026-09-26): antes se avisaba en todos los volcados a estos motores, aunque ninguna
        tabla tuviera esas columnas (sin ellas, lotes de 5000 no dieron errores).
        """
        engine = self._cfg.target_engine
        if engine.dialect.name not in MYSQL_FAMILY or self._cfg.max_chunk_bytes is not None:
            return  # con max_chunk_bytes el lote ya se acota por bytes (L2.5)
        batch = self._resolve_write_batch_size()
        if batch <= 1000:
            return
        lob_tables: list[str] = []
        for table in dst_tables:
            try:
                columns = self._side_meta("dst").get("columns", table)
            except SQLAlchemyError:
                continue
            if any(isinstance(col["type"], (sqltypes.Text, sqltypes.LargeBinary, sqltypes.JSON)) for col in columns):
                lob_tables.append(table)
        if not lob_tables:
            return
        self.logger.warning(
            "Lote de escritura de %d filas con destino %s y columnas TEXT/BLOB/JSON en %s: puede causar 'Lost "
            "connection to server during query' (max_allowed_packet excedido). Considera write_batch_size=500 o menos, "
            "o aumentar max_allowed_packet en el servidor.",
            batch,
            engine.dialect.name,
            ", ".join(lob_tables[:5]) + (f" y {len(lob_tables) - 5} más" if len(lob_tables) > 5 else ""),
        )

    @staticmethod
    def _warn_pool_config(engine: Engine) -> None:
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
            DumpOrchestrator.logger.warning(
                "El engine destino (%s) no tiene pool_pre_ping=True. "
                "Crea el engine con create_engine(url, pool_pre_ping=True, pool_recycle=3600) "
                "o usa SyncDatabaseManager.get_sqlalchemy_engine().",
                engine.dialect.name,
            )
        recycle: int = getattr(engine.pool, "_recycle", -1)
        if recycle < 0:
            DumpOrchestrator.logger.warning(
                "El engine destino (%s) no tiene pool_recycle configurado. "
                "Sin rotación de conexiones, 'Server has gone away' puede ocurrir en volcados largos. "
                "Añade pool_recycle=3600 al create_engine() o usa SyncDatabaseManager.get_sqlalchemy_engine().",
                engine.dialect.name,
            )
