"""Comparador de esquemas de base de datos motor-agnóstico sobre SQLAlchemy Inspector."""

from __future__ import annotations

import logging
import re

from collections import Counter
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Any, ClassVar, Literal, cast

from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from util_bbdd._core.exceptions import MetadataIntrospectionError

from ..metadata.model import Kind
from ..metadata.reflection import (
    prefetch_table_metadata,
    schema_details,
    schema_routines,
    table_names,
    view_definitions,
    view_names,
)
from ..progress import CancellationToken, ProgressCallback, ProgressReporter
from ._columns import column_definition, default_text, generated_text, same_type, type_text, unqualify
from ._constraints import column_checks, compare_checks, compare_primary_key_order
from ._ddl import DdlNormalizer
from ._indexes import IndexInfo, index_info
from ._sides import DETAIL_KINDS, Side, SideReader, can_read_together
from .models import (
    ColumnDefinition,
    ColumnDiff,
    CommentDiff,
    ConstraintDiff,
    ForeignKeyDiff,
    IndexDiff,
    NotCompared,
    RoutineDiff,
    SchemaDiff,
    TableDiff,
    ViewDiff,
)

logger: logging.Logger = logging.getLogger(__name__)

#: Intercalación de un tipo: cada motor tiene sus nombres y no se compara entre motores distintos.
_COLLATE: re.Pattern[str] = re.compile(r"\s+COLLATE\s+(?:\"[^\"]*\"|\S+)", re.IGNORECASE)

type _RoutineType = Literal["PROCEDURE", "FUNCTION"]


if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

    from sqlalchemy.engine import URL, Inspector
    from sqlalchemy.engine.interfaces import (
        ReflectedColumn,
        ReflectedForeignKeyConstraint,
        ReflectedIndex,
    )

    from ..metadata.model import ColumnMeta
    from ..metadata.reflection import MetadataKind, TableMetadata


@dataclass(frozen=True)
class _TableColumns:
    """Columnas de una tabla en los dos lados, con lo que da el catálogo de cada una (por nombre en minúsculas)."""

    source: Side
    target: Side
    table: str
    source_meta: dict[str, ColumnMeta]
    target_meta: dict[str, ColumnMeta]

    @property
    def same_engine(self) -> bool:
        return self.source.engine == self.target.engine

    def types(self, s_col: ReflectedColumn, t_col: ReflectedColumn, notes: list[NotCompared]) -> tuple[str, str]:
        """Tipos de los dos lados; iguales si son equivalentes o no se han podido comparar."""
        s_meta, t_meta = self.source_meta.get(s_col["name"].lower()), self.target_meta.get(t_col["name"].lower())
        if self.same_engine:
            if s_meta is None or t_meta is None:
                s_meta = t_meta = None  # los dos con el mismo formato
            return (
                type_text(s_col, s_meta, self.source.engine, self.source.own_schema),
                type_text(t_col, t_meta, self.target.engine, self.target.own_schema),
            )
        s_type, t_type = (_COLLATE.sub("", str(col.get("type", ""))) for col in (s_col, t_col))
        same = same_type(s_col.get("type", ""), t_col.get("type", ""), self.source.engine, self.target.engine)
        if same is None and s_type != t_type:
            native = [m.data_type if m else s for m, s in ((s_meta, s_type), (t_meta, t_type))]
            notes.append(NotCompared("TYPE_NOT_COMPARABLE", f"{self.table}.{s_col['name']}", " / ".join(native)))
        return (s_type, s_type) if same is None or same else (s_type, t_type)

    def expressions_differ(self, source: str, target: str) -> bool:
        """Expresiones distintas; entre motores distintos, solo si una de las dos no existe."""
        if not self.same_engine:
            return bool(source) != bool(target)
        left, right = (DdlNormalizer.normalize_for_comparison(text, same_engine=True) for text in (source, target))
        return left != right


