"""Escritor de tipos hacia PostgreSQL: ``CanonicalType`` → tipo de la columna destino (R-3a de TY-11).

Sustituye la decisión de tipo de los transformers Oracle, MariaDB/MySQL y SQL Server → PostgreSQL y de sus mapas
``type_map_*_to_postgresql`` (v1), con el mismo resultado. El tipo sale del ``CanonicalType``; el nombre del tipo origen
solo da los textos (:mod:`._messages_postgresql`) y resuelve lo que el ``CanonicalType`` no distingue a propósito
(``_BY_NAME`` y las ramas marcadas: distinciones de ``SOURCE_DISTINCTIONS`` de R-2 e incoherencias de v1, D-5).

Las fracciones de segundo del origen las ajusta después el transformer (``_apply_fractions``), como en v1.
"""

from __future__ import annotations

from ...ir.models import CanonicalColumn, MigrationWarning
from ..canonical import CanonicalType, TypeKind
from ..capabilities import TypeCapabilities
from ._common import fit_decimal, omitted, source_base, source_family, type_warning, unknown, with_message
from ._messages_postgresql import MESSAGES
from ._options import WriterOptions
from ._result import ColumnType

#: Entero por bytes del origen.
_INTEGER = {1: "SMALLINT", 2: "SMALLINT", 3: "INTEGER", 4: "INTEGER", 8: "BIGINT"}
#: Entero sin signo de MariaDB/MySQL que no cabe en el entero con signo del mismo tamaño (TY-05, 9.1.0).
_UNSIGNED_WIDER = {2: "INTEGER", 4: "BIGINT", 8: "NUMERIC(20,0)"}
#: Tipos que v1 resuelve por nombre aunque el ``CanonicalType`` sea otro: (familia, tipo origen) → tipo destino.
_BY_NAME: dict[tuple[str, str], str] = {
    # Oracle: INTEGER/INT/SMALLINT son NUMBER(38) para el lector; v1 usa el nombre (SOURCE_DISTINCTIONS).
    ("oracle", "INTEGER"): "INTEGER",
    ("oracle", "INT"): "INTEGER",
    ("oracle", "SMALLINT"): "SMALLINT",
    # BFILE es un localizador de fichero: v1 guarda la ruta como texto.
    ("oracle", "BFILE"): "TEXT",
    # DATE de Oracle tiene precisión fija (SOURCE_DISTINCTIONS, J-11).
    ("oracle", "DATE"): "TIMESTAMP",
    # DATETIME2 declara la precisión; DATETIME y SMALLDATETIME no (SOURCE_DISTINCTIONS, J-5).
    ("sqlserver", "DATETIME2"): "TIMESTAMP(6)",
    # PostgreSQL tiene POINT y POLYGON nativos; el resto de subtipos va a GEOMETRY de PostGIS (SOURCE_DISTINCTIONS).
    ("mariadb", "POINT"): "POINT",
    ("mariadb", "POLYGON"): "POLYGON",
}


def write(
    canonical: CanonicalType,
    column: CanonicalColumn,
    caps: TypeCapabilities,
    options: WriterOptions,
    *,
    source_engine: str,
    table: str,
) -> ColumnType:
    """Tipo PostgreSQL de ``column`` (leída como ``canonical``), con su comentario y sus avisos.

    Args:
        canonical: Lo que es el tipo origen (lector de R-2).
        column: Columna del IR del origen (nombre, tipo origen y avisos que ya trae).
        caps: Capacidades de PostgreSQL.
        options: Opciones del planificador (``number_fallback``).
        source_engine: Motor origen (``"mysql"`` usa los textos de MariaDB).
        table: Tabla origen, para los avisos.
    """
    family = source_family(source_engine)
    base = source_base(family, column.source_type)
    message = MESSAGES.get((family, base))
    if message is None:
        return unknown(family, column, table, "TEXT")
    if canonical.kind is TypeKind.ROWID:
        return omitted(message, column, table)
    if family == "oracle" and base == "NUMBER":
        return _oracle_number(canonical, column, caps, options, table)
    target = _BY_NAME.get((family, base)) or _by_kind(canonical, caps, family)
    warnings: list[MigrationWarning] = []
    if canonical.kind is TypeKind.INTEGER and canonical.unsigned and canonical.byte_size in _UNSIGNED_WIDER:
        wider = _UNSIGNED_WIDER[canonical.byte_size]
        warnings.append(
            type_warning(
                table,
                column,
                wider,
                f"{base} UNSIGNED → {wider}: cubre el rango sin signo (en lugar de {target})",
                "INFO",
                source_type=f"{base} UNSIGNED",
            )
        )
        target = wider
    return with_message(message, column, table, target, warnings)


