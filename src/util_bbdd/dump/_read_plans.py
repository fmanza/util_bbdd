"""Cómo se lee cada columna del origen (L3.1/L3.2): proyecciones, columnas que no se leen y política de valores.

Separado de ``orchestrator`` en 9.9.2 (división de ficheros grandes) sin cambios de comportamiento.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.sql import sqltypes

from ..metadata.column_types import oracle_data_types
from ..metadata.reflection import TableMetadata
from ._column_match import match_columns
from ._models import DumpConfig
from ._sql_utils import quote_identifier
from ._value_policies import (
    ChunkPolicy,
    as_text,
    blocks_server_copy,
    build_chunk_policy,
    is_bfile,
    is_unsupported,
    only_for_python,
    projection,
)


@dataclass
class _ReadPlan:
    """Lectura de una tabla del origen (L3.1/L3.2): proyecciones, columnas que no se leen y política de valores."""

    expressions: dict[str, str] = field(default_factory=dict)
    skip: set[str] = field(default_factory=set)
    policy: ChunkPolicy = field(default_factory=lambda: ChunkPolicy(""))
    #: Alguna columna necesita convertirse: la tabla no se puede copiar dentro del servidor.
    blocks_server_copy: bool = False


def source_raw_types(cfg: DumpConfig, src_table: str) -> dict[str, str]:
    """Tipos del catálogo de Oracle de las columnas que SQLAlchemy no reconoce (``NullType``); vacío en otros."""
    if cfg.source_engine.dialect.name != "oracle":
        return {}
    return oracle_data_types(cfg.source_engine, cfg.source_schema, src_table)


def build_read_plans(
    cfg: DumpConfig, source: TableMetadata, target_meta: TableMetadata, src_to_dst: dict[str, str], tables: list[str]
) -> dict[str, _ReadPlan]:
    """Proyecciones, columnas omitidas y políticas de cada tabla (L3.1/L3.2), en serie (``Inspector``)."""
    src_dialect = cfg.source_engine.dialect.name
    dst_dialect = cfg.target_engine.dialect.name
    plans: dict[str, _ReadPlan] = {}
    for table in tables:
        dst_table = src_to_dst.get(table)
        if dst_table is None:
            continue
        try:
            src_cols = source.get("columns", table)
            dst_by_name = {c["name"]: c for c in target_meta.get("columns", dst_table)}
        except SQLAlchemyError:
            continue
        matched = match_columns([c["name"] for c in src_cols], dst_by_name, table)
        raw_types = (
            source_raw_types(cfg, table) if any(isinstance(c.get("type"), sqltypes.NullType) for c in src_cols) else {}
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
            target = dst_by_name.get(matched.get(name, ""))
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
