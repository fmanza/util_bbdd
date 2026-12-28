"""Escritor de tipos hacia Oracle: ``CanonicalType`` → tipo de la columna destino (R-3d de TY-11).

Sustituye la decisión de tipo de los transformers MariaDB/MySQL, SQL Server y PostgreSQL → Oracle, de sus mapas
``type_map_*_to_oracle`` y de ``OracleTextMixin`` (v1), con el mismo resultado. El tipo sale del ``CanonicalType`` y
de los límites de ``TypeCapabilities``, que dependen de ``oracle_max_string_size`` (``VARCHAR2`` 4000 o 32767,
``NVARCHAR2`` la mitad, ``RAW`` 2000 o 32767; ``CHAR`` 2000 y ``NCHAR`` 1000 siempre) y de
``oracle_length_semantics`` (``VARCHAR2(n CHAR)`` o ``VARCHAR2(n)``). Por encima del límite, el tipo que cabe con
comentario y aviso ``ORACLE_LENGTH_EXCEEDED``, que propone el tipo que tendría con ``MAX_STRING_SIZE=EXTENDED``. El
nombre del tipo origen solo da los textos (:mod:`._messages_oracle`) y resuelve lo que el ``CanonicalType`` no
distingue a propósito (``_BY_NAME`` y las ramas marcadas).

Las fracciones de segundo del origen las ajusta después el transformer (``_apply_fractions``), como en v1.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from ...ir.models import CanonicalColumn, MigrationWarning, WarningCode, WarningSeverity
from ..canonical import CanonicalType, TypeKind
from ..capabilities import TypeCapabilities
from ._common import (
    fit_decimal,
    numeric_without_precision,
    source_base,
    source_family,
    type_warning,
    unknown,
    values_length,
    with_length,
    with_message,
)
from ._messages_oracle import MESSAGES
from ._options import WriterOptions
from ._result import ColumnType

#: Bytes de ``VARCHAR2`` con ``MAX_STRING_SIZE=STANDARD``: solo entonces hay tipo que proponer con ``EXTENDED``.
_STANDARD_BYTES = 4000
#: Bytes de ``VARCHAR2``, ``NVARCHAR2`` y ``RAW`` con ``MAX_STRING_SIZE=EXTENDED``.
_EXTENDED_BYTES = 32767
#: Bytes de un carácter nacional (``AL16UTF16``) y máximos de uno en ``AL32UTF8``.
_NATIONAL_BYTES_PER_CHAR = 2
_MAX_BYTES_PER_CHAR = 4
#: Entero por bytes del origen, con dígitos para todo su rango con signo.
_INTEGER = {1: "NUMBER(3,0)", 2: "NUMBER(5,0)", 3: "NUMBER(7,0)", 4: "NUMBER(10,0)", 8: "NUMBER(19,0)"}
#: Entero sin signo de MariaDB/MySQL que no cabe en los dígitos del de con signo (TY-05, 9.1.0).
_UNSIGNED_WIDER = {3: "NUMBER(8,0)", 8: "NUMBER(20,0)"}
#: Tipos que v1 resuelve por nombre aunque el ``CanonicalType`` sea otro: (familia, tipo origen) → tipo destino.
_BY_NAME: dict[tuple[str, str], str] = {
    # BLOB y MEDIUMBLOB tienen máximo, pero no caben en RAW ni con EXTENDED (32767): BLOB sin aviso de longitud.
    # TINYBLOB (255) cabe y va por su tipo a RAW(255) (corrección F-2, 9.3.0).
    ("mariadb", "BLOB"): "BLOB",
    ("mariadb", "MEDIUMBLOB"): "BLOB",
    # SMALLDATETIME es DATE (al minuto) aunque traiga fracciones 0, como un DATETIME2(0), que va a TIMESTAMP(0).
    ("sqlserver", "SMALLDATETIME"): "DATE",
    # Red y geometría de PostgreSQL: texto con la longitud de su representación (SOURCE_DISTINCTIONS).
    ("postgresql", "INET"): "VARCHAR2(45)",
    ("postgresql", "CIDR"): "VARCHAR2(45)",
    ("postgresql", "MACADDR"): "VARCHAR2(17)",
    ("postgresql", "MACADDR8"): "VARCHAR2(23)",
    **{("postgresql", name): "VARCHAR2(100)" for name in ("POINT", "LINE", "LSEG", "BOX", "CIRCLE")},
    **{("postgresql", name): "VARCHAR2(200)" for name in ("PATH", "POLYGON")},
}
#: ``ENUM`` y ``SET`` van a ``VARCHAR2(255)``, o más si no caben, también sin valores (el lector no puede leerlos como ``ENUM``).
_TEXT_VALUES = frozenset({("mariadb", "ENUM"), ("mariadb", "SET")})
_FIXED: dict[TypeKind, str] = {
    TypeKind.BOOLEAN: "NUMBER(1,0)",
    TypeKind.DATE: "DATE",
    TypeKind.INTERVAL: "INTERVAL DAY TO SECOND",
    TypeKind.YEAR: "NUMBER(4,0)",
    TypeKind.UUID: "CHAR(36)",
    TypeKind.JSON: "CLOB",
    TypeKind.XML: "CLOB",
    TypeKind.SPATIAL: "CLOB",
}


@dataclass
class _Decision:
    """Tipo destino con el comentario y los avisos que lo explican (longitud que no cabe, ``NUMERIC`` sin precisión)."""

    target: str
    comment: str | None = None
    warnings: list[MigrationWarning] = field(default_factory=list)


@dataclass(frozen=True)
class _Limits:
    """Límites de texto y binario de Oracle según ``MAX_STRING_SIZE`` y la semántica de longitud."""

    varchar2: int
    nvarchar2: int
    char: int
    nchar: int
    raw: int
    byte_semantics: bool

    @classmethod
    def of(cls, caps: TypeCapabilities) -> _Limits:
        varchar2, nvarchar2, char = caps.varchar_max, caps.nvarchar_max, caps.char_max
        nchar, raw = caps.nchar_max, caps.varbinary_max
        # Oracle siempre tiene límite
        assert varchar2 is not None and nvarchar2 is not None and char is not None
        assert nchar is not None and raw is not None
        return cls(varchar2, nvarchar2, char, nchar, raw, caps.length_semantics == "BYTE")


def write(
    canonical: CanonicalType,
    column: CanonicalColumn,
    caps: TypeCapabilities,
    options: WriterOptions,
    *,
    source_engine: str,
    table: str,
) -> ColumnType:
    """Tipo Oracle de ``column`` (leída como ``canonical``), con su comentario y sus avisos.

    Args:
        canonical: Lo que es el tipo origen (lector de R-2).
        column: Columna del IR del origen (nombre, tipo origen y avisos que ya trae).
        caps: Capacidades de Oracle (``max_string_size`` y ``length_semantics`` del planificador).
        options: Opciones del planificador (``numeric_fallback``).
        source_engine: Motor origen: MariaDB, MySQL (textos de MariaDB), SQL Server o PostgreSQL.
        table: Tabla origen, para los avisos.
    """
    family = source_family(source_engine)
    base = source_base(family, column.source_type)
    message = MESSAGES.get((family, base))
    if message is None:
        return unknown(family, column, table, "CLOB")
    limits = _Limits.of(caps)
    named = _BY_NAME.get((family, base))
    if named:
        decision = _Decision(named)
    elif (family, base) in _TEXT_VALUES:
        length = values_length(column)
        message = with_length(message, length)
        if length > limits.varchar2:
            decision = _lob_overflow(
                f"{base}({length})", "CLOB", "VARCHAR2 Oracle", limits.varchar2, column, limits, table, length=length
            )
        else:
            decision = _varchar2(length, column, limits, table)
    else:
        decision = _by_kind(canonical, column, caps, limits, options, family, base, table)
    if named is None and family == "mariadb" and canonical.kind is TypeKind.INTEGER and canonical.unsigned:
        wider = _UNSIGNED_WIDER.get(canonical.byte_size or 0)
        if wider is not None:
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
    limits: _Limits,
    options: WriterOptions,
    family: str,
    base: str,
    table: str,
) -> _Decision:
    kind = canonical.kind
    if kind is TypeKind.INTEGER:
        return _Decision(_INTEGER[canonical.byte_size or 4])
    if kind is TypeKind.DECIMAL:
        return _decimal(canonical, column, caps, options, family, table)
    if kind is TypeKind.MONEY:  # MONEY de SQL Server y PostgreSQL; SMALLMONEY trae (10,4)
        scale = 4 if canonical.scale is None else canonical.scale
        return _Decision(f"NUMBER({canonical.precision or 19},{scale})")
    if kind is TypeKind.FLOAT:
        return _Decision("BINARY_FLOAT" if canonical.byte_size == 4 else "BINARY_DOUBLE")
    if kind is TypeKind.TEXT:
        return _text(canonical, column, limits, family, base, table)
    if kind is TypeKind.BINARY:
        return _binary(canonical, column, limits, table)
    if kind is TypeKind.BITS:
        return _bits(canonical, column, limits, family, table)
    if kind is TypeKind.DATETIME:
        return _Decision(_datetime(canonical, family))
    if kind is TypeKind.TIME:
        return _Decision("VARCHAR2(21)" if canonical.time_zone == "offset" else "VARCHAR2(15)")
    return _Decision(_FIXED.get(kind, "CLOB"))


def _text(
    canonical: CanonicalType, column: CanonicalColumn, limits: _Limits, family: str, base: str, table: str
) -> _Decision:
    national = canonical.national
    lob = "NCLOB" if national else "CLOB"
    if canonical.unlimited:
        return _Decision(lob)
    if canonical.length_unit == "BYTE":
        # Familia TEXT de MariaDB/MySQL (máximo en bytes): TINYTEXT cabe en VARCHAR2(255); el resto, CLOB.
        return _varchar2(255, column, limits, table) if (canonical.length or 0) <= 255 else _Decision("CLOB")
    if canonical.fixed:
        length = canonical.length or 1
        if family == "mariadb":
            return _Decision(f"CHAR({length})")  # CHAR de MariaDB/MySQL: hasta 255, siempre cabe
        return _fixed_char(length, f"{base}({length})", column, limits, table, national=national)
    length = canonical.length or 255
    if length > limits.varchar2:
        # Hasta 9.2.x el NVARCHAR de SQL Server por encima del límite iba a CLOB (C-17 de R-0, 9.3.0)
        what = "VARCHAR2 Oracle" if family == "mariadb" else "Oracle"
        return _lob_overflow(f"{base}({length})", lob, what, limits.varchar2, column, limits, table, length=length)
    if national:
        return _nvarchar2(length, f"{base}({length})", column, limits, table)
    return _varchar2(length, column, limits, table)


def _varchar2(length: int, column: CanonicalColumn, limits: _Limits, table: str) -> _Decision:
    """``VARCHAR2(n CHAR)`` (aviso ``INFO`` si ``n`` caracteres pueden superar el límite en bytes) o ``VARCHAR2(n)``.

    Con semántica ``BYTE``, ``VARCHAR2(n)`` sin aviso, como antes de TY-04 (9.1.0).
    """
    if limits.byte_semantics:
        return _Decision(f"VARCHAR2({length})")
    target = f"VARCHAR2({length} CHAR)"
    if length * _MAX_BYTES_PER_CHAR <= limits.varchar2:
        return _Decision(target)
    size = "STANDARD" if limits.varchar2 <= _STANDARD_BYTES else "EXTENDED"
    message = (
        f"{target}: con MAX_STRING_SIZE={size} un valor no puede pasar de {limits.varchar2} bytes; con texto "
        f"multibyte caben menos de {length} caracteres"
    )
    return _Decision(target, warnings=[_length_warning(table, column, column.source_type, target, message, "INFO")])


def _nvarchar2(length: int, source: str, column: CanonicalColumn, limits: _Limits, table: str) -> _Decision:
    """``NVARCHAR2(n)`` o, por encima de su límite en caracteres (2000 o 16383), ``NCLOB`` con aviso."""
    if length <= limits.nvarchar2:
        return _Decision(f"NVARCHAR2({length})")
    reason = f"supera el límite de NVARCHAR2 en Oracle ({limits.nvarchar2})"
    return _overflow(source, "NCLOB", reason, column, limits, table, kind="national", length=length)


def _fixed_char(
    length: int, source: str, column: CanonicalColumn, limits: _Limits, table: str, *, national: bool
) -> _Decision:
    """``CHAR(n)``/``NCHAR(n)`` o, por encima de su límite (2000 bytes), el tipo variable que cabe, con aviso."""
    limit = limits.nchar if national else limits.char
    name = "NCHAR" if national else "CHAR"
    if length <= limit:
        return _Decision(f"{name}({length})")
    reason = f"supera el límite de {name} en Oracle ({limit}); sin relleno con espacios"
    if national:
        target = f"NVARCHAR2({length})" if length <= limits.nvarchar2 else "NCLOB"
    elif length <= limits.varchar2:
        target = f"VARCHAR2({length})" if limits.byte_semantics else f"VARCHAR2({length} CHAR)"
    else:
        target = "CLOB"
    return _overflow(
        source, target, reason, column, limits, table, kind="national" if national else "text", length=length
    )


def _binary(canonical: CanonicalType, column: CanonicalColumn, limits: _Limits, table: str) -> _Decision:
    if canonical.unlimited:
        return _Decision("BLOB")
    if canonical.fixed:
        # BINARY(n > 2000) de SQL Server daba RAW(n), que Oracle rechaza con STANDARD (9.2.0)
        length = canonical.length or 1
        if length <= limits.raw:
            return _Decision(f"RAW({length})")
        reason = f"supera el límite de RAW en Oracle ({limits.raw})"
        return _overflow(f"BINARY({length})", "BLOB", reason, column, limits, table, kind="binary", length=length)
    length = canonical.length or 255
    if length > limits.raw:
        return _lob_overflow(
            f"VARBINARY({length})", "BLOB", "RAW Oracle", limits.raw, column, limits, table, length=length
        )
    return _Decision(f"RAW({length})")


def _bits(canonical: CanonicalType, column: CanonicalColumn, limits: _Limits, family: str, table: str) -> _Decision:
    """``BIT(1)`` de MariaDB a número; el resto de cadenas de bits, a texto ``'0'``/``'1'`` (D-5, 9.3.0)."""
    if canonical.unlimited:
        return _Decision("CLOB")
    bits = canonical.length or 1
    if family == "mariadb" and bits == 1:
        return _Decision("NUMBER(1,0)")
    if canonical.fixed:
        return _fixed_char(bits, f"BIT({bits})", column, limits, table, national=False)
    if bits > limits.varchar2:
        reason = f"supera límite Oracle ({limits.varchar2})"
        return _overflow(f"BIT VARYING({bits})", "CLOB", reason, column, limits, table, kind="bits", length=bits)
    return _Decision(f"VARCHAR2({bits})")  # cadena de '0' y '1': un byte por bit con cualquier semántica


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
            target = options.numeric_fallback or f"NUMBER(38,{10 if column.scale is None else column.scale})"
            warning = numeric_without_precision(table, column, target)
            return _Decision(target, warnings=[warning] if warning else [])
        scale = 10 if scale is None else scale
    target, over = fit_decimal("NUMBER", precision or 18, scale or 0, caps, table, column)
    return _Decision(target, warnings=[over] if over else [])


def _datetime(canonical: CanonicalType, family: str) -> str:
    """Fecha y hora; la precisión que no da el tipo la pone después ``_apply_fractions``."""
    zone, fsp = canonical.time_zone, canonical.fsp
    if zone == "offset" or (zone == "local" and family == "postgresql"):
        return "TIMESTAMP WITH TIME ZONE"
    if family == "mariadb":
        if zone == "local":
            return "TIMESTAMP"  # TIMESTAMP de MariaDB/MySQL (en UTC): sin zona en v1
        # DATE de Oracle no guarda fracciones: DATETIME con fracciones va a TIMESTAMP(n) (6.0.0)
        return f"TIMESTAMP({fsp})" if fsp else "DATE"
    # DATETIME de SQL Server (fracciones 3 por el tipo), DATETIME2 y TIMESTAMP de PostgreSQL (C-7 de R-0, 9.3.0)
    return "TIMESTAMP" if fsp is None else f"TIMESTAMP({fsp})"


def _length_warning(
    table: str,
    column: CanonicalColumn,
    source: str,
    target: str,
    message: str,
    severity: WarningSeverity,
    *,
    code: WarningCode | None = None,
    proposals: tuple[str, ...] = (),
) -> MigrationWarning:
    """Aviso ``TYPE`` con el nombre original de la columna, como los de longitud de v1 hacia Oracle."""
    return MigrationWarning(
        table=table,
        column=column.original_name,
        category="TYPE",
        source_type=source,
        target_type=target,
        code=code,
        message=message,
        severity=severity,
        proposals=proposals,
    )


def _extended_proposals(kind: str, length: int, emitted: str, limits: _Limits) -> tuple[str, ...]:
    """Tipo que tendría la columna con ``oracle_max_string_size=32767``, si el plan usa 4000 y cabe (9.2.0)."""
    if limits.varchar2 != _STANDARD_BYTES:
        return ()
    if kind == "national":
        limit, target = _EXTENDED_BYTES // _NATIONAL_BYTES_PER_CHAR, f"NVARCHAR2({length})"
    elif kind == "binary":
        limit, target = _EXTENDED_BYTES, f"RAW({length})"
    elif kind == "bits" or limits.byte_semantics:
        limit, target = _EXTENDED_BYTES, f"VARCHAR2({length})"
    else:
        limit, target = _EXTENDED_BYTES, f"VARCHAR2({length} CHAR)"
    return (target,) if length <= limit and target != emitted else ()


def _overflow(
    source: str,
    target: str,
    reason: str,
    column: CanonicalColumn,
    limits: _Limits,
    table: str,
    *,
    kind: str,
    length: int,
) -> _Decision:
    """``target`` con el comentario y el aviso ``ORACLE_LENGTH_EXCEEDED`` de un tipo que no cabe en Oracle."""
    warning = _length_warning(
        table,
        column,
        source,
        target,
        f"{source} {reason}; mapeado a {target}",
        "WARNING",
        code="ORACLE_LENGTH_EXCEEDED",
        proposals=_extended_proposals(kind, length, target, limits),
    )
    return _Decision(target, f"-- AVISO: {source} → {target} ({reason})", [warning])


def _lob_overflow(
    source: str,
    lob: str,
    what: str,
    limit: int,
    column: CanonicalColumn,
    limits: _Limits,
    table: str,
    *,
    length: int,
) -> _Decision:
    """Texto o binario variable que no cabe: ``CLOB``/``NCLOB``/``BLOB``, con los textos de v1 («supera límite …»)."""
    kind = "binary" if lob == "BLOB" else "national" if lob == "NCLOB" else "text"
    warning = _length_warning(
        table,
        column,
        source,
        lob,
        f"{source} supera límite {what} ({limit}); mapeado a {lob}",
        "WARNING",
        code="ORACLE_LENGTH_EXCEEDED",
        proposals=_extended_proposals(kind, length, lob, limits),
    )
    return _Decision(lob, f"-- AVISO: {source} → {lob} (supera límite {what} {limit})", [warning])


__all__: list[str] = ["write"]