class SchemaComparator:
    """Compara dos esquemas de base de datos usando ``sqlalchemy.engine.Inspector``.

    Soporta tablas, columnas, índices, foreign keys, vistas, comentarios y,
    opcionalmente, routines (procedures/functions) cuando el Inspector o el
    engine del caller lo permitan.
    """

    # ------------------------------------------------------------------
    # Registros de extensión (OCP)
    # ------------------------------------------------------------------

    #: Mapeo dialect → función fetcher de routines.
    #: **Las claves son nombres de dialect SQLAlchemy**, no nombres de motor internos.
    #: Consultar ``_DB_TYPE_TO_DIALECT`` para la correspondencia motor → dialect.
    #: Ejemplo: SQL Server usa clave ``"mssql"``, no ``"sqlserver"``::
    #:
    #:     SchemaComparator._ROUTINE_FETCHERS["mssql"] = my_mssql_fetcher
    _ROUTINE_FETCHERS: ClassVar[dict[str, Callable[[Inspector, str | None], list[dict[str, str]]]]] = {}

    #: Mapa canónico de nombre de motor interno → nombre de dialect SQLAlchemy.
    #: Necesario porque ``Inspector.dialect.name`` reporta el nombre de dialect de SA,
    #: que puede diferir del nombre interno de la librería (p.ej. ``sqlserver`` → ``mssql``).
    #: Las claves de ``_ROUTINE_FETCHERS`` deben usar los valores de este mapa.
    _DB_TYPE_TO_DIALECT: ClassVar[dict[str, str]] = {
        "mariadb": "mariadb",
        "mysql": "mysql",
        "oracle": "oracle",
        "postgresql": "postgresql",
        "sqlserver": "mssql",  # SQL Server reporta dialect "mssql" en SQLAlchemy
        "sqlite": "sqlite",
        "hsqldb": "hsqldb",
    }

    # ------------------------------------------------------------------
    # Inicialización
    # ------------------------------------------------------------------

    def __init__(self) -> None:
        """Inicializa SchemaComparator con logger."""
        self.logger: logging.Logger = logging.getLogger(__name__)

    # ------------------------------------------------------------------
    # API pública
    # ------------------------------------------------------------------

    def compare(
        self,
        source: Inspector,
        target: Inspector,
        *,
        source_schema: str | None = None,
        target_schema: str | None = None,
        include_tables: bool = True,
        include_views: bool = True,
        include_indices: bool = True,
        include_foreign_keys: bool = True,
        include_comments: bool = True,
        include_routines: bool = False,
        source_label: str | None = None,
        target_label: str | None = None,
        on_progress: ProgressCallback | None = None,
        cancel_token: CancellationToken | None = None,
    ) -> SchemaDiff:
        """Compara dos esquemas y devuelve las diferencias encontradas.

        Args:
            source: Inspector del esquema origen.
            target: Inspector del esquema destino.
            source_schema: Nombre del schema origen (``None`` usa el default del engine).
            target_schema: Nombre del schema destino.
            include_tables: Comparar tablas, columnas (también las calculadas), orden de la clave primaria y ``CHECK``.
            include_views: Comparar vistas.
            include_indices: Comparar índices (solo si ``include_tables`` también está activo).
            include_foreign_keys: Comparar foreign keys (solo si ``include_tables``).
            include_comments: Comparar comentarios de tablas/columnas.
                **Nota**: Solo efectivo cuando ``include_tables=True``.
            include_routines: Comparar procedures/functions vía catálogo del motor.
                **Nota**: No todos los motores soportan introspección de routines.
                - MariaDB, MySQL, Oracle, SQL Server, PostgreSQL: ✓ Soportado
                - HSQLDB: ✗ No soportado (DDL no portable); ``include_routines=True`` será ignorado con warning.
                - SQLite: N/A (sin routines)
            source_label: Etiqueta del origen en el ``SchemaDiff``, el log, los informes y el nombre de sus ficheros.
                ``None`` usa ``motor [schema]`` (p. ej. ``oracle [ESQ_ORIGEN]``), sin host, puerto, usuario ni ruta.
            target_label: Etiqueta del destino; mismas reglas que ``source_label``.
            on_progress: Recibe los ``ProgressEvent`` de la operación ``"compare"``: fase ``"metadata"`` (lectura por
                lotes de las tablas comunes: 0, 1 y 2 de 2 lados), ``"tables"`` (``0`` de N al empezar y uno por tabla
                común, con su nombre), ``"views"`` y ``"routines"`` (``0`` y ``1`` de 1). Solo las fases incluidas.
            cancel_token: Parada cooperativa: se comprueba al empezar cada fase, entre los dos lados de la lectura y
                entre tablas. Lanza ``OperationCancelledError`` (no hay ``SchemaDiff`` parcial).

        Returns:
            ``SchemaDiff`` con las diferencias encontradas y, en ``not_compared``, lo que no se ha podido comparar.

        Raises:
            OperationCancelledError: ``cancel_token`` cancelado.

        Entre motores distintos (9.8.0):
            Los tipos se comparan por familia, longitud y precisión. De los ``CHECK``, las columnas calculadas y las
            expresiones y predicados de índice solo se mira si existen, porque cada motor reescribe la expresión.

        Rendimiento:
            Origen y destino se leen a la vez, con un hilo y una conexión por lado (9.8.0); en serie si comparten
            conexión, si se pasa una ``Connection`` en lugar de un ``Engine`` y en SQLite.

            Los metadatos de las tablas comunes (columnas, PK, índices, FKs y comentarios) se leen con
            ``Inspector.get_multi_*``: una consulta por schema y tipo en PostgreSQL y Oracle; en SQL Server PK, índices,
            FKs, comentarios y columnas con consultas por schema (``metadata.reflection``); en MariaDB/MySQL, cinco
            consultas por schema en lugar de un ``SHOW CREATE TABLE`` por tabla (H-29); en SQLite, ``PRAGMA`` tabla a
            tabla (en proceso, sin red).

            Vistas y routines: definiciones con una consulta por lado y tipo de objeto desde el catálogo de
            ``metadata/`` (ADR-003, C4); antes una consulta por vista y lado, y un ``SHOW CREATE`` por routine en
            MariaDB/MySQL. ``include_*=False`` evita las consultas de lo que no se compara.
        """
        source_short_label: str = source_label or self._build_short_label(source, source_schema)
        target_short_label: str = target_label or self._build_short_label(target, target_schema)
        source_label = source_label or self._build_label(source, source_schema)
        target_label = target_label or self._build_label(target, target_schema)
        self.logger.info("Iniciando comparación: %s ↔ %s", source_label, target_label)
        progress = ProgressReporter("compare", on_progress, cancel_token, self.logger)

        table_diffs: tuple[TableDiff, ...] = ()
        view_diffs: tuple[ViewDiff, ...] = ()
        routine_diffs: tuple[RoutineDiff, ...] = ()
        notes: list[NotCompared] = []
        src, tgt = Side(source, source_schema), Side(target, target_schema)

        with SideReader(together=can_read_together(source, target)) as reader:
            if include_tables:
                table_diffs = self._compare_tables(
                    src,
                    tgt,
                    include_indices=include_indices,
                    include_foreign_keys=include_foreign_keys,
                    include_comments=include_comments,
                    progress=progress,
                    reader=reader,
                    notes=notes,
                )

            if include_views:
                progress.check("views")
                progress.emit("views", 0, 1)
                view_diffs = self._compare_views(src, tgt, reader, notes)
                progress.emit("views", 1, 1)

            if include_routines:
                progress.check("routines")
                progress.emit("routines", 0, 1)
                routine_diffs = self._compare_routines(src, tgt, reader, notes)
                progress.emit("routines", 1, 1)

        summary = self._build_summary(table_diffs, view_diffs, routine_diffs)
        self.logger.info("Comparación finalizada: %s", summary)

        return SchemaDiff(
            source_label=source_label,
            target_label=target_label,
            table_diffs=table_diffs,
            view_diffs=view_diffs,
            routine_diffs=routine_diffs,
            summary=summary,
            source_short_label=source_short_label,
            target_short_label=target_short_label,
            source_engine=src.engine,
            target_engine=tgt.engine,
            not_compared=tuple(notes),
        )

    # ------------------------------------------------------------------
    # Tablas
    # ------------------------------------------------------------------

    @staticmethod
    def _pair_tables(
        source_names: Iterable[str], target_names: Iterable[str], notes: list[NotCompared]
    ) -> tuple[list[str], list[str], list[tuple[str, str]]]:
        """Empareja las tablas por su nombre exacto y, las que quedan, sin distinguir mayúsculas.

        Si varias tablas del mismo lado solo difieren en mayúsculas y no se sabe cuál corresponde a cuál, no se comparan
        y queda anotado (C-9): antes una pisaba a la otra en silencio.

        Returns:
            (solo en origen, solo en destino, pares), ordenados por nombre en minúsculas.
        """
        source_names, target_names = list(source_names), list(target_names)
        exact = set(source_names) & set(target_names)
        pairs: list[tuple[str, str]] = [(name, name) for name in exact]
        left: dict[str, list[str]] = {}
        right: dict[str, list[str]] = {}
        for names, groups in ((source_names, left), (target_names, right)):
            for name in names:
                if name not in exact:
                    groups.setdefault(name.lower(), []).append(name)
        for key in left.keys() & right.keys():
            if len(left[key]) == len(right[key]) == 1:
                pairs.append((left[key][0], right[key][0]))
            else:
                clash = ", ".join(sorted({*left[key], *right[key]}))
                logger.warning("Tablas que solo difieren en mayúsculas, sin comparar: %s", clash)
                notes.append(NotCompared("NAME_CASE_COLLISION", clash))
        only_source = [n for key in left.keys() - right.keys() for n in left[key]]
        only_target = [n for key in right.keys() - left.keys() for n in right[key]]
        return (
            sorted(only_source, key=lambda n: (n.lower(), n)),
            sorted(only_target, key=lambda n: (n.lower(), n)),
            sorted(pairs, key=lambda p: (p[0].lower(), p[0])),
        )

    @staticmethod
    def _read_tables(side: Side, names: list[str], kinds: list[MetadataKind], details: list[Kind]) -> None:
        """Metadatos de las tablas ``names`` de un lado: los del ``Inspector`` y los del catálogo."""
        side.tables = prefetch_table_metadata(side.inspector, side.schema, names, kinds=kinds)
        if names:
            side.details = schema_details(side.inspector, side.schema, names, kinds=details)

    def _compare_tables(
        self,
        source: Side,
        target: Side,
        *,
        include_indices: bool,
        include_foreign_keys: bool,
        include_comments: bool,
        progress: ProgressReporter,
        reader: SideReader,
        notes: list[NotCompared],
    ) -> tuple[TableDiff, ...]:
        progress.check("metadata")
        source_names, target_names = reader.both(
            partial(table_names, source.inspector, source.schema), partial(table_names, target.inspector, target.schema)
        )
        only_source, only_target, pairs = self._pair_tables(source_names, target_names, notes)

        kinds: list[MetadataKind] = ["columns", "pk"]
        details = [Kind.COLUMNS, Kind.CHECKS]
        if include_indices:
            kinds.append("indexes")
            details.append(Kind.INDEXES)
        if include_foreign_keys:
            kinds.append("fks")
        if include_comments:
            kinds.append("comments")

        def first_side_read() -> None:
            progress.check("metadata")
            progress.emit("metadata", 1, 2, "" if reader.together else "destino")

        progress.emit("metadata", 0, 2, "" if reader.together else "origen")
        # Del destino, también las tablas que sobran: el script tiene que quitar sus FKs antes que ellas (C-6)
        dropped = only_target if include_foreign_keys else []
        reader.both(
            partial(self._read_tables, source, [s for s, _ in pairs], kinds, details),
            partial(self._read_tables, target, [*(t for _, t in pairs), *dropped], kinds, details),
            between=first_side_read,
        )
        progress.emit("metadata", 2, 2)
        if pairs:
            self._note_unread_details(source, target, details, notes)

        diffs: list[TableDiff] = [TableDiff(table_name=name, status="added") for name in only_source]
        diffs.extend(self._removed_table(target, name, with_fks=include_foreign_keys) for name in only_target)
        progress.emit("tables", 0, len(pairs))
        for done, (src_table, tgt_table) in enumerate(pairs, start=1):
            progress.check("tables")
            diff = self._compare_table(
                source,
                target,
                src_table,
                tgt_table,
                include_indices=include_indices,
                include_foreign_keys=include_foreign_keys,
                include_comments=include_comments,
                notes=notes,
            )
            if diff is not None:
                diffs.append(diff)
            progress.emit("tables", done, len(pairs), src_table)
        return tuple(diffs)

    @staticmethod
    def _note_unread_details(source: Side, target: Side, details: list[Kind], notes: list[NotCompared]) -> None:
        """Anota los tipos de objeto del catálogo que no se han podido leer en alguno de los lados."""
        missing = [DETAIL_KINDS[k] for k in details if not (source.has(k) and target.has(k))]
        if missing and source.engine and target.engine:
            notes.append(NotCompared("DETAILS_UNAVAILABLE", detail=", ".join(missing)))

    def _removed_table(self, target: Side, name: str, *, with_fks: bool) -> TableDiff:
        """Tabla que solo está en el destino, con las FKs que hay que quitar antes de eliminarla."""
        fks: Iterable[ReflectedForeignKeyConstraint] = ()
        if with_fks and target.tables is not None:
            fks = target.tables.get("fks", name)
        return TableDiff(table_name=name, status="removed", fk_diffs=tuple(self._removed_fk(fk, name) for fk in fks))

    def _compare_table(
        self,
        source: Side,
        target: Side,
        src_table: str,
        tgt_table: str,
        *,
        include_indices: bool,
        include_foreign_keys: bool,
        include_comments: bool,
        notes: list[NotCompared],
    ) -> TableDiff | None:
        """Diferencias de una tabla que está en los dos lados; ``None`` si no hay."""
        src_meta = cast("TableMetadata", source.tables)
        tgt_meta = cast("TableMetadata", target.tables)
        source_cols: list[ReflectedColumn] = src_meta.get("columns", src_table)
        target_cols: list[ReflectedColumn] = tgt_meta.get("columns", tgt_table)
        names = ([c["name"] for c in source_cols], [c["name"] for c in target_cols])
        source_pk = self._pk_columns(src_meta.get("pk", src_table))
        target_pk = self._pk_columns(tgt_meta.get("pk", tgt_table))
        columns = _TableColumns(source, target, src_table, source.columns(src_table), target.columns(tgt_table))

        col_diffs = self._compare_columns(columns, source_cols, target_cols, source_pk, target_pk, notes)
        constraint_diffs = compare_primary_key_order(src_table, source_pk, target_pk)
        if source.has(Kind.CHECKS) and target.has(Kind.CHECKS):
            check_diffs, unread = compare_checks(source, target, src_table, tgt_table, names)
            constraint_diffs += check_diffs
            if unread:
                self._note_expressions(source, target, src_table, notes)
        idx_diffs: tuple[IndexDiff, ...] = ()
        fk_diffs: tuple[ForeignKeyDiff, ...] = ()
        comment_diffs: tuple[CommentDiff, ...] = ()
        if include_indices:
            idx_diffs = self._compare_indices(
                self._index_infos(source, src_table, src_meta.get("indexes", src_table), names[0]),
                self._index_infos(target, tgt_table, tgt_meta.get("indexes", tgt_table), names[1]),
                src_table,
                tgt_table,
                same_engine=columns.same_engine,
            )
        if include_foreign_keys:
            fk_diffs = self._compare_foreign_keys(
                src_meta.get("fks", src_table),
                tgt_meta.get("fks", tgt_table),
                src_table,
                tgt_table,
                engines=(source.engine, target.engine),
            )
        if include_comments:
            comment_diffs = self._compare_comments_from_raw(
                source_cols,
                target_cols,
                src_table,
                src_meta.get("comments", src_table),
                tgt_meta.get("comments", tgt_table),
            )
        if not (col_diffs or idx_diffs or fk_diffs or comment_diffs or constraint_diffs):
            return None
        if self._has_expression_changes(col_diffs, constraint_diffs, idx_diffs):
            self._note_versions(source, target, src_table, notes)
        return TableDiff(
            table_name=src_table,
            status="modified",
            column_diffs=col_diffs,
            index_diffs=idx_diffs,
            fk_diffs=fk_diffs,
            comment_diffs=comment_diffs,
            constraint_diffs=tuple(constraint_diffs),
            target_columns=self._target_definitions(
                columns, target_cols, tgt_table, col_diffs, comment_diffs, constraint_diffs
            ),
        )

    @staticmethod
    def _pk_columns(pk: Mapping[str, Any] | None) -> list[str]:
        return list((pk.get("constrained_columns") if pk else None) or [])

    @staticmethod
    def _has_expression_changes(
        columns: tuple[ColumnDiff, ...], constraints: list[ConstraintDiff], indexes: tuple[IndexDiff, ...]
    ) -> bool:
        return (
            any(c.attribute == "generated" for c in columns)
            or any(c.constraint_type == "CHECK" and c.status == "modified" for c in constraints)
            or any(i.status == "modified" and i.source_engine_specific and i.target_engine_specific for i in indexes)
        )

    @staticmethod
    def _note_expressions(source: Side, target: Side, table: str, notes: list[NotCompared]) -> None:
        """Anota (una vez por tabla) que hay expresiones en los dos lados que no se comparan entre motores distintos."""
        note = NotCompared("EXPRESSIONS_OTHER_ENGINE", table, f"{source.engine} / {target.engine}")
        if note not in notes:
            notes.append(note)

    @staticmethod
    def _note_versions(source: Side, target: Side, table: str, notes: list[NotCompared]) -> None:
        """Anota que una expresión distinta puede ser la misma escrita por otra versión del motor."""
        if source.engine != target.engine or not source.version or source.version == target.version:
            return
        versions = " / ".join(".".join(map(str, side.version)) for side in (source, target))
        notes.append(NotCompared("EXPRESSIONS_OTHER_VERSION", table, versions))

    @staticmethod
    def _target_definitions(
        columns: _TableColumns,
        target_cols: list[ReflectedColumn],
        tgt_table: str,
        col_diffs: tuple[ColumnDiff, ...],
        comment_diffs: tuple[CommentDiff, ...],
        constraint_diffs: list[ConstraintDiff],
    ) -> tuple[ColumnDefinition, ...]:
        """Definición completa en el destino de las columnas con diferencias (C-1, decisión C-D2)."""
        changed = {d.column_name.lower() for d in col_diffs}
        changed |= {d.column_name.lower() for d in comment_diffs if d.column_name}
        changed |= {d.column_name.lower() for d in constraint_diffs if d.column_name}
        checks = column_checks(columns.target, tgt_table, [c["name"] for c in target_cols])
        return tuple(
            column_definition(
                col,
                meta,
                columns.target.engine,
                schema=columns.target.own_schema,
                check=checks.get(col["name"].lower()),
            )
            for col in target_cols
            if col["name"].lower() in changed and (meta := columns.target_meta.get(col["name"].lower())) is not None
        )

    # ------------------------------------------------------------------
    # Columnas
    # ------------------------------------------------------------------

    def _compare_columns(
        self,
        columns: _TableColumns,
        source_cols_raw: list[ReflectedColumn],
        target_cols_raw: list[ReflectedColumn],
        source_pks: list[str],
        target_pks: list[str],
        notes: list[NotCompared],
    ) -> tuple[ColumnDiff, ...]:
        """Compara columnas a partir de listas ya cargadas (evita doble consulta).

        La comparación de existencia es case-insensitive para soportar motores con
        convenciones de case distintas (p.ej. Oracle UPPERCASE vs MariaDB lowercase).
        Los nombres canónicos de cada motor se preservan en los ColumnDiff.
        """
        # Mapas lower→col para comparación case-insensitive entre motores distintos
        source_by_lower: dict[str, ReflectedColumn] = {}
        for col in source_cols_raw:
            key = col["name"].lower()
            if key in source_by_lower:
                logger.warning(
                    "Colisión de case en columnas origen: '%s' y '%s' colisionan al normalizar; se usará '%s'.",
                    source_by_lower[key]["name"],
                    col["name"],
                    source_by_lower[key]["name"],
                )
            else:
                source_by_lower[key] = col

        target_by_lower: dict[str, ReflectedColumn] = {}
        for col in target_cols_raw:
            key = col["name"].lower()
            if key in target_by_lower:
                logger.warning(
                    "Colisión de case en columnas destino: '%s' y '%s' colisionan al normalizar; se usará '%s'.",
                    target_by_lower[key]["name"],
                    col["name"],
                    target_by_lower[key]["name"],
                )
            else:
                target_by_lower[key] = col

        diffs: list[ColumnDiff] = []

        # Columnas solo en source — nombre canónico del motor origen
        diffs.extend(
            ColumnDiff(
                column_name=source_by_lower[k]["name"],
                attribute="existence",
                source_value="exists",
                target_value="missing",
            )
            for k in sorted(source_by_lower.keys() - target_by_lower.keys())
        )

        # Columnas solo en target — nombre canónico del motor destino
        diffs.extend(
            ColumnDiff(
                column_name=target_by_lower[k]["name"],
                attribute="existence",
                source_value="missing",
                target_value="exists",
            )
            for k in sorted(target_by_lower.keys() - source_by_lower.keys())
        )

        # Columnas comunes — comparar atributos usando nombres canónicos de cada motor
        for lower_key in sorted(source_by_lower.keys() & target_by_lower.keys()):
            s_col = source_by_lower[lower_key]
            t_col = target_by_lower[lower_key]
            diffs.extend(self._diff_common_column(columns, s_col, t_col, notes))
            s_pk = str(s_col["name"].lower() in {pk.lower() for pk in source_pks})
            t_pk = str(t_col["name"].lower() in {pk.lower() for pk in target_pks})
            if s_pk != t_pk:
                diffs.append(ColumnDiff(s_col["name"], "primary_key", source_value=s_pk, target_value=t_pk))

        return tuple(diffs)

    def _diff_common_column(
        self, columns: _TableColumns, s_col: ReflectedColumn, t_col: ReflectedColumn, notes: list[NotCompared]
    ) -> list[ColumnDiff]:
        """Diferencias de los atributos de una columna que está en los dos lados, con el nombre del origen."""
        name = s_col["name"]
        s_meta = columns.source_meta.get(name.lower())
        t_meta = columns.target_meta.get(t_col["name"].lower())
        both = s_meta is not None and t_meta is not None
        s_schema, t_schema = columns.source.own_schema, columns.target.own_schema

        s_type, t_type = columns.types(s_col, t_col, notes)
        s_generated, t_generated = generated_text(s_col, s_schema) or "", generated_text(t_col, t_schema) or ""
        # El DEFAULT con el que PostgreSQL guarda una secuencia lleva el schema si no está en el search_path
        s_default = unqualify(default_text(s_col, split_on_update=both), s_schema if both else None)
        t_default = unqualify(default_text(t_col, split_on_update=both), t_schema if both else None)
        values: list[tuple[str, str, str, bool]] = [
            ("type", s_type, t_type, s_type != t_type),
            ("nullable", str(s_col.get("nullable", True)), str(t_col.get("nullable", True)), False),
            ("default", s_default, t_default, s_default != t_default),
            ("generated", s_generated, t_generated, columns.expressions_differ(s_generated, t_generated)),
        ]
        values[1] = (*values[1][:3], values[1][1] != values[1][2])
        if both and columns.same_engine:
            s_update, t_update = cast("ColumnMeta", s_meta).on_update or "", cast("ColumnMeta", t_meta).on_update or ""
            values.append(("on_update", s_update, t_update, s_update.lower() != t_update.lower()))
        if any(text.startswith("()") for text in (s_generated, t_generated)):
            # SQLite: SQLAlchemy no da la expresión de una columna calculada escrita sin GENERATED ALWAYS
            notes.append(NotCompared("DEFINITION_UNAVAILABLE", f"{columns.table}.{name}"))
        elif s_generated and t_generated and not columns.same_engine:
            self._note_expressions(columns.source, columns.target, columns.table, notes)
        return [
            ColumnDiff(name, cast("Any", attribute), source_value=s, target_value=t)
            for attribute, s, t, differs in values
            if differs
        ]

    # ------------------------------------------------------------------
    # Índices
    # ------------------------------------------------------------------

    @staticmethod
    def _index_infos(side: Side, table: str, indexes: Iterable[ReflectedIndex], columns: list[str]) -> list[IndexInfo]:
        """Índices con nombre de una tabla, completados con el catálogo."""
        metas = side.indexes(table)
        return [
            index_info(
                idx,
                metas.get(str(idx["name"]).lower()),
                table=table,
                columns=columns,
                engine=side.engine,
                schema=side.own_schema,
                quote=side.quote,
            )
            for idx in side.all_indexes(table, indexes)
            if idx.get("name")
        ]

    def _compare_indices(
        self,
        source_idx: Iterable[IndexInfo],
        target_idx: Iterable[IndexInfo],
        src_table: str,
        tgt_table: str,
        *,
        same_engine: bool,
    ) -> tuple[IndexDiff, ...]:
        # Comparación case-insensitive del nombre del índice (igual que tablas/columnas)
        # para soportar motores con convenciones de case distintas.
        def name(index: IndexInfo) -> str:
            return index.name

        def key_of(index: IndexInfo) -> tuple[Any, ...]:
            return index.same_engine_key() if same_engine else index.other_engine_key()

        source_map: dict[str, IndexInfo] = self._case_insensitive_key_map(source_idx, name, kind="índices origen")
        target_map: dict[str, IndexInfo] = self._case_insensitive_key_map(target_idx, name, kind="índices destino")

        # Índices con nombre generado (UQ__…, SYS_C… de un UNIQUE sin nombre): emparejados por estructura.
        only_source: list[str] = sorted(source_map.keys() - target_map.keys())
        only_target: list[str] = sorted(target_map.keys() - source_map.keys())
        by_structure: dict[str, str] = self._match_by_structure(
            source_map,
            target_map,
            only_source,
            only_target,
            generated=(
                lambda i: self._is_generated_index_name(i, src_table),
                lambda i: self._is_generated_index_name(i, tgt_table),
            ),
            structure=key_of,
        )
        matched_target: set[str] = set(by_structure.values())

        diffs: list[IndexDiff] = [
            self._index_diff(source_map[key], None, src_table) for key in only_source if key not in by_structure
        ]
        diffs.extend(
            self._index_diff(None, target_map[key], src_table) for key in only_target if key not in matched_target
        )
        diffs.extend(
            self._index_diff(source_map[key], target_map[key], src_table)
            for key in sorted(source_map.keys() & target_map.keys())
            # Columnas case-insensitive (Oracle "ID" frente a PostgreSQL "id"); el diff conserva los nombres reales.
            if key_of(source_map[key]) != key_of(target_map[key])
        )
        return tuple(diffs)

    @staticmethod
    def _index_diff(source: IndexInfo | None, target: IndexInfo | None, table: str) -> IndexDiff:
        """``IndexDiff`` de un índice que falta en un lado o que cambia."""
        s, t = source or IndexInfo("", unique=False), target or IndexInfo("", unique=False)
        status: Literal["added", "removed", "modified"] = (
            "removed" if source is None else "added" if target is None else "modified"
        )
        return IndexDiff(
            index_name=s.name or t.name,
            table_name=table,
            status=status,
            source_columns=s.columns,
            target_columns=t.columns,
            source_unique=s.unique,
            target_unique=t.unique,
            source_descending=s.descending,
            target_descending=t.descending,
            source_definition=s.definition,
            target_definition=t.definition,
            source_engine_specific=s.engine_specific,
            target_engine_specific=t.engine_specific,
            target_constraint=t.constraint,
        )

    # ------------------------------------------------------------------
    # Foreign Keys
    # ------------------------------------------------------------------

    @staticmethod
    def _fk_action(fk: ReflectedForeignKeyConstraint, event: str) -> str:
        """Acción ``ondelete``/``onupdate`` de la FK; vacío si es la de por defecto (``NO ACTION``)."""
        options: Any = fk.get("options")
        action = str(options.get(event) or "").upper() if isinstance(options, dict) else ""
        return "" if action == "NO ACTION" else action

    def _removed_fk(self, fk: ReflectedForeignKeyConstraint, table: str) -> ForeignKeyDiff:
        return ForeignKeyDiff(
            fk_name=self._fk_key(fk),
            table_name=table,
            status="removed",
            target_columns=self._join_columns(fk.get("constrained_columns")),
            target_referred_table=fk.get("referred_table") or "",
            target_referred_columns=self._join_columns(fk.get("referred_columns")),
            target_on_delete=self._fk_action(fk, "ondelete"),
            target_on_update=self._fk_action(fk, "onupdate"),
        )

    def _compare_foreign_keys(
        self,
        source_fks: Iterable[ReflectedForeignKeyConstraint],
        target_fks: Iterable[ReflectedForeignKeyConstraint],
        src_table: str,
        tgt_table: str,
        *,
        engines: tuple[str, str],
    ) -> tuple[ForeignKeyDiff, ...]:
        # Comparación case-insensitive del nombre/clave de la FK (igual que tablas/columnas)
        # para soportar motores con convenciones de case distintas.
        source_map: dict[str, ReflectedForeignKeyConstraint] = self._case_insensitive_key_map(
            source_fks, SchemaComparator._fk_key, kind="foreign keys origen"
        )
        target_map: dict[str, ReflectedForeignKeyConstraint] = self._case_insensitive_key_map(
            target_fks, SchemaComparator._fk_key, kind="foreign keys destino"
        )
        structure = partial(self._fk_structure, engines=engines)

        # FKs con nombre generado por el motor (SYS_C…, FK__…__XXXXXXXX) cambian de nombre entre schemas: las que
        # no casan por nombre se emparejan por estructura (y, al ser igual, no hay diferencia).
        only_source: list[str] = sorted(source_map.keys() - target_map.keys())
        only_target: list[str] = sorted(target_map.keys() - source_map.keys())
        by_structure: dict[str, str] = self._match_by_structure(
            source_map,
            target_map,
            only_source,
            only_target,
            generated=(
                lambda fk: self._is_generated_fk_name(fk, src_table),
                lambda fk: self._is_generated_fk_name(fk, tgt_table),
            ),
            structure=structure,
        )
        matched_target: set[str] = set(by_structure.values())

        diffs: list[ForeignKeyDiff] = []

        for key in only_source:
            if key in by_structure:
                continue
            fk = source_map[key]
            diffs.append(
                ForeignKeyDiff(
                    fk_name=SchemaComparator._fk_key(fk),
                    table_name=src_table,
                    status="added",
                    source_columns=self._join_columns(fk.get("constrained_columns")),
                    source_referred_table=fk.get("referred_table") or "",
                    source_referred_columns=self._join_columns(fk.get("referred_columns")),
                    source_on_delete=self._fk_action(fk, "ondelete"),
                    source_on_update=self._fk_action(fk, "onupdate"),
                ),
            )

        diffs.extend(self._removed_fk(target_map[key], src_table) for key in only_target if key not in matched_target)

        for key in sorted(source_map.keys() & target_map.keys()):
            s_fk = source_map[key]
            t_fk = target_map[key]
            # Case-insensitive como el resto de nombres; el diff conserva los nombres reales de cada motor.
            if structure(s_fk) != structure(t_fk):
                diffs.append(
                    ForeignKeyDiff(
                        fk_name=SchemaComparator._fk_key(s_fk),
                        table_name=src_table,
                        status="modified",
                        source_columns=self._join_columns(s_fk.get("constrained_columns")),
                        target_columns=self._join_columns(t_fk.get("constrained_columns")),
                        source_referred_table=s_fk.get("referred_table") or "",
                        target_referred_table=t_fk.get("referred_table") or "",
                        source_referred_columns=self._join_columns(s_fk.get("referred_columns")),
                        target_referred_columns=self._join_columns(t_fk.get("referred_columns")),
                        source_on_delete=self._fk_action(s_fk, "ondelete"),
                        target_on_delete=self._fk_action(t_fk, "ondelete"),
                        source_on_update=self._fk_action(s_fk, "onupdate"),
                        target_on_update=self._fk_action(t_fk, "onupdate"),
                    ),
                )

        return tuple(diffs)

    # ------------------------------------------------------------------
    # Comentarios
    # ------------------------------------------------------------------

    @staticmethod
    def _compare_comments_from_raw(
        source_cols_raw: list[ReflectedColumn],
        target_cols_raw: list[ReflectedColumn],
        table: str,
        s_table_comment: str,
        t_table_comment: str,
    ) -> tuple[CommentDiff, ...]:
        """Compara comentarios de tabla y columnas a partir de datos ya cargados."""
        diffs: list[CommentDiff] = []

        if s_table_comment != t_table_comment:
            diffs.append(
                CommentDiff(
                    object_name=table,
                    column_name=None,
                    source_comment=s_table_comment,
                    target_comment=t_table_comment,
                ),
            )

        # Mapas lower→col para comparación case-insensitive entre motores distintos.
        # El nombre canónico en ColumnDiff usa source si existe, target en caso contrario.
        source_cols_lower: dict[str, ReflectedColumn] = {col["name"].lower(): col for col in source_cols_raw}
        target_cols_lower: dict[str, ReflectedColumn] = {col["name"].lower(): col for col in target_cols_raw}
        for lower_key in sorted(source_cols_lower.keys() | target_cols_lower.keys()):
            s_col: ReflectedColumn | None = source_cols_lower.get(lower_key)
            t_col: ReflectedColumn | None = target_cols_lower.get(lower_key)
            s_col_comment = str((s_col.get("comment") if s_col else None) or "")
            t_col_comment = str((t_col.get("comment") if t_col else None) or "")
            if s_col_comment != t_col_comment:
                canonical = (s_col or target_cols_lower[lower_key])["name"]
                diffs.append(
                    CommentDiff(
                        object_name=table,
                        column_name=canonical,
                        source_comment=s_col_comment,
                        target_comment=t_col_comment,
                    ),
                )

        return tuple(diffs)

    # ------------------------------------------------------------------
    # Vistas
    # ------------------------------------------------------------------

    def _read_views(self, side: Side, kind: str, *, with_columns: bool) -> tuple[dict[str, str], dict[str, str]]:
        """``({clave: nombre real}, {nombre real: definición})`` de las vistas de un lado, con una consulta (C4).

        ``with_columns``: antepone la cabecera con los nombres de columna. Oracle y MySQL guardan solo la consulta: sin ellos, dos
        vistas con otros nombres de columna salían iguales y ``CREATE VIEW v (a, b)`` no se podía volver a crear.
        """
        # Case-insensitive como las tablas (Oracle "V_EMP" frente a PostgreSQL "v_emp"); cada lado consulta su
        # definición con su nombre real.
        names = self._case_insensitive_key_map(view_names(side.inspector, side.schema), str, kind=kind)
        definitions = view_definitions(side.inspector, side.schema, list(names.values()))
        if with_columns and names:
            details = schema_details(side.inspector, side.schema, list(names.values()), kinds=(Kind.COLUMNS,))
            for name, definition in definitions.items():
                columns = details.columns(name) if details is not None and Kind.COLUMNS in details.loaded else ()
                if columns and definition:
                    header = ", ".join(side.quote(c.name) for c in columns)
                    definitions[name] = f"CREATE VIEW {side.quote(name)} ({header}) AS\n{definition}"
        return names, definitions

    def _compare_views(
        self, source: Side, target: Side, reader: SideReader, notes: list[NotCompared]
    ) -> tuple[ViewDiff, ...]:
        with_columns = source.engine == target.engine and source.engine in ("mysql", "oracle")
        (source_views, source_defs), (target_views, target_defs) = reader.both(
            partial(self._read_views, source, "vistas origen", with_columns=with_columns),
            partial(self._read_views, target, "vistas destino", with_columns=with_columns),
        )
        diffs: list[ViewDiff] = []

        for key in sorted(source_views.keys() - target_views.keys()):
            view_name = source_views[key]
            diffs.append(ViewDiff(view_name=view_name, status="added", source_definition=source_defs[view_name]))

        for key in sorted(target_views.keys() - source_views.keys()):
            view_name = target_views[key]
            diffs.append(ViewDiff(view_name=view_name, status="removed", target_definition=target_defs[view_name]))

        for key in sorted(source_views.keys() & target_views.keys()):
            view_name = source_views[key]
            source_def_cmp: str = source_defs[view_name]
            target_def_cmp: str = target_defs[target_views[key]]
            if not source_def_cmp and not target_def_cmp:
                notes.append(NotCompared("DEFINITION_UNAVAILABLE", view_name))
            elif self._definitions_differ(source, target, source_def_cmp, target_def_cmp):
                diffs.append(
                    ViewDiff(
                        view_name=view_name,
                        status="modified",
                        source_definition=source_def_cmp,
                        target_definition=target_def_cmp,
                    ),
                )

        return tuple(diffs)

    # ------------------------------------------------------------------
    # Routines
    # ------------------------------------------------------------------

    def _definitions_differ(self, source: Side, target: Side, source_ddl: str, target_ddl: str) -> bool:
        """Si dos definiciones difieren en algo más que el formato y el nombre del propio schema."""
        same_engine = source.engine == target.engine
        s_norm, t_norm = (
            self._normalize_ddl(DdlNormalizer.map_code(ddl, partial(unqualify, schema=schema)), same_engine=same_engine)
            for ddl, schema in ((source_ddl, source.own_schema), (target_ddl, target.own_schema))
        )
        return s_norm != t_norm

    def _compare_routines(
        self, source: Side, target: Side, reader: SideReader, notes: list[NotCompared]
    ) -> tuple[RoutineDiff, ...]:
        """Compara procedures/functions si el dialect tiene fetcher registrado en ``_ROUTINE_FETCHERS``.

        Si ningún lado tiene fetcher, devuelve tupla vacía. Si un fetcher no puede listar las routines
        (``MetadataIntrospectionError``), también: una lista vacía o parcial daría falsos "added"/"removed".
        El emparejamiento es case-insensitive y usa ``signature`` (sobrecargas PostgreSQL) solo si todas las routines
        de ambos lados la traen: entre motores distintos (PostgreSQL frente a MariaDB) se empareja por nombre.
        """
        try:
            source_routines, target_routines = reader.both(
                partial(self._get_routines_safe, source.inspector, source.schema),
                partial(self._get_routines_safe, target.inspector, target.schema),
            )
        except MetadataIntrospectionError as exc:
            self.logger.warning("Se omite la comparación de routines: %s", exc)
            notes.append(NotCompared("ROUTINES_UNAVAILABLE"))
            return ()

        if source_routines is None and target_routines is None:
            self.logger.debug("El dialect no soporta listado de routines; se omite la comparación.")
            notes.append(NotCompared("ROUTINES_UNAVAILABLE"))
            return ()

        by_signature: bool = all("signature" in r for r in [*(source_routines or []), *(target_routines or [])])

        def key_fn(routine: Mapping[str, str]) -> str:
            return self._routine_key(routine, by_signature=by_signature)

        source_map: dict[str, dict[str, str]] = self._case_insensitive_key_map(
            source_routines or [], key_fn, kind="routines origen"
        )
        target_map: dict[str, dict[str, str]] = self._case_insensitive_key_map(
            target_routines or [], key_fn, kind="routines destino"
        )

        diffs: list[RoutineDiff] = []

        for key in sorted(set(source_map) - set(target_map)):
            source_routine = source_map[key]
            diffs.append(
                RoutineDiff(
                    routine_name=source_routine["name"],
                    routine_type=cast(_RoutineType, source_routine.get("type", "PROCEDURE")),
                    status="added",
                    source_definition=source_routine.get("definition", ""),
                ),
            )

        for key in sorted(set(target_map) - set(source_map)):
            target_routine: dict[str, str] = target_map[key]
            diffs.append(
                RoutineDiff(
                    routine_name=target_routine["name"],
                    routine_type=cast(_RoutineType, target_routine.get("type", "PROCEDURE")),
                    status="removed",
                    target_definition=target_routine.get("definition", ""),
                ),
            )

        for key in sorted(set(source_map) & set(target_map)):
            s_r: dict[str, str] = source_map[key]
            t_r: dict[str, str] = target_map[key]
            s_ddl, t_ddl = s_r.get("definition", ""), t_r.get("definition", "")
            if not s_ddl and not t_ddl:
                notes.append(NotCompared("DEFINITION_UNAVAILABLE", s_r["name"]))
            elif self._definitions_differ(source, target, s_ddl, t_ddl):
                diffs.append(
                    RoutineDiff(
                        routine_name=s_r["name"],
                        routine_type=cast(_RoutineType, s_r.get("type", "PROCEDURE")),
                        status="modified",
                        source_definition=s_r.get("definition", ""),
                        target_definition=t_r.get("definition", ""),
                    ),
                )

        return tuple(diffs)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _parse_url_safe(inspector: Inspector) -> URL | None:
        """Parsea la URL del engine asociado al inspector; devuelve None si no es posible."""
        engine: Any | None = getattr(inspector, "engine", None)
        url_raw: Any = getattr(engine, "url", None)
        if url_raw is None:
            return None
        try:
            return make_url(str(url_raw))
        except ArgumentError, ValueError:
            return None

    @staticmethod
    def _engine_name(inspector: Inspector, url_obj: URL | None) -> str:
        """Nombre del motor (``postgresql``, ``oracle``…) sin driver; ``db`` si no se puede saber."""
        if url_obj is not None and url_obj.drivername:
            return url_obj.drivername.split("+")[0].lower()
        dialect_name: Any = getattr(getattr(inspector, "dialect", None), "name", None)
        return dialect_name.lower() if isinstance(dialect_name, str) and dialect_name else "db"

    @staticmethod
    def _effective_schema(inspector: Inspector, schema: str | None, url_obj: URL | None) -> str | None:
        """Schema que identifica el lado comparado: el pedido, el ``default_schema_name`` del inspector o el de la URL.

        Sin los dos primeros, la URL solo aporta lo que en el motor ya es el schema: el usuario en Oracle y la base de
        datos en MariaDB/MySQL. Nunca host, puerto ni ruta.
        """
        if schema:
            return schema
        default_schema: Any = getattr(inspector, "default_schema_name", None)
        if isinstance(default_schema, str) and default_schema:
            return default_schema
        if url_obj is None:
            return None
        dialect = (url_obj.drivername or "").split("+")[0].lower()
        if dialect == "oracle":
            return url_obj.username or None
        if dialect in ("mariadb", "mysql"):
            return (url_obj.database or "").split("?")[0] or None
        return None

    @staticmethod
    def _build_label(inspector: Inspector, schema: str | None) -> str:
        """Etiqueta por defecto de un lado de la comparación: ``motor [schema]``.

        No lleva datos de conexión (host, puerto, usuario, ruta del fichero SQLite ni parámetros de la URL): la etiqueta
        llega al log, al ``SchemaDiff`` y a todos los informes (G23). Para distinguir dos lados con el mismo motor y
        schema, pasa ``source_label``/``target_label`` a :meth:`compare`.
        """
        url_obj = SchemaComparator._parse_url_safe(inspector)
        engine = SchemaComparator._engine_name(inspector, url_obj)
        effective_schema = SchemaComparator._effective_schema(inspector, schema, url_obj)
        return f"{engine} [{effective_schema}]" if effective_schema else engine

    #: Nombres de FK que genera el motor cuando la FK no se nombra; cambian entre schemas con la misma FK.
    #: Ampliable: ``SchemaComparator._GENERATED_FK_NAME_PATTERNS += (re.compile(...),)``.
    _GENERATED_FK_NAME_PATTERNS: ClassVar[tuple[re.Pattern[str], ...]] = (
        re.compile(r"^SYS_C\d+$", re.IGNORECASE),  # Oracle
        re.compile(r"^FK__.+__[0-9A-F]{8}$", re.IGNORECASE),  # SQL Server: FK__<tabla>__<col>__<hex>
    )

    #: Nombres de índice que genera el motor (sobre todo para un ``UNIQUE`` sin nombre); verificados en el banco.
    #: MySQL/MariaDB no figuran: nombran el índice como su primera columna (``a``, ``a_2``), indistinguible de un
    #: nombre puesto a mano y estable entre schemas.
    _GENERATED_INDEX_NAME_PATTERNS: ClassVar[tuple[re.Pattern[str], ...]] = (
        re.compile(r"^SYS_C\d+$", re.IGNORECASE),  # Oracle
        re.compile(r"^UQ__.+__[0-9A-F]{16}$", re.IGNORECASE),  # SQL Server: UQ__<tabla>__<hex16>
    )

    #: Longitud máxima de un nombre en PostgreSQL: al llegar a ella recorta la tabla y las columnas.
    _POSTGRESQL_NAME_LENGTH: ClassVar[int] = 63

    #: Abreviaturas de dialect SQLAlchemy para nombres de fichero de reporte.
    _DIALECT_ABBREV: ClassVar[dict[str, str]] = {
        "postgresql": "pg",
        "mariadb": "maria",
        "mysql": "mysql",
        "oracle": "ora",
        "mssql": "mssql",
        "sqlite": "sqlite",
        "hsqldb": "hsqldb",
    }

    @staticmethod
    def _build_short_label(inspector: Inspector, schema: str | None) -> str:
        """Etiqueta compacta para el nombre de fichero de reporte: ``<motor abreviado>_<schema>``.

        Mismo schema que :meth:`_build_label` y, como ella, sin host, puerto, usuario ni ruta (G23).
        """
        url_obj = SchemaComparator._parse_url_safe(inspector)
        engine = SchemaComparator._engine_name(inspector, url_obj)
        effective_schema = SchemaComparator._effective_schema(inspector, schema, url_obj)
        engine_short = SchemaComparator._DIALECT_ABBREV.get(engine, engine[:6])
        return "_".join(part for part in (engine_short, effective_schema) if part)

    @staticmethod
    def _unqualify(definition: str, schema: str | None) -> str:
        """Quita el prefijo del propio schema (``s.``, ``"s".``, ``[s].``, `` `s`. ``) para comparar definiciones.

        ``pg_get_functiondef``, ``OBJECT_DEFINITION`` y otros guardan el nombre calificado del objeto: sin esto, la misma
        vista o routine en dos schemas distintos salía como modificada (H-30). Solo para comparar; el informe muestra
        la definición tal cual.
        """
        return unqualify(definition, schema)

    @staticmethod
    def _normalize_ddl(definition: str, *, same_engine: bool = False) -> str:
        """Normalización universal de DDL delegada a ``DdlNormalizer.normalize_for_comparison``.

        Para añadir patrones de normalización::

            DdlNormalizer._VIEW_STRIP_PATTERNS.append((r"MY_PATTERN", ""))
            # o bien para patrones de comparación cross-motor:
            DdlNormalizer._COMPARISON_EXTRA_PATTERNS.append((r"MY_PATTERN", ""))
        """
        return DdlNormalizer.normalize_for_comparison(definition, same_engine=same_engine)

    @classmethod
    def _match_by_structure[T](
        cls,
        source_map: Mapping[str, T],
        target_map: Mapping[str, T],
        only_source: list[str],
        only_target: list[str],
        *,
        generated: tuple[Callable[[T], bool], Callable[[T], bool]],
        structure: Callable[[T], tuple[Any, ...]],
    ) -> dict[str, str]:
        """Empareja por estructura las FKs o índices sin pareja por nombre cuyo nombre generó el motor en ambos lados.

        Los nombres que genera el motor cuando no se da uno (Oracle ``SYS_C…``, SQL Server ``FK__…``/``UQ__…``)
        cambian entre schemas con el mismo objeto. Solo se emparejan si los dos nombres son generados (o no hay
        nombre): un nombre puesto por el usuario que cambia es una diferencia real. Uno a uno, en el orden de las
        claves.

        Returns:
            Clave del objeto origen → clave del objeto destino emparejado.
        """
        is_generated_source, is_generated_target = generated
        free_target: list[str] = [k for k in only_target if is_generated_target(target_map[k])]
        matches: dict[str, str] = {}
        for s_key in only_source:
            s_obj = source_map[s_key]
            if not is_generated_source(s_obj):
                continue
            wanted = structure(s_obj)
            t_key = next((k for k in free_target if structure(target_map[k]) == wanted), None)
            if t_key is not None:
                matches[s_key] = t_key
                free_target.remove(t_key)
        return matches

    @staticmethod
    def _is_generated_name(name: str | None, patterns: tuple[re.Pattern[str], ...]) -> bool:
        """Si el nombre de una FK o índice lo generó el motor (o no tiene nombre)."""
        return not name or any(pattern.search(name) for pattern in patterns)

    @classmethod
    def _is_table_name_pattern(cls, name: str, table: str, columns: Sequence[str], suffix: str) -> bool:
        """Si ``name`` es el que PostgreSQL da a un objeto sin nombre: ``<tabla>_<columnas>_<sufijo>[N]`` (C-13).

        Un índice puesto a mano también suele acabar en ``_idx`` o ``_key``: tienen que coincidir la tabla y las
        columnas. ``columns`` vacío admite cualquier texto (índices de expresión: ``<tabla>_lower_idx``).
        """
        if len(name.encode()) >= cls._POSTGRESQL_NAME_LENGTH:
            return re.search(rf"_(?:{suffix})\d*$", name, re.IGNORECASE) is not None
        middle = re.escape("_".join(columns)) if columns else r"\w+"
        return re.fullmatch(rf"{re.escape(table)}_{middle}_(?:{suffix})\d*", name, re.IGNORECASE) is not None

    @classmethod
    def _is_generated_index_name(cls, index: IndexInfo, table: str) -> bool:
        if cls._is_generated_name(index.name, cls._GENERATED_INDEX_NAME_PATTERNS):
            return True
        columns = [] if "expression" in index.features else index.columns.split(",")
        return cls._is_table_name_pattern(index.name, table, columns, "key|idx")

    @classmethod
    def _is_generated_fk_name(cls, fk: ReflectedForeignKeyConstraint, table: str) -> bool:
        name = fk.get("name")
        if not name or cls._is_generated_name(name, cls._GENERATED_FK_NAME_PATTERNS):
            return True
        if re.fullmatch(rf"{re.escape(table)}_ibfk_\d+", name, re.IGNORECASE):  # MySQL/MariaDB
            return True
        return cls._is_table_name_pattern(name, table, fk.get("constrained_columns") or [], "fkey")

    @classmethod
    def _fk_structure(cls, fk: ReflectedForeignKeyConstraint, *, engines: tuple[str, str]) -> tuple[str, ...]:
        """Columnas, tabla y columnas referenciadas de una FK, en minúsculas, y sus acciones.

        ``RESTRICT`` equivale a ``NO ACTION`` en MySQL y MariaDB, y se trata igual entre motores distintos. Oracle no
        tiene ``ON UPDATE``: frente a otro motor no se compara.
        """
        same_restrict = engines[0] != engines[1] or engines[0] in ("mariadb", "mysql")
        delete, update = (
            "" if same_restrict and action == "RESTRICT" else action
            for action in (cls._fk_action(fk, "ondelete"), cls._fk_action(fk, "onupdate"))
        )
        return (
            cls._join_columns(fk.get("constrained_columns")).lower(),
            (fk.get("referred_table") or "").lower(),
            cls._join_columns(fk.get("referred_columns")).lower(),
            delete,
            "" if engines[0] != engines[1] and "oracle" in engines else update,
        )

    @staticmethod
    def _fk_key(fk: ReflectedForeignKeyConstraint) -> str:
        """Genera una clave única para una FK, incluyendo FKs anónimas (name=None).

        Para FKs con nombre usa el nombre como clave.
        Para FKs anónimas (comunes en SQLite) genera una clave sintética basada en
        columnas restringidas, tabla referenciada y columnas referenciadas.
        """
        name = fk.get("name")
        if name:
            return str(name)
        cols = ",".join(fk.get("constrained_columns") or [])
        ref_table = fk.get("referred_table") or ""
        ref_cols = ",".join(fk.get("referred_columns") or [])
        return f"__anon__{cols}__{ref_table}__{ref_cols}"

    @staticmethod
    def _routine_key(routine: Mapping[str, str], *, by_signature: bool) -> str:
        """Clave de emparejamiento de una routine: firma (si ``by_signature``) o nombre, y tipo."""
        ident: str = routine["signature"] if by_signature else routine["name"]
        return f"{ident}\x00{routine.get('type', 'PROCEDURE')}"

    @staticmethod
    def _case_insensitive_key_map[T](
        items: Iterable[T],
        key_fn: Callable[[T], str],
        *,
        kind: str,
    ) -> dict[str, T]:
        """Agrupa items en un dict indexado por ``key_fn(item).lower()``.

        Soporta motores con convenciones de case distintas (p.ej. índices/FKs
        UPPERCASE en Oracle vs lowercase en PostgreSQL) evitando falsos
        positivos "added+removed" por diferencia de case únicamente. El nombre
        canónico de cada item se recupera llamando de nuevo a ``key_fn`` sobre
        el item almacenado. Advierte (no falla) si dos items colisionan al
        normalizar el case.
        """
        result: dict[str, T] = {}
        for item in items:
            raw_key = key_fn(item)
            lowered_key = raw_key.lower()
            if lowered_key in result:
                logger.warning(
                    "Colisión de case en %s: '%s' y '%s' colisionan al normalizar; se usará '%s'.",
                    kind,
                    key_fn(result[lowered_key]),
                    raw_key,
                    key_fn(result[lowered_key]),
                )
            else:
                result[lowered_key] = item
        return result

    @staticmethod
    def _join_columns(column_names: Sequence[str | None] | None) -> str:
        """Une nombres de columnas filtrando Nones (columnas de índices por expresión)."""
        if not column_names:
            return ""
        return ",".join(c for c in column_names if c is not None)

    @staticmethod
    def _get_routines_safe(inspector: Inspector, schema: str | None) -> list[dict[str, str]] | None:
        """Routines del schema como ``{"name", "type", "definition"[, "signature"]}``; ``None`` si no hay catálogo.

        Se leen del catálogo de ``metadata/`` con una consulta por schema (``Kind.ROUTINES``, ADR-003 C4). Un fetcher
        registrado en ``_ROUTINE_FETCHERS`` para el **dialect SQLAlchemy** (``"mssql"`` para SQL Server; ver
        ``_DB_TYPE_TO_DIALECT``) tiene prioridad, para motores sin ``CatalogDialect`` o lecturas propias::

            SchemaComparator._ROUTINE_FETCHERS["midialecto"] = mi_fetcher  # (inspector, schema) -> list[dict]

        En PostgreSQL cada routine lleva ``signature`` = ``nombre(argumentos)``, que el comparador usa para emparejar
        sobrecargas aunque solo un lado las tenga; ``name`` incluye los argumentos solo si hay sobrecargas en ese lado.
        """
        # inspector.engine es canónico en SA 2.x (el proyecto exige sqlalchemy>=2.0)
        engine: Any | None = getattr(inspector, "engine", None)
        dialect_name: str = str(getattr(getattr(engine, "dialect", None), "name", ""))
        fetcher: Callable[[Inspector, str | None], list[dict[str, str]]] | None = (
            SchemaComparator._ROUTINE_FETCHERS.get(dialect_name)
        )
        if fetcher is not None:
            return fetcher(inspector, schema)
        routines = schema_routines(inspector, schema)
        if routines is None:
            return None
        if dialect_name != "postgresql":
            return [{"name": r.name, "type": r.routine_type, "definition": r.definition or ""} for r in routines]
        overloads = Counter(r.name for r in routines)
        result: list[dict[str, str]] = []
        for r in routines:
            signature = f"{r.name}({r.signature})"
            result.append(
                {
                    "name": signature if overloads[r.name] > 1 else r.name,
                    "type": r.routine_type,
                    "definition": r.definition or "",
                    "signature": signature,
                }
            )
        return result

    # ------------------------------------------------------------------
    # Resumen
    # ------------------------------------------------------------------

    @staticmethod
    def _build_summary(
        table_diffs: tuple[TableDiff, ...],
        view_diffs: tuple[ViewDiff, ...],
        routine_diffs: tuple[RoutineDiff, ...],
    ) -> str:
        """Construye un resumen textual de las diferencias encontradas."""
        parts: list[str] = []
        if table_diffs:
            added: int = sum(1 for t in table_diffs if t.status == "added")
            removed: int = sum(1 for t in table_diffs if t.status == "removed")
            modified: int = sum(1 for t in table_diffs if t.status == "modified")
            parts.append(f"Tablas: {added} añadidas, {removed} eliminadas, {modified} modificadas")
        if view_diffs:
            parts.append(f"Vistas: {len(view_diffs)} diferencias")
        if routine_diffs:
            parts.append(f"Routines: {len(routine_diffs)} diferencias")
        return " | ".join(parts) if parts else "Sin diferencias"