def _by_kind(canonical: CanonicalType, caps: TypeCapabilities, family: str) -> str:
    kind = canonical.kind
    if kind is TypeKind.BOOLEAN:
        return "BOOLEAN"
    if kind is TypeKind.INTEGER:
        return _INTEGER[canonical.byte_size or 4]
    if kind is TypeKind.DECIMAL:
        return f"NUMERIC({canonical.precision or 18},{canonical.scale or 0})"
    if kind is TypeKind.MONEY:
        return f"NUMERIC({canonical.precision or 19},{4 if canonical.scale is None else canonical.scale})"
    if kind is TypeKind.FLOAT:
        return "REAL" if canonical.byte_size == 4 else "DOUBLE PRECISION"
    if kind is TypeKind.TEXT:
        return _text(canonical)
    if kind is TypeKind.BINARY:
        return "BYTEA"
    if kind is TypeKind.BITS:
        return f"BIT({canonical.length or 1})"
    if kind is TypeKind.DATETIME:
        if canonical.time_zone in ("offset", "local"):
            return "TIMESTAMPTZ"
        if family == "oracle":
            # Solo el TIMESTAMP de Oracle lleva la precisión en el tipo (6 si no la declara); el resto va sin ella y la
            # pone _apply_fractions (DATE de Oracle y DATETIME2 van por nombre).
            return f"TIMESTAMP({caps.max_fsp if canonical.fsp is None else min(canonical.fsp, caps.max_fsp)})"
        return "TIMESTAMP"
    return _FIXED.get(kind, "TEXT")


def _text(canonical: CanonicalType) -> str:
    if canonical.unlimited:
        return "TEXT"
    if canonical.length_unit == "BYTE":
        # Familia TEXT de MariaDB/MySQL (máximo en bytes): TINYTEXT cabe en VARCHAR(255); el resto, TEXT.
        return "VARCHAR(255)" if (canonical.length or 0) <= 255 else "TEXT"
    if canonical.fixed:
        return f"CHAR({canonical.length or 1})"
    return f"VARCHAR({canonical.length or 255})"


_FIXED: dict[TypeKind, str] = {
    TypeKind.DATE: "DATE",
    TypeKind.TIME: "TIME",
    TypeKind.INTERVAL_YEAR_MONTH: "INTERVAL",
    TypeKind.INTERVAL_DAY_SECOND: "INTERVAL",
    TypeKind.INTERVAL: "INTERVAL",
    TypeKind.YEAR: "SMALLINT",
    TypeKind.UUID: "UUID",
    TypeKind.JSON: "JSONB",
    TypeKind.XML: "XML",
    TypeKind.ENUM: "TEXT",
    TypeKind.SET: "TEXT",
    TypeKind.SPATIAL: "GEOMETRY",
}


def _oracle_number(
    canonical: CanonicalType, column: CanonicalColumn, caps: TypeCapabilities, options: WriterOptions, table: str
) -> ColumnType:
    """``NUMBER`` de Oracle: entero por precisión, decimal o ``number_fallback`` sin precisión.

    ``NUMBER(*,0)`` es un entero de hasta 38 dígitos (TY-02, 9.1.0) y una PK ``NUMBER`` sin precisión, ``BIGINT``.
    """
    precision, scale, fallback = canonical.precision, canonical.scale, options.number_fallback
    comment: str | None = None
    warnings: list[MigrationWarning] = []
    if precision is None and scale == 0:
        target = "NUMERIC(38,0)"
    elif precision is None and fallback == "NUMERIC":
        target = "NUMERIC"  # sin límites en PostgreSQL: exacto (9.1.0)
    elif precision is None:
        target, comment = fallback, f"-- AVISO: NUMBER sin precisión → {fallback} (pérdida de exactitud posible)"
    elif scale is not None and scale > 0:
        target, warning = fit_decimal("NUMERIC", precision, scale, caps, table, column)
        warnings += [warning] if warning else []
    else:
        digits = precision - (scale or 0)  # NUMBER(4,-2) llega a 999900
        target = next((t for limit, t in ((4, "SMALLINT"), (9, "INTEGER"), (18, "BIGINT")) if digits <= limit), "")
        if not target:
            target, warning = fit_decimal("NUMERIC", precision, scale or 0, caps, table, column)
            warnings += [warning] if warning else []
    if column.is_primary_key and precision is None:
        target, comment = "BIGINT", None
        warnings.append(
            type_warning(
                table,
                column,
                target,
                "PK NUMBER sin precisión → BIGINT: una clave fuera de ±9,2·10^18 no cabe "
                "(elige NUMERIC(38,0) si la secuencia puede llegar ahí)",
                "INFO",
            )
        )
    if comment:
        warnings.append(type_warning(table, column, target, f"NUMBER sin precisión → {fallback}", "WARNING"))
    return ColumnType(target_type=target, ddl_comment=comment, warnings=tuple(warnings))


__all__: list[str] = ["write"]
