"""Escritor de tipos hacia MariaDB y MySQL: ``CanonicalType`` → tipo de la columna destino (R-3c de TY-11).

Sustituye la decisión de tipo de los transformers Oracle, SQL Server y PostgreSQL → MariaDB/MySQL y de sus mapas
``type_map_*_to_mariadb`` (v1), con el mismo resultado. Los dos motores comparten tipos: ``caps.family`` es
``"mariadb"`` para ambos. El tipo sale del ``CanonicalType`` y de los límites de ``TypeCapabilities`` (``CHAR`` y
``BINARY`` hasta 255, ``VARCHAR`` según el charset, ``VARBINARY`` hasta 65532, ``BIT`` hasta 64; por encima, el tipo
que cabe con aviso). El nombre del tipo origen solo da los textos (:mod:`._messages_mariadb`) y resuelve lo que el
``CanonicalType`` no distingue a propósito (``_BY_NAME`` y las ramas marcadas).

Entre MariaDB y MySQL no hay escritor: el tipo completo del origen pasa tal cual (``type_writer`` devuelve ``None``).
Las fracciones de segundo del origen las ajusta después el transformer (``_apply_fractions``), como en v1.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ...ir.models import CanonicalColumn, MigrationWarning
from ..canonical import CanonicalType, TypeKind
from ..capabilities import TypeCapabilities, type_capabilities
from ._common import (
    fit_decimal,
    numeric_without_precision,
    omitted,
    source_base,
    source_family,
    type_warning,
    unknown,
    with_message,
)
from ._messages_mariadb import MESSAGES
from ._options import WriterOptions
from ._result import ColumnType

_LONGTEXT = "LONGTEXT"
_LONGBLOB = "LONGBLOB"
#: Texto nacional de Oracle (``NVARCHAR2``, ``NCHAR``, ``NCLOB``): siempre utf8mb4, sea cual sea el charset elegido.
_NATIONAL_CHARSET = "utf8mb4"
_NATIONAL_VARCHAR_MAX = type_capabilities("mariadb", charset=_NATIONAL_CHARSET).varchar_max
#: Entero por bytes del origen. El de 1 byte es el ``TINYINT`` sin signo de SQL Server: v1 lo lleva a ``SMALLINT``.
_INTEGER = {1: "SMALLINT", 2: "SMALLINT", 3: "INT", 4: "INT", 8: "BIGINT"}
#: Tipos que v1 resuelve por nombre aunque el ``CanonicalType`` sea otro: (familia, tipo origen) → tipo destino.
_BY_NAME: dict[tuple[str, str], str] = {
    # Oracle: INTEGER/INT/SMALLINT son NUMBER(38) para el lector; v1 usa el nombre (SOURCE_DISTINCTIONS).
    ("oracle", "INTEGER"): "INT",
    ("oracle", "INT"): "INT",
    ("oracle", "SMALLINT"): "SMALLINT",
    # BFILE es un localizador de fichero: v1 guarda la ruta como texto.
    ("oracle", "BFILE"): "VARCHAR(512)",
    # MariaDB/MySQL no tiene fecha con zona: el texto ISO 8601 con su desplazamiento.
    ("sqlserver", "DATETIMEOFFSET"): "VARCHAR(35)",
    # OID de PostgreSQL: entero de 4 bytes sin signo, que MariaDB/MySQL tienen.
    ("postgresql", "OID"): "INT UNSIGNED",
    # Red y geometría de PostgreSQL: texto con la longitud de su representación o la geometría que se le parece.
    ("postgresql", "INET"): "VARCHAR(45)",
    ("postgresql", "CIDR"): "VARCHAR(45)",
    ("postgresql", "MACADDR"): "VARCHAR(17)",
    ("postgresql", "MACADDR8"): "VARCHAR(23)",
    ("postgresql", "POINT"): "POINT",
    ("postgresql", "BOX"): "POLYGON",
    ("postgresql", "PATH"): "LINESTRING",
    ("postgresql", "POLYGON"): "POLYGON",
    **{("postgresql", name): "VARCHAR(100)" for name in ("LINE", "LSEG", "CIRCLE")},
}
_FIXED: dict[TypeKind, str] = {
    TypeKind.BOOLEAN: "TINYINT(1)",
    TypeKind.DATE: "DATE",
    TypeKind.INTERVAL_YEAR_MONTH: "VARCHAR(30)",
    TypeKind.INTERVAL_DAY_SECOND: "BIGINT",
    TypeKind.INTERVAL: "VARCHAR(30)",
    TypeKind.UUID: "CHAR(36)",
    TypeKind.JSON: _LONGTEXT,
    TypeKind.XML: _LONGTEXT,
    TypeKind.SPATIAL: "GEOMETRY",
}


@dataclass
class _Decision:
    """Tipo destino con los avisos que lo explican (longitud que no cabe, ``NUMERIC`` sin precisión)."""

    target: str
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
    """Tipo MariaDB/MySQL de ``column`` (leída como ``canonical``), con su comentario y sus avisos.

    Args:
        canonical: Lo que es el tipo origen (lector de R-2).
        column: Columna del IR del origen (nombre, tipo origen y avisos que ya trae).
        caps: Capacidades de MariaDB o MySQL (``varchar_max`` según ``options.charset``).
        options: Opciones del planificador (``number_fallback``, ``numeric_fallback``, ``charset``,
            ``int_display_width``).
        source_engine: Motor origen: Oracle, SQL Server o PostgreSQL.
        table: Tabla origen, para los avisos.
    """
    family = source_family(source_engine)
    base = source_base(family, column.source_type)
    message = MESSAGES.get((family, base))
    if message is None:
        return unknown(family, column, table, _LONGTEXT)
    if canonical.kind is TypeKind.ROWID:
        return omitted(message, column, table)
    if family == "oracle" and base == "NUMBER":
        return _oracle_number(canonical, column, caps, options, table)
    named = _BY_NAME.get((family, base))
    decision = _Decision(named) if named else _by_kind(canonical, column, caps, options, family, table)
    if family == "oracle":
        decision.target = _with_int_width(decision.target, options)
    return with_message(message, column, table, decision.target, decision.warnings)


def _by_kind(
    canonical: CanonicalType,
    column: CanonicalColumn,
    caps: TypeCapabilities,
    options: WriterOptions,
    family: str,
    table: str,
) -> _Decision:
    kind = canonical.kind
    if kind is TypeKind.INTEGER:
        return _Decision(_INTEGER[canonical.byte_size or 4])
    if kind is TypeKind.DECIMAL:
        return _decimal(canonical, column, caps, options, family, table)
    if kind is TypeKind.MONEY:  # MONEY de SQL Server y PostgreSQL; SMALLMONEY trae (10,4)
        scale = 4 if canonical.scale is None else canonical.scale
        return _Decision(f"DECIMAL({canonical.precision or 19},{scale})")
    if kind is TypeKind.FLOAT:
        return _Decision("FLOAT" if canonical.byte_size == 4 else "DOUBLE")
    if kind is TypeKind.TEXT:
        return _text(canonical, column, caps, options, family, table)
    if kind is TypeKind.BINARY:
        return _binary(canonical, column, caps, table)
    if kind is TypeKind.BITS:
        return _bits(canonical, column, caps, options, table)
    if kind is TypeKind.DATETIME:
        return _Decision(_datetime(canonical, caps))
    if kind is TypeKind.TIME:
        if canonical.time_zone == "offset":
            return _Decision("VARCHAR(21)")  # TIME WITH TIME ZONE de PostgreSQL: MariaDB/MySQL no tiene hora con zona
        return _Decision("TIME(6)" if family == "postgresql" else "TIME")
    return _Decision(_FIXED.get(kind, _LONGTEXT))


def _text(
    canonical: CanonicalType,
    column: CanonicalColumn,
    caps: TypeCapabilities,
    options: WriterOptions,
    family: str,
    table: str,
) -> _Decision:
    """Texto con el charset del planificador; el nacional de Oracle (``NVARCHAR2``, ``NCHAR``, ``NCLOB``), en utf8mb4.

    ``CHARACTER SET`` va en el tipo solo si el charset de la columna no es el de la tabla (un nacional con un ``charset``
    del planificador que no es utf8mb4): uno explícito sin ``COLLATE`` toma la collation por defecto del servidor, no la
    de la tabla. El ``NVARCHAR`` de SQL Server usa el charset del planificador, como en v1.
    """
    national = family == "oracle" and canonical.national
    charset = _NATIONAL_CHARSET if national else options.charset
    suffix = "" if charset.lower() == options.charset.lower() else f" CHARACTER SET {charset}"
    if canonical.unlimited:
        return _Decision(f"{_LONGTEXT}{suffix}")
    # Sin longitud: 255 desde Oracle y en el texto variable; 1 en el fijo de SQL Server y PostgreSQL.
    length = canonical.length or (1 if canonical.fixed and family != "oracle" else 255)
    limit = _NATIONAL_VARCHAR_MAX if national else caps.varchar_max
    assert limit is not None and caps.char_max is not None  # MariaDB/MySQL siempre tiene límite
    warnings: list[MigrationWarning] = []
    target = _text_type(length, canonical.fixed, charset, limit, caps.char_max, table, column, warnings)
    return _Decision(f"{target}{suffix}", warnings)


def _text_type(
    length: int,
    fixed: bool,
    charset: str,
    limit: int,
    char_max: int,
    table: str,
    column: CanonicalColumn,
    warnings: list[MigrationWarning],
) -> str:
    """``CHAR(n)``/``VARCHAR(n)``, o el tipo que cabe (``VARCHAR(n)``, ``LONGTEXT``) con aviso en ``warnings``."""
    if fixed and length <= char_max:
        return f"CHAR({length})"
    if not fixed and length <= limit:
        return f"VARCHAR({length})"
    target = f"VARCHAR({length})" if length <= limit else _LONGTEXT
    kind = "CHAR" if fixed else "VARCHAR"
    limit_text = f"{char_max}" if fixed and length <= limit else f"{limit} en {charset}"
    message = f"{kind}({length}) supera el máximo de MariaDB/MySQL ({limit_text}); mapeado a {target}"
    warnings.append(type_warning(table, column, target, message, "WARNING"))
    return target


def _binary(canonical: CanonicalType, column: CanonicalColumn, caps: TypeCapabilities, table: str) -> _Decision:
    if canonical.unlimited:
        return _Decision(_LONGBLOB)
    limit, fixed_max = caps.varbinary_max, caps.char_max
    assert limit is not None and fixed_max is not None
    fixed = canonical.fixed
    length = canonical.length or (1 if fixed else 255)
    if fixed and length <= fixed_max:
        return _Decision(f"BINARY({length})")
    if not fixed and length <= limit:
        return _Decision(f"VARBINARY({length})")
    target = f"VARBINARY({length})" if length <= limit else _LONGBLOB
    kind = "BINARY" if fixed else "VARBINARY"
    message = f"{kind}({length}) supera el máximo de MariaDB/MySQL; mapeado a {target}"
    return _Decision(target, [type_warning(table, column, target, message, "WARNING")])


def _bits(
    canonical: CanonicalType, column: CanonicalColumn, caps: TypeCapabilities, options: WriterOptions, table: str
) -> _Decision:
    """``BIT(n)`` nativo hasta 64; por encima, y ``BIT VARYING(n)``, la cadena de bits como texto (D-5, 9.3.0)."""
    if canonical.unlimited:
        return _Decision(_LONGTEXT)
    bits = canonical.length or 1
    assert caps.bit_max is not None and caps.varchar_max is not None and caps.char_max is not None
    if not canonical.fixed:
        warnings: list[MigrationWarning] = []
        target = _text_type(bits, False, options.charset, caps.varchar_max, caps.char_max, table, column, warnings)
        return _Decision(target, warnings)
    if bits <= caps.bit_max:
        return _Decision(f"BIT({bits})")
    # MariaDB/MySQL rechazan BIT(n > 64) (error 1439): la cadena de bits como texto, como hacia Oracle (C-19 de R-0)
    target = _text_type(bits, True, options.charset, caps.varchar_max, caps.char_max, table, column, [])
    message = (
        f"BIT({bits}) supera el máximo de MariaDB/MySQL (BIT({caps.bit_max})); mapeado a {target} "
        "con la cadena de bits ('0101…')"
    )
    return _Decision(target, [type_warning(table, column, target, message, "WARNING", source_type=f"BIT({bits})")])


def _decimal(
    canonical: CanonicalType,
    column: CanonicalColumn,
    caps: TypeCapabilities,
    options: WriterOptions,
    family: str,
    table: str,
) -> _Decision:
    precision, scale = canonical.precision, canonical.scale
    if family == "postgresql":
        if precision is None:
            # NUMERIC sin precisión: numeric_fallback del planificador (9.1.0), con aviso (C-4a de R-0, 9.3.0). Sin
            # él (transformer usado sin planificador, R-5 de TY-11), la escala de la columna o 10, como hasta 9.3.0
            target = options.numeric_fallback or f"DECIMAL(38,{10 if column.scale is None else column.scale})"
            warning = numeric_without_precision(table, column, target)
            return _Decision(target, [warning] if warning else [])
        scale = 10 if scale is None else scale
    # Desde Oracle y SQL Server, DECIMAL y NUMERIC van a DECIMAL (18,0 si el IR no los trae).
    target, warning = fit_decimal("DECIMAL", precision or 18, scale or 0, caps, table, column)
    return _Decision(target, [warning] if warning else [])


def _datetime(canonical: CanonicalType, caps: TypeCapabilities) -> str:
    """Fecha y hora; con zona, ``DATETIME(6)`` (la zona se pierde). La precisión fina la pone ``_apply_fractions``."""
    if canonical.time_zone != "none":
        return "DATETIME(6)"
    precision = caps.max_fsp if canonical.fsp is None else min(canonical.fsp, caps.max_fsp)
    return f"DATETIME({precision})" if precision > 0 else "DATETIME"  # la precisión por defecto es 0


def _with_int_width(target: str, options: WriterOptions) -> str:
    """``INT`` con el display width del planificador (solo desde Oracle, como v1)."""
    return f"INT({options.int_display_width})" if target == "INT" and options.int_display_width > 0 else target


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
        target = "DECIMAL(38,0)"
    elif precision is None:
        target, comment = fallback, f"-- AVISO: NUMBER sin precisión → {fallback} (pérdida de exactitud posible)"
    elif scale is not None and scale > 0:
        target, warning = fit_decimal("DECIMAL", precision, scale, caps, table, column)
        warnings += [warning] if warning else []
    else:
        digits = precision - (scale or 0)  # NUMBER(4,-2) llega a 999900
        target = next(
            (t for limit, t in ((2, "TINYINT"), (4, "SMALLINT"), (9, "INT"), (18, "BIGINT")) if digits <= limit), ""
        )
        if not target:
            target, warning = fit_decimal("DECIMAL", precision, scale or 0, caps, table, column)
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
    return ColumnType(target_type=_with_int_width(target, options), ddl_comment=comment, warnings=tuple(warnings))


__all__: list[str] = ["write"]
