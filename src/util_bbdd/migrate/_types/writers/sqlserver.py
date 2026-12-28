"""Escritor de tipos hacia SQL Server: ``CanonicalType`` → tipo de la columna destino (R-3b de TY-11).

Sustituye la decisión de tipo de los transformers Oracle, MariaDB/MySQL y PostgreSQL → SQL Server y de sus mapas
``type_map_*_to_sqlserver`` (v1), con el mismo resultado. El tipo sale del ``CanonicalType`` y de los límites de
``TypeCapabilities`` (4000 en el texto nacional, 8000 en el binario; por encima, ``(MAX)`` con aviso). El nombre del
tipo origen solo da los textos (:mod:`._messages_sqlserver`) y resuelve lo que el ``CanonicalType`` no distingue a
propósito (``_BY_NAME`` y las ramas marcadas).

Las fracciones de segundo del origen las ajusta después el transformer (``_apply_fractions``), como en v1.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from ...ir.models import CanonicalColumn, MigrationWarning
from ..canonical import CanonicalType, TypeKind
from ..capabilities import TypeCapabilities
from ._common import (
    fit_decimal,
    numeric_without_precision,
    omitted,
    source_base,
    source_family,
    too_long,
    type_warning,
    unknown,
    values_length,
    with_length,
    with_message,
)
from ._messages_sqlserver import MESSAGES
from ._options import WriterOptions
from ._result import ColumnType

_ENGINE = "SQL Server"
_MAX_TEXT = "NVARCHAR(MAX)"
_MAX_BINARY = "VARBINARY(MAX)"
#: Entero por bytes del origen. El TINYINT de SQL Server no tiene signo (0..255): el de 1 byte va a SMALLINT.
_INTEGER = {1: "SMALLINT", 2: "SMALLINT", 3: "INT", 4: "INT", 8: "BIGINT"}
#: Entero sin signo que no cabe en el entero con signo del mismo tamaño (TY-05, 9.1.0; OID de PostgreSQL).
_UNSIGNED_WIDER = {2: "INT", 4: "BIGINT", 8: "NUMERIC(20,0)"}
#: Tipos que v1 resuelve por nombre aunque el ``CanonicalType`` sea otro: (familia, tipo origen) → tipo destino.
_BY_NAME: dict[tuple[str, str], str] = {
    # Oracle: INTEGER/INT/SMALLINT son NUMBER(38) para el lector; v1 usa el nombre (SOURCE_DISTINCTIONS).
    ("oracle", "INTEGER"): "INT",
    ("oracle", "INT"): "INT",
    ("oracle", "SMALLINT"): "SMALLINT",
    # FLOAT de Oracle va a FLOAT (que en SQL Server es FLOAT(53)); BINARY_DOUBLE, a FLOAT(53).
    ("oracle", "FLOAT"): "FLOAT",
    # BFILE es un localizador de fichero: v1 guarda la ruta como texto.
    ("oracle", "BFILE"): "VARCHAR(512)",
    # DATE de Oracle tiene precisión fija (SOURCE_DISTINCTIONS, J-11).
    ("oracle", "DATE"): "DATETIME2",
    # Familia BLOB de MariaDB: siempre (MAX) y sin el aviso de longitud que lleva un VARBINARY(n) que no cabe.
    ("mariadb", "BLOB"): _MAX_BINARY,
    ("mariadb", "MEDIUMBLOB"): _MAX_BINARY,
    # Red y geometría de PostgreSQL: texto con la longitud de su representación (SOURCE_DISTINCTIONS).
    ("postgresql", "INET"): "VARCHAR(45)",
    ("postgresql", "CIDR"): "VARCHAR(45)",
    ("postgresql", "MACADDR"): "VARCHAR(17)",
    ("postgresql", "MACADDR8"): "VARCHAR(23)",
    **{("postgresql", name): "VARCHAR(100)" for name in ("POINT", "LINE", "LSEG", "BOX", "CIRCLE")},
    **{("postgresql", name): "VARCHAR(200)" for name in ("PATH", "POLYGON")},
}
#: ``ENUM`` y ``SET`` van a texto de 255, o más si no caben (también sin valores: el lector no puede leerlos como tales).
_TEXT_VALUES = frozenset({("mariadb", "ENUM"), ("mariadb", "SET")})
_FIXED: dict[TypeKind, str] = {
    TypeKind.BOOLEAN: "BIT",
    TypeKind.MONEY: "MONEY",
    TypeKind.DATE: "DATE",
    TypeKind.INTERVAL_YEAR_MONTH: "VARCHAR(30)",
    TypeKind.INTERVAL_DAY_SECOND: "BIGINT",
    TypeKind.INTERVAL: "VARCHAR(30)",
    TypeKind.YEAR: "SMALLINT",
    TypeKind.UUID: "UNIQUEIDENTIFIER",
    TypeKind.JSON: _MAX_TEXT,
    TypeKind.XML: "XML",
    TypeKind.ENUM: "NVARCHAR(255)",
    TypeKind.SET: "NVARCHAR(255)",
    TypeKind.SPATIAL: "GEOMETRY",
}


@dataclass
class _Decision:
    """Tipo destino con el comentario y los avisos que lo explican (longitud que no cabe, ``NUMERIC`` sin precisión)."""

    target: str
    comment: str | None = None
    warnings: list[MigrationWarning] = field(default_factory=list)


def write(
    canonical: CanonicalType,
    column: CanonicalColumn,
    caps: TypeCapabilities,
    options: WriterOptions,
    *,
    source_engine: str,
    table: str,
) -> ColumnType:
    """Tipo SQL Server de ``column`` (leída como ``canonical``), con su comentario y sus avisos.

    Args:
        canonical: Lo que es el tipo origen (lector de R-2).
        column: Columna del IR del origen (nombre, tipo origen y avisos que ya trae).
        caps: Capacidades de SQL Server.
        options: Opciones del planificador (``number_fallback``, ``numeric_fallback``).
        source_engine: Motor origen (``"mysql"`` usa los textos de MariaDB).
        table: Tabla origen, para los avisos.
    """
    family = source_family(source_engine)
    base = source_base(family, column.source_type)
    message = MESSAGES.get((family, base))
    if message is None:
        return unknown(family, column, table, _MAX_TEXT)
    if canonical.kind is TypeKind.ROWID:
        return omitted(message, column, table)
    if family == "oracle" and base == "NUMBER":
        return _oracle_number(canonical, column, caps, options, table)
    if canonical.kind is TypeKind.BITS and canonical.fixed and (canonical.length or 1) == 1:
        return ColumnType(target_type="BIT")  # BIT(1) es exacto en SQL Server: sin aviso (D-5, 9.3.0)
    named = _BY_NAME.get((family, base))
    if (family, base) in _TEXT_VALUES:
        length, limit = values_length(column), caps.nvarchar_max
        assert limit is not None  # SQL Server siempre tiene límite
        message = with_length(message, length)
        fits = length <= limit
        decision = (
            _Decision(f"NVARCHAR({length})")
            if fits
            else _too_long(table, column.name, f"{base}({length})", _MAX_TEXT, limit)
        )
    elif named:
        decision = _Decision(named)
    else:
        decision = _by_kind(canonical, column, caps, options, family, base, table)
    if named is None and canonical.kind is TypeKind.INTEGER and canonical.unsigned:
        wider = _UNSIGNED_WIDER.get(canonical.byte_size or 0)
        if wider is not None:
            if family == "mariadb":  # el OID de PostgreSQL lleva el aviso de su texto
                decision.warnings.append(
                    type_warning(
                        table,
                        column,
                        wider,
                        f"{base} UNSIGNED → {wider}: cubre el rango sin signo (en lugar de {decision.target})",
                        "INFO",
                        source_type=f"{base} UNSIGNED",
                    )
                )
            decision.target = wider
    result = with_message(message, column, table, decision.target, decision.warnings)
    return replace(result, ddl_comment=decision.comment) if decision.comment else result


def _by_kind(
    canonical: CanonicalType,
    column: CanonicalColumn,
    caps: TypeCapabilities,
    options: WriterOptions,
    family: str,
    base: str,
    table: str,
) -> _Decision:
    kind = canonical.kind
    # v1 nombra la columna del aviso de longitud por su nombre original desde PostgreSQL y por su nombre en el resto.
    name = column.original_name if family == "postgresql" else column.name
    # Y escribe el tipo origen en mayúsculas desde PostgreSQL y tal cual en el resto.
    label = base if family == "postgresql" else column.source_type
    if kind is TypeKind.INTEGER:
        return _Decision(_INTEGER[canonical.byte_size or 4])
    if kind is TypeKind.DECIMAL:
        return _decimal(canonical, column, caps, options, family, base, table)
    if kind is TypeKind.FLOAT:
        return _Decision("REAL" if canonical.byte_size == 4 else "FLOAT(53)")
    if kind is TypeKind.TEXT:
        return _text(canonical, caps, table, name, label)
    if kind is TypeKind.BINARY:
        return _binary(canonical, caps, table, name, label)
    if kind is TypeKind.BITS:
        return _bits(canonical, caps, table, name, label)
    if kind is TypeKind.DATETIME:
        return _Decision(_datetime(canonical, caps, family))
    if kind is TypeKind.TIME:
        if canonical.time_zone == "offset":
            return _Decision("VARCHAR(21)")  # TIME WITH TIME ZONE de PostgreSQL: SQL Server no tiene hora con zona
        return _Decision("TIME(6)" if family == "postgresql" else "TIME")
    return _Decision(_FIXED.get(kind, _MAX_TEXT))


def _too_long(table: str, name: str, source: str, target: str, limit: int) -> _Decision:
    comment, warning = too_long(table, name, source, target, _ENGINE, limit)
    return _Decision(target, comment, [warning])


def _text(canonical: CanonicalType, caps: TypeCapabilities, table: str, name: str, label: str) -> _Decision:
    if canonical.unlimited:
        return _Decision(_MAX_TEXT)
    if canonical.length_unit == "BYTE":
        # Familia TEXT de MariaDB/MySQL (máximo en bytes): TINYTEXT cabe en NVARCHAR(255); el resto, (MAX).
        return _Decision("NVARCHAR(255)" if (canonical.length or 0) <= 255 else _MAX_TEXT)
    limit = caps.nchar_max if canonical.fixed else caps.nvarchar_max
    assert limit is not None  # SQL Server siempre tiene límite
    length = canonical.length or (1 if canonical.fixed else 255)
    if length > limit:
        return _too_long(table, name, f"{label}({length})", _MAX_TEXT, limit)
    return _Decision(f"{'NCHAR' if canonical.fixed else 'NVARCHAR'}({length})")


def _binary(canonical: CanonicalType, caps: TypeCapabilities, table: str, name: str, label: str) -> _Decision:
    if canonical.unlimited:
        return _Decision(_MAX_BINARY)
    if canonical.fixed:
        return _Decision(f"BINARY({canonical.length or 1})")
    limit = caps.varbinary_max
    assert limit is not None
    length = canonical.length or 255
    if length > limit:
        return _too_long(table, name, f"{label}({length})", _MAX_BINARY, limit)
    return _Decision(f"VARBINARY({length})")


def _bits(canonical: CanonicalType, caps: TypeCapabilities, table: str, name: str, label: str) -> _Decision:
    """La cadena de bits como texto: ``BIT(n > 1)`` → ``CHAR(n)``, ``BIT VARYING(n)`` → ``VARCHAR(n)`` (D-5, 9.3.0).

    SQL Server no tiene cadenas de bits; ``BIT(1)`` ya salió en :func:`write`. Por encima de 8000, ``VARCHAR(MAX)``.
    """
    if canonical.unlimited:
        return _Decision("VARCHAR(MAX)")
    limit = caps.char_max if canonical.fixed else caps.varchar_max
    assert limit is not None
    bits = canonical.length or 1
    if bits > limit:
        return _too_long(table, name, f"{label}({bits})", "VARCHAR(MAX)", limit)
    return _Decision(f"{'CHAR' if canonical.fixed else 'VARCHAR'}({bits})")


def _decimal(
    canonical: CanonicalType,
    column: CanonicalColumn,
    caps: TypeCapabilities,
    options: WriterOptions,
    family: str,
    base: str,
    table: str,
) -> _Decision:
    precision, scale = canonical.precision, canonical.scale
    if family == "postgresql":
        if precision is None:
            # NUMERIC sin precisión: numeric_fallback del planificador (9.1.0), con aviso (C-4a de R-0, 9.3.0). Sin
            # él (transformer usado sin planificador, R-5 de TY-11), la escala de la columna o 10, como hasta 9.3.0
            target = options.numeric_fallback or f"NUMERIC(38,{10 if column.scale is None else column.scale})"
            warning = numeric_without_precision(table, column, target)
            return _Decision(target, warnings=[warning] if warning else [])
        scale = 10 if scale is None else scale
    # Desde Oracle y MariaDB, DECIMAL y NUMERIC conservan su nombre (equivalentes en SQL Server).
    keyword = "DECIMAL" if base == "DECIMAL" else "NUMERIC"
    target, over = fit_decimal(keyword, precision or 18, scale or 0, caps, table, column)
    return _Decision(target, warnings=[over] if over else [])


def _datetime(canonical: CanonicalType, caps: TypeCapabilities, family: str) -> str:
    """Fecha y hora; la precisión que no da el tipo la pone después ``_apply_fractions``."""
    if canonical.time_zone == "offset":
        return "DATETIMEOFFSET"
    if family == "postgresql":
        return "DATETIMEOFFSET(6)" if canonical.time_zone == "local" else "DATETIME2(6)"
    if canonical.time_zone == "local" or family != "oracle":
        return "DATETIME2"  # TIMESTAMP WITH LOCAL TIME ZONE de Oracle y DATETIME/TIMESTAMP de MariaDB
    # Solo el TIMESTAMP de Oracle lleva la precisión en el tipo (7 si no la declara; DATE va por nombre).
    return f"DATETIME2({caps.max_fsp if canonical.fsp is None else min(canonical.fsp, caps.max_fsp)})"


def _oracle_number(
    canonical: CanonicalType, column: CanonicalColumn, caps: TypeCapabilities, options: WriterOptions, table: str
) -> ColumnType:
    """``NUMBER`` de Oracle: entero por precisión, decimal o ``number_fallback`` sin precisión.

    ``NUMBER(1..4,0)`` va a ``SMALLINT``: el ``TINYINT`` de SQL Server no tiene signo (C-5 de R-0, 9.3.0).
    ``NUMBER(*,0)`` es un entero de hasta 38 dígitos (TY-02, 9.1.0) y una PK ``NUMBER`` sin precisión, ``BIGINT``.
    """
    precision, scale, fallback = canonical.precision, canonical.scale, options.number_fallback
    comment: str | None = None
    warnings: list[MigrationWarning] = []
    if precision is None and scale == 0:
        target = "NUMERIC(38,0)"
    elif precision is None:
        target, comment = fallback, f"-- AVISO: NUMBER sin precisión → {fallback} (pérdida de exactitud posible)"
    elif scale is not None and scale > 0:
        target, warning = fit_decimal("NUMERIC", precision, scale, caps, table, column)
        warnings += [warning] if warning else []
    else:
        digits = precision - (scale or 0)  # NUMBER(4,-2) llega a 999900
        target = next((t for limit, t in ((4, "SMALLINT"), (9, "INT"), (18, "BIGINT")) if digits <= limit), "")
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
        warnings.append(type_warning(table, column, target, comment.removeprefix("-- AVISO: ").strip(), "WARNING"))
    return ColumnType(target_type=target, ddl_comment=comment, warnings=tuple(warnings))


__all__: list[str] = ["write"]
