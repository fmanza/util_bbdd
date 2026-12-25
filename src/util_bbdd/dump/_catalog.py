"""Tablas y columnas de los dos lados del volcado: qué se lee, qué se empareja y con qué conversión de fechas.

Separado de ``orchestrator`` en 9.9.2 (división de ficheros grandes) sin cambios de comportamiento; ``DumpOrchestrator``
conserva los metadatos precargados y los métodos que ya se usaban desde fuera (``_common_columns``…) como delegados.
"""

from __future__ import annotations

from sqlalchemy import Inspector, Integer
from sqlalchemy.exc import SQLAlchemyError

from util_bbdd.bulk._support.validation import is_generated_column

from .._core.exceptions import DumpError
from ..metadata.reflection import TableMetadata, table_names, unreadable_tables
from ._column_match import match_columns
from ._models import DumpConfig
from ._source_reader import TemporalParser, _sqlite_temporal_parsers


def source_tables(cfg: DumpConfig, inspector: Inspector) -> list[str]:
    """Tablas del origen que se vuelcan: las de ``cfg.tables`` o las del schema que pasan ``cfg.table_filter``."""
    if cfg.tables is not None:
        requested = sorted(set(cfg.tables))  # DP-5 (10.1.0): repetida, una tabla sin PK se cargaba dos veces
        _check_source_exists(requested, cfg.source_schema, inspector)
        return requested
    names = table_names(inspector, cfg.source_schema)
    table_filter = cfg.table_filter
    if table_filter is None:
        return names
    selected = [name for name in names if table_filter.matches(name)]
    if not selected:
        raise DumpError(
            f"Ninguna tabla del origen casa con el filtro de tablas (incluir={list(table_filter.include)}, "
            f"excluir={list(table_filter.exclude)})"
        )
    return selected


def _check_source_exists(requested: list[str], schema: str | None, inspector: Inspector) -> None:
    """Falla si alguna tabla pedida no está en el origen (DP-2, 10.1.0): se vaciaba la del destino y no se cargaba nada."""
    if missing := unreadable_tables(inspector, schema, requested):
        raise DumpError(
            f"No están en el origen o no se pueden leer: {', '.join(missing[:5])}{'…' if len(missing) > 5 else ''}. "
            "No se ha tocado el destino.",
            code="DUMP_SOURCE_TABLES_NOT_FOUND",
            params={"tables": missing},
        )


def common_columns(
    source: TableMetadata, target: TableMetadata, src_table: str, dst_table: str
) -> tuple[list[str], list[str], dict[str, str]]:
    """Retorna (columnas_comunes_origen, columnas_omitidas, mapa_origen→destino).

    El mapa permite renombrar el DataFrame antes del INSERT cuando la BD
    destino tiene el mismo nombre de columna en distinto case (p.ej. origen
    ``UserID`` → destino ``userid`` en una BD case-sensitive).
    Acepta nombres distintos para origen (``src_table``) y destino (``dst_table``)
    para soportar motores con diferente sensibilidad a mayúsculas.
    """
    src = [c["name"] for c in source.get("columns", src_table)]
    matched = match_columns(src, [c["name"] for c in target.get("columns", dst_table)], src_table)
    generated = set(generated_target_columns(source, target, src_table, dst_table))
    common = [name for name in src if name in matched and name not in generated]
    skipped = [name for name in src if name not in matched]
    return common, skipped, {name: matched[name] for name in common}


def check_column_collisions(
    source: TableMetadata, target: TableMetadata, src_to_dst: dict[str, str], src_tables: list[str]
) -> None:
    """Empareja las columnas de todas las tablas antes de tocar el destino (DP-4, 10.6.0): falla si hay alguna duda.

    Una tabla cuyas columnas no se pueden leer sigue: da su error al planificarla o al cargarla.
    """
    for table in src_tables:
        try:
            src = [c["name"] for c in source.get("columns", table)]
            dst = [c["name"] for c in target.get("columns", src_to_dst[table])]
        except SQLAlchemyError:
            continue
        match_columns(src, dst, table)


def generated_target_columns(source: TableMetadata, target: TableMetadata, src_table: str, dst_table: str) -> list[str]:
    """Columnas del origen cuyo destino calcula el motor (TY-08, 9.1.0): no se leen ni se escriben.

    Columnas calculadas y ``rowversion`` del destino (:func:`is_generated_column`). No cuentan como omitidas
    (``skipped_columns``) para que :meth:`DumpPlan.fingerprint` no cambie.
    """
    columns = target.get("columns", dst_table)
    dst_generated = {c["name"] for c in columns if is_generated_column(c)}
    if not dst_generated:
        return []
    src = [c["name"] for c in source.get("columns", src_table)]
    return [
        name
        for name, dst in match_columns(src, [c["name"] for c in columns], src_table).items()
        if dst in dst_generated
    ]


def sqlite_temporal_columns(
    cfg: DumpConfig, source: TableMetadata, target: TableMetadata, src_to_dst: dict[str, str], src_tables: list[str]
) -> dict[str, dict[str, TemporalParser]]:
    """Con origen SQLite, columnas de fecha u hora de cada tabla y su conversión desde texto ISO (G33, 4.4.0).

    Se calcula en serie tras la precarga de metadatos: la carga paralela solo lee el resultado (el ``Inspector`` no
    es thread-safe). Una tabla cuyas columnas no se pueden leer se carga sin conversión, como antes. Qué columnas se
    convierten depende también del tipo en el destino (:func:`_sqlite_temporal_parsers`).
    """
    if cfg.source_engine.dialect.name != "sqlite":
        return {}
    parsers: dict[str, dict[str, TemporalParser]] = {}
    for table in src_tables:
        try:
            found = _sqlite_temporal_parsers(
                source.get("columns", table),
                target.get("columns", src_to_dst[table]),
                table,
            )
        except SQLAlchemyError:
            continue
        if found:
            parsers[table] = found
    return parsers


def detect_pk_range_col(source: TableMetadata, src_table: str, common_cols: list[str]) -> str | None:
    """Devuelve el nombre de la PK si es una única columna entera presente en ``common_cols``.

    Usa el Inspector de origen (no thread-safe): debe invocarse en serie, nunca en hilos.
    ``None`` si no hay PK de columna única entera o no está en las columnas comunes.
    """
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
