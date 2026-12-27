"""Vista previa de una carga bulk sin escribir (``BulkCrud.preview``, 7.1.0, util_bbdd_web G67).

Antes de ``bulk_insert_from_df``/``bulk_update_from_df``/``bulk_delete_from_df``, comprueba qué columnas del
``DataFrame`` corresponden a la tabla, qué falta para la operación (columnas obligatorias, clave primaria, columnas
``GENERATED ALWAYS AS IDENTITY``) y cuántas filas del destino tocaría un ``UPDATE``/``DELETE``. No escribe nada: solo
refleja la tabla y, para contar coincidencias, hace ``SELECT count(*)`` por bloques de claves, con la consulta propia de
cada motor desde 7.2.0 (``_execution/match_count.py``).

Los problemas no se lanzan: van en :attr:`BulkPreview.issues` con un código estable, para mostrarlos todos a la vez.
"""

from __future__ import annotations

import hashlib
import json

from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Literal

import pandas as pd

from sqlalchemy import Engine, Table

from ._execution.match_count import count_pk_matches
from ._execution.staging_update import resolve_update_strategy
from ._models import BulkUpdateStrategy
from ._support.coerce import TableCoercer
from ._support.validation import ColumnMatcher, is_identity_pk, sendable_columns

PreviewOperation = Literal["insert", "update", "delete"]


