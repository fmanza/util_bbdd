"""Vista previa del volcado (``DumpOrchestrator.plan``): tablas, columnas y avisos, sin escribir en el destino.

Separado de ``orchestrator`` en 9.9.2 (división de ficheros grandes) sin cambios de comportamiento. El análisis de la
fase 1 (orden de carga y metadatos precargados) lo sigue haciendo ``DumpOrchestrator``: aquí se convierte en un plan.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Inspector
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.sql import sqltypes

from util_bbdd.bulk._support.dialect import MYSQL_FAMILY

from .._core.exceptions import DumpError
from ..bulk._support.key_values import base_type
from ..metadata import facts
from ..metadata.reflection import TableMetadata
from ..metadata.visibility import sees_every_table
from ._catalog import generated_target_columns
from ._column_match import match_columns
from ._constraints import _SUPPORTED_DIALECTS as _SUPPORTED_CONSTRAINT_DIALECTS
from ._engine_warnings import sqlite_source_key
from ._fk_graph import FkEdges, outside_children, referred_tables
from ._models import DumpConfig, DumpPlan, DumpPlanTable, DumpPlanWarning
from ._read_plans import build_read_plans, source_raw_types
from ._source_snapshot import snapshot_mode
from ._sql_utils import plain_text, quote_identifier, quote_table
from ._value_policies import is_unsupported, type_warnings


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


def check_target_collisions(src_to_dst: dict[str, str]) -> None:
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


def is_required(column: Any) -> bool:
    """Columna del destino que necesita un valor en cada INSERT: sin nulos, sin valor por defecto y no generada."""
    return (
        not column.get("nullable", True)
        and column.get("default") is None
        and column.get("autoincrement") is not True
        and not column.get("identity")
        and not column.get("computed")
    )


class PlanBuilder:
    """Construye el :class:`DumpPlan` de un análisis ya hecho.

    ``common_columns`` es el emparejado de columnas del orquestador (``(origen, omitidas, mapa)``) y ``fk_edges`` consulta
    las FK hacia el schema destino solo si hacen falta.
    """

    def __init__(
        self,
        cfg: DumpConfig,
        src_insp: Inspector,
        source: TableMetadata,
        target: TableMetadata,
        common_columns: Callable[[str, str], tuple[list[str], list[str], dict[str, str]]],
        fk_edges: FkEdges,
    ) -> None:
        self._cfg = cfg
        self._src_insp = src_insp
        self._source = source
        self._target = target
        self._common_columns = common_columns
        self._target_fk_edges = fk_edges
        self._not_read: dict[str, set[str]] = {}

    def build(self, analysis: _Analysis) -> DumpPlan:
        """Plan de ``analysis``."""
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
            referred = referred_tables(src_tables, self._src_insp, cfg.source_schema)
            inside = {t.lower() for t in src_tables}
            self._not_read = self._omitted_columns(src_to_dst, effective_src_order)
            tables = tuple(
                self._plan_table(
                    t, src_to_dst.get(t), position_of.get(t, -1), t in in_cycle, referred.get(t, []), inside, warnings
                )
                for t in load_order
            )
        except SQLAlchemyError as exc:
            raise DumpError(f"Error analizando columnas de origen/destino para el volcado: {exc}") from exc
        warnings.extend(
            DumpPlanWarning.from_catalog("FK_CYCLE", "fk_cycle", tables=", ".join(group)) for group in cycles
        )
        warnings.extend(self._outside_children_warnings(analysis))
        warnings.extend(self._consistent_read_warnings(src_tables))
        dialect = cfg.target_engine.dialect.name
        constraints_managed = dialect in _SUPPORTED_CONSTRAINT_DIALECTS
        if not constraints_managed:
            warnings.append(
                DumpPlanWarning.from_catalog("CONSTRAINTS_NOT_MANAGED", "constraints_not_managed", engine=dialect)
            )
        if cfg.source_engine.dialect.name == "sqlite":
            warnings.append(DumpPlanWarning.from_catalog("SQLITE_SOURCE", sqlite_source_key(dialect)))
        return DumpPlan(
            load_order=load_order,
            cycles=cycles,
            missing_target=missing_in_dst,
            tables=tables,
            warnings=tuple(warnings),
            constraints_managed=constraints_managed,
        )

    def _consistent_read_warnings(self, src_tables: list[str]) -> list[DumpPlanWarning]:
        """Límites de ``read_consistency="snapshot"`` en este origen (ADR-007)."""
        cfg = self._cfg
        engine = cfg.source_engine
        found: list[DumpPlanWarning] = []
        if snapshot_mode(cfg) == "single" and (cfg.max_parallel_tables > 1 or cfg.parallel_pk_ranges != 1):
            found.append(
                DumpPlanWarning.from_catalog(
                    "CONSISTENT_READ_SERIALIZED", "consistent_read_serialized", engine=engine.dialect.name
                )
            )
        if cfg.read_consistency == "snapshot" and engine.dialect.name in MYSQL_FAMILY:
            try:
                with engine.connect() as conn:
                    engines = {t.lower(): e for t, e in facts.storage_engines(conn, cfg.source_schema).items()}
            except SQLAlchemyError as exc:
                raise DumpError(f"Error leyendo el tipo de las tablas del origen: {exc}") from exc
            found.extend(
                DumpPlanWarning.from_catalog(
                    "CONSISTENT_READ_NON_TRANSACTIONAL",
                    "consistent_read_non_transactional",
                    table,
                    storage=engines[table.lower()],
                )
                for table in src_tables
                if engines.get(table.lower(), "InnoDB").lower() != "innodb"
            )
        return found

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
        """Entrada del plan para una tabla; añade a ``warnings`` los avisos de la tabla.

        ``referred`` son las tablas a las que apunta por FK e ``inside``, las del volcado en minúsculas.
        """
        outside = tuple(sorted({r for r in referred if r and r.lower() not in inside}))
        if outside:
            warnings.append(
                DumpPlanWarning.from_catalog(
                    "OUTSIDE_REFERENCES", "outside_references", src_table, tables=", ".join(outside)
                )
            )
        if dst_table is None:
            warnings.append(DumpPlanWarning.from_catalog("MISSING_TARGET", "missing_target", src_table))
            return DumpPlanTable(src_table, None, position, in_cycle, outside_references=outside)
        common, skipped, name_map = self._common_columns(src_table, dst_table)
        generated = generated_target_columns(self._source, self._target, src_table, dst_table)
        if self._cfg.type_check != "off":
            warnings.extend(self._type_check_warnings(src_table, dst_table, common, name_map))
        dst_columns = self._target.get("columns", dst_table)
        covered = set(match_columns(common + generated, [c["name"] for c in dst_columns], src_table).values())
        required = tuple(c["name"] for c in dst_columns if c["name"] not in covered and is_required(c))
        if not common:
            warnings.append(DumpPlanWarning.from_catalog("NO_COMMON_COLUMNS", "no_common_columns", src_table))
        elif skipped:
            warnings.append(
                DumpPlanWarning.from_catalog(
                    "SKIPPED_COLUMNS", "skipped_columns", src_table, columns=", ".join(skipped)
                )
            )
        if generated:
            warnings.append(
                DumpPlanWarning.from_catalog(
                    "GENERATED_TARGET_COLUMNS", "generated_target_columns", src_table, columns=", ".join(generated)
                )
            )
        if required and common:
            warnings.append(
                DumpPlanWarning.from_catalog(
                    "REQUIRED_TARGET_COLUMNS", "required_target_columns", src_table, columns=", ".join(required)
                )
            )
        not_read = self._not_read.get(src_table, set())
        copied = tuple((name, name_map.get(name, name)) for name in common if name not in not_read)
        return DumpPlanTable(src_table, dst_table, position, in_cycle, tuple(skipped), required, outside, copied)

    def _omitted_columns(self, src_to_dst: dict[str, str], tables: list[str]) -> dict[str, set[str]]:
        """Por tabla, columnas que ``unsupported_columns="skip"`` o ``bfile_mode="skip"`` dejan sin leer."""
        if "skip" not in (self._cfg.unsupported_columns, self._cfg.bfile_mode):
            return {}
        plans = build_read_plans(self._cfg, self._source, self._target, src_to_dst, tables)
        return {table: plan.skip for table, plan in plans.items()}

    def _outside_children_warnings(self, analysis: _Analysis) -> list[DumpPlanWarning]:
        """Avisos ``TRUNCATE_OUTSIDE_CHILDREN`` (D-4, 9.6.0) y ``TRUNCATE_CHILDREN_UNKNOWN`` del plan."""
        if not self._cfg.truncate_target:
            return []
        source_of = {dst: src for src, dst in analysis.src_to_dst.items()}
        dialect = self._cfg.target_engine.dialect.name
        orphans = dialect in MYSQL_FAMILY or (dialect == "sqlite" and not self._target_enforces_fks())
        warnings = [
            DumpPlanWarning.from_catalog(
                "TRUNCATE_OUTSIDE_CHILDREN",
                "truncate_children_orphaned" if orphans else "truncate_children_blocked",
                source_of.get(table, table),
                tables=", ".join(children),
            )
            for table, children in outside_children(analysis.effective_dst_order, self._target_fk_edges).items()
        ]
        # information_schema calla las tablas sin permiso, y con las FK desactivadas el servidor deja vaciar la referenciada.
        # En los demás motores el vaciado falla (11.1.0)
        if (
            dialect in MYSQL_FAMILY
            and analysis.effective_dst_order
            and not sees_every_table(self._cfg.target_engine, self._cfg.target_schema)
        ):
            warnings.append(DumpPlanWarning.from_catalog("TRUNCATE_CHILDREN_UNKNOWN", "truncate_children_unknown"))
        return warnings

    def _target_enforces_fks(self) -> bool:
        with self._cfg.target_engine.connect() as conn:
            return facts.foreign_keys_enabled(conn)

    def _type_check_warnings(
        self, src_table: str, dst_table: str, common: list[str], name_map: dict[str, str]
    ) -> list[DumpPlanWarning]:
        """Avisos de tipos de la tabla (L3.1): pareja a pareja y, con ``profile_data``, mirando los datos."""
        cfg = self._cfg
        src_by_name = {c["name"]: c for c in self._source.get("columns", src_table)}
        dst_by_name = {c["name"]: c for c in self._target.get("columns", dst_table)}
        found: list[DumpPlanWarning] = []
        src_dialect = cfg.source_engine.dialect.name
        unknown = [c for c in src_by_name.values() if isinstance(base_type(c.get("type")), sqltypes.NullType)]
        raw_types = source_raw_types(cfg, src_table) if unknown else {}
        for column in unknown:
            name = column["name"]
            if is_unsupported(src_dialect, column, raw_types.get(name.lower())):
                found.append(
                    DumpPlanWarning.from_catalog(
                        "TYPE_UNSUPPORTED_SOURCE",
                        "unsupported_source",
                        src_table,
                        column=name,
                        policy=cfg.unsupported_columns,
                    )
                )
        for name in common:
            src, dst = src_by_name.get(name), dst_by_name.get(name_map.get(name, name))
            if src is None or dst is None:
                continue
            for code, key, params in type_warnings(
                src,
                dst,
                cfg.target_engine.dialect.name,
                empty_string_policy=cfg.empty_string_policy,
                source_dialect=src_dialect,
                timezone_policy=cfg.timezone_policy,
            ):
                if code == "TYPE_NARROWING" and cfg.profile_data and self._fits(src_table, name, dst):
                    continue
                found.append(DumpPlanWarning.from_catalog(code, key, src_table, **params))
        return found

    def _fits(self, src_table: str, column: str, dst: Any) -> bool:
        """``profile_data``: el texto más largo de la columna del origen cabe en la columna del destino."""
        cfg = self._cfg
        length = getattr(base_type(dst.get("type")), "length", None)
        if not length:
            return False
        # D-9 (9.6.0): LENGTH de MySQL/MariaDB cuenta bytes y daba por largo un texto con tildes que sí cabía.
        source_dialect = cfg.source_engine.dialect.name
        fn = "LEN" if source_dialect == "mssql" else "CHAR_LENGTH" if source_dialect in MYSQL_FAMILY else "LENGTH"
        quoted = quote_identifier(column, cfg.source_engine)
        sql = f"SELECT MAX({fn}({quoted})) FROM {quote_table(src_table, cfg.source_schema, cfg.source_engine)}"
        try:
            with cfg.source_engine.connect() as conn:
                longest = conn.execute(plain_text(sql)).scalar()
        except SQLAlchemyError:
            return False
        return longest is None or int(longest) <= int(length)