@dataclass(frozen=True)
class BulkPreviewIssue:
    """Un problema que impide la carga (7.1.0).

    Attributes:
        code: Código estable: ``BULK_PREVIEW_UNKNOWN_COLUMNS``, ``BULK_PREVIEW_MAPPING_NOT_IN_FRAME``,
            ``BULK_PREVIEW_NO_COLUMNS``, ``BULK_PREVIEW_MISSING_REQUIRED``, ``BULK_PREVIEW_NO_PRIMARY_KEY``,
            ``BULK_PREVIEW_MISSING_PRIMARY_KEY``, ``BULK_PREVIEW_NOTHING_TO_UPDATE``, ``BULK_PREVIEW_IDENTITY_CONFLICT``,
            ``BULK_PREVIEW_IDENTITY_ALWAYS`` o ``BULK_PREVIEW_REPEATED_TARGET`` (10.3.0).
        params: Datos del problema (``columns`` con los nombres, si los hay).
    """

    code: str
    params: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class BulkPreview:
    """Resultado de :meth:`BulkCrud.preview <util_bbdd.bulk.BulkCrud.preview>` (7.1.0).

    Attributes:
        operation: ``insert``, ``update`` o ``delete``.
        table: Nombre de la tabla tal como se pidió (``schema.tabla`` o ``tabla``).
        table_columns: Columnas de la tabla, en su orden.
        primary_key: Columnas de la clave primaria (vacío si no tiene).
        mapping: Columna del ``DataFrame`` → columna de la tabla (nombre real), de las que se cargarán.
        ignored_columns: Columnas del ``DataFrame`` que no se cargan.
        sent_columns: Columnas de la tabla que se enviarían (en un borrado, la clave primaria).
        issues: Problemas que impiden la carga; vacío si se puede cargar.
        rows: Filas del ``DataFrame``.
        matches: Filas **distintas** del destino con la misma clave primaria que alguna del ``DataFrame``; ``None``
            si no se cuentan (sin clave primaria en el ``DataFrame``, con problemas o ``count_matches=False``).
        update_strategy: Solo en ``update`` (7.2.0, util_bbdd_web G72): si el UPDATE irá por tabla temporal o fila a
            fila y por qué (:class:`~util_bbdd.bulk.BulkUpdateStrategy`); se calcula también con
            ``count_matches=False`` (es una lectura del catálogo). ``None`` en ``insert`` y ``delete``. No entra en
            :meth:`fingerprint`.
        unconvertible: Columna de la tabla → textos del ``DataFrame`` que no son del tipo de la columna (9.5.0, con
            ``coerce_to_table``): se enviarán como están y lo normal es que el motor los rechace (una fecha en otro
            formato puede aceptarla). Solo recuentos, nunca los valores. No impiden la carga ni entran en
            :meth:`fingerprint`.
        warnings: Avisos que no impiden la carga (9.5.0): ``BULK_PREVIEW_TIMEZONE_DROPPED`` (``columns``), fechas con
            zona hacia columnas que no la guardan con ``timezone_policy="naive"``. No entran en :meth:`fingerprint`.
    """

    operation: PreviewOperation
    table: str
    table_columns: tuple[str, ...]
    primary_key: tuple[str, ...]
    mapping: Mapping[str, str]
    ignored_columns: tuple[str, ...]
    sent_columns: tuple[str, ...]
    issues: tuple[BulkPreviewIssue, ...]
    rows: int
    matches: int | None
    update_strategy: BulkUpdateStrategy | None = None
    unconvertible: Mapping[str, int] = field(default_factory=dict)
    warnings: tuple[BulkPreviewIssue, ...] = ()

    @property
    def ok(self) -> bool:
        """``True`` si no hay problemas que impidan la carga."""
        return not self.issues

    def fingerprint(self) -> str:
        """Huella (SHA-256 hex) de la estructura de la carga: operación, tabla, columnas, PK y mapeo (no los datos).

        Compárala con la de una vista previa nueva antes de cargar para saber que ni la tabla ni el mapeo cambiaron.
        Estable entre versiones menores (util_bbdd_web G66).
        """
        payload = json.dumps(
            [
                self.operation,
                self.table,
                list(self.table_columns),
                list(self.primary_key),
                sorted(self.mapping.items()),
            ],
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def resolve_mapping(
    frame_columns: Sequence[str],
    table_columns: Sequence[str],
    mapping: Mapping[str, str] | None,
    dialect_name: str = "",
    sendable: Collection[str] | None = None,
) -> tuple[dict[str, str], list[str], list[str]]:
    """``(resuelto, desconocidas, del mapeo que faltan en el DataFrame)``; sin mapeo, por nombre (:class:`ColumnMatcher`).

    Sin mapeo, una columna que no se sabe a cuál va es desconocida si alguna de sus candidatas está en ``sendable``
    (``None``: todas): la carga la rechaza.
    """
    matcher = ColumnMatcher(table_columns, dialect_name)
    resolved: dict[str, str] = {}
    unknown: list[str] = []
    missing_in_frame = [source for source in (mapping or {}) if source not in frame_columns]
    pairs = mapping.items() if mapping else ((column, column) for column in frame_columns)
    for source, target in pairs:
        if source not in frame_columns:
            continue
        real = matcher.match(str(target))
        if real is None:
            candidates = matcher.ambiguous(target)
            if mapping or not set(candidates).isdisjoint(table_columns if sendable is None else sendable):
                unknown.append(target)
            continue
        resolved[source] = real
    return resolved, unknown, missing_in_frame


def repeated_targets(frame_columns: Sequence[str], resolved: Mapping[str, str], sent: set[str]) -> list[str]:
    """Columnas enviadas de la tabla a las que van varias del ``DataFrame``: la carga las rechaza (``BULK_REPEATED_TARGET``)."""
    targets = Counter(resolved[column] for column in frame_columns if column in resolved)
    return [target for target, times in targets.items() if times > 1 and target in sent]


def required_columns(table: Table) -> list[str]:
    """Columnas obligatorias en un ``INSERT``: no nulas, sin valor por defecto ni autoincremento."""
    single_pk = len(table.primary_key.columns) == 1
    required: list[str] = []
    for column in table.columns:
        auto = column.autoincrement is True or (column.primary_key and column.autoincrement == "auto" and single_pk)
        if not column.nullable and column.server_default is None and column.default is None and not auto:
            required.append(column.name)
    return required


def count_matches(engine: Engine, table: Table, keys: Sequence[tuple[Any, ...]], pk: Sequence[str]) -> int:
    """Filas distintas de ``table`` cuya clave primaria está en ``keys`` (deduplicadas; por bloques).

    Firma estable: util_bbdd_web la usa directamente para contar por bloques un fichero grande. Desde 7.2.0 (U-13.1,
    util_bbdd_web G73) usa una consulta por bloque según el motor: arrays en PostgreSQL, OPENJSON en SQL Server y
    ``(a, b) IN ((…), …)`` con PK compuesta en MySQL, MariaDB y SQLite; mismo resultado que antes.

    Args:
        engine: Engine del destino (abre una conexión de lectura).
        table: Tabla reflejada.
        keys: Claves en el orden de ``pk``; las repetidas cuentan una vez y las que tienen algún ``None``, ninguna.
        pk: Columnas de la clave primaria de ``table``.

    Returns:
        Número de filas de ``table`` con alguna de esas claves.
    """
    return count_pk_matches(engine, table, keys, pk)


def _issues(
    table: Table,
    operation: PreviewOperation,
    loaded: set[str],
    sent: set[str],
    *,
    override_identity: bool,
    exclude_autoincrement_pk: bool,
) -> list[BulkPreviewIssue]:
    """Problemas de la operación con las columnas cargadas (``loaded``) y enviadas (``sent``)."""
    pk = [column.name for column in table.primary_key.columns]
    issues: list[BulkPreviewIssue] = []
    if operation == "insert":
        if absent := [column for column in required_columns(table) if column not in loaded]:
            issues.append(BulkPreviewIssue("BULK_PREVIEW_MISSING_REQUIRED", {"columns": absent}))
        if exclude_autoincrement_pk and override_identity:
            issues.append(BulkPreviewIssue("BULK_PREVIEW_IDENTITY_CONFLICT"))
        always = [
            c.name for c in table.columns if c.name in sent and getattr(getattr(c, "identity", None), "always", False)
        ]
        if always and not override_identity:
            issues.append(BulkPreviewIssue("BULK_PREVIEW_IDENTITY_ALWAYS", {"columns": always}))
        return issues
    if not pk:
        issues.append(BulkPreviewIssue("BULK_PREVIEW_NO_PRIMARY_KEY"))
    elif missing_pk := [column for column in pk if column not in loaded]:
        issues.append(BulkPreviewIssue("BULK_PREVIEW_MISSING_PRIMARY_KEY", {"columns": missing_pk}))
    if operation == "update" and not (loaded - set(pk)):
        issues.append(BulkPreviewIssue("BULK_PREVIEW_NOTHING_TO_UPDATE"))
    return issues


def build_preview(
    engine: Engine,
    table: Table,
    table_name: str,
    df: pd.DataFrame,
    operation: PreviewOperation,
    *,
    mapping: Mapping[str, str] | None,
    override_identity: bool,
    exclude_autoincrement_pk: bool,
    count: bool,
    update_strategy: BulkUpdateStrategy | None = None,
    coercer: TableCoercer | None = None,
) -> BulkPreview:
    """Implementación de ``BulkCrud.preview`` (la tabla ya reflejada)."""
    table_columns = [column.name for column in table.columns]
    pk = [column.name for column in table.primary_key.columns]
    frame_columns = [str(column) for column in df.columns]
    if frame_columns != list(df.columns):
        df = df.set_axis(frame_columns, axis=1)  # un nombre entero: la carga también lo pasa a texto
    sendable = sendable_columns(table, operation, exclude_autoincrement_pk=exclude_autoincrement_pk)
    resolved, unknown, missing_in_frame = resolve_mapping(
        frame_columns, table_columns, mapping, engine.dialect.name, sendable
    )
    issues: list[BulkPreviewIssue] = []
    if unknown:
        issues.append(BulkPreviewIssue("BULK_PREVIEW_UNKNOWN_COLUMNS", {"columns": unknown}))
    if missing_in_frame:
        issues.append(BulkPreviewIssue("BULK_PREVIEW_MAPPING_NOT_IN_FRAME", {"columns": missing_in_frame}))
    if not resolved:
        issues.append(BulkPreviewIssue("BULK_PREVIEW_NO_COLUMNS"))
    loaded = set(resolved.values())
    excluded = (
        {c.name for c in table.primary_key.columns if is_identity_pk(c)}
        if operation == "insert" and exclude_autoincrement_pk
        else set()
    )
    sent = set(pk) & loaded if operation == "delete" else loaded - excluded
    issues += _issues(
        table,
        operation,
        loaded,
        sent,
        override_identity=override_identity,
        exclude_autoincrement_pk=exclude_autoincrement_pk,
    )
    repeated = repeated_targets(frame_columns, resolved, sent & sendable)
    if repeated:
        issues.append(BulkPreviewIssue("BULK_PREVIEW_REPEATED_TARGET", {"columns": repeated}))
    coercer = coercer or TableCoercer(
        table, coerce=False, dialect_name=engine.dialect.name, driver_name=engine.dialect.driver
    )
    sent_sources = [(target, df[source]) for source, target in resolved.items() if target in sent - {*repeated}]
    unconvertible = {
        target: total for target, series in sent_sources if (total := coercer.unconvertible(target, series))
    }
    zoned = [target for target, series in sent_sources if coercer.loses_timezone(target, series)]
    matches: int | None = None
    if count and not issues and pk and set(pk) <= loaded and not set(pk) & excluded:
        by_table = {target: source for source, target in resolved.items()}
        sources = [by_table[column] for column in pk]
        keys = [
            tuple(None if value != value else value for value in row)  # NaN != NaN
            for row in coercer.keys(df[sources], sources, names=pk).itertuples(index=False)
        ]
        matches = count_matches(engine, table, keys, pk)
    return BulkPreview(
        operation=operation,
        table=table_name,
        table_columns=tuple(table_columns),
        primary_key=tuple(pk),
        mapping=dict(resolved),
        ignored_columns=tuple(column for column in frame_columns if column not in resolved),
        sent_columns=tuple(column for column in table_columns if column in sent),
        issues=tuple(issues),
        rows=len(df),
        matches=matches,
        update_strategy=update_strategy,
        unconvertible=unconvertible,
        warnings=(BulkPreviewIssue("BULK_PREVIEW_TIMEZONE_DROPPED", {"columns": zoned}),) if zoned else (),
    )


def merge_previews(parts: Iterable[BulkPreview]) -> BulkPreview | None:
    """Una sola vista previa de las de cada bloque: la estructura, del primero; los recuentos, sumados."""
    merged: BulkPreview | None = None
    for part in parts:
        if merged is None:
            merged = part
            continue
        unconvertible = dict(merged.unconvertible)
        for column, total in part.unconvertible.items():
            unconvertible[column] = unconvertible.get(column, 0) + total
        merged = replace(
            merged,
            rows=merged.rows + part.rows,
            matches=None if merged.matches is None or part.matches is None else merged.matches + part.matches,
            issues=merged.issues + tuple(issue for issue in part.issues if issue not in merged.issues),
            unconvertible=unconvertible,
            warnings=_merge_warnings(merged.warnings, part.warnings),
        )
    return merged


def preview_chunks(
    engine: Engine,
    table: Table,
    table_name: str,
    chunks: Iterable[pd.DataFrame],
    operation: PreviewOperation,
    *,
    mapping: Mapping[str, str] | None,
    override_identity: bool,
    exclude_autoincrement_pk: bool,
    count: bool,
    update_via_staging: bool,
    coercer: TableCoercer,
) -> BulkPreview:
    """Implementación de ``BulkCrud.preview_from_chunks`` (la tabla ya reflejada)."""
    update_strategy: BulkUpdateStrategy | None = None
    if operation == "update":
        with engine.connect() as conn:
            update_strategy = resolve_update_strategy(conn, enabled=update_via_staging, schema=table.schema)

    def part(df: pd.DataFrame) -> BulkPreview:
        return build_preview(
            engine,
            table,
            table_name,
            df,
            operation,
            mapping=mapping,
            override_identity=override_identity,
            exclude_autoincrement_pk=exclude_autoincrement_pk,
            count=count,
            update_strategy=update_strategy,
            coercer=coercer,
        )

    return merge_previews(map(part, chunks)) or part(pd.DataFrame())


def _merge_warnings(
    first: tuple[BulkPreviewIssue, ...], second: tuple[BulkPreviewIssue, ...]
) -> tuple[BulkPreviewIssue, ...]:
    """Un aviso por código, con las columnas de los dos bloques sin repetir."""
    columns: dict[str, list[str]] = {}
    for warning in (*first, *second):
        known = columns.setdefault(warning.code, [])
        known += [column for column in warning.params.get("columns", []) if column not in known]
    return tuple(BulkPreviewIssue(code, {"columns": names}) for code, names in columns.items())


__all__: list[str] = ["BulkPreview", "BulkPreviewIssue", "BulkUpdateStrategy", "PreviewOperation"]
