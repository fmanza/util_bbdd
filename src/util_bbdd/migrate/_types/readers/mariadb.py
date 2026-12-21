"""Lector de MariaDB y MySQL: columna del IR → ``CanonicalType`` (R-2 de TY-11).

``BOOLEAN`` llega como ``TINYINT`` con ``display_width=1`` y se lee como entero (el destino decide); solo un ``BOOL`` o
``BOOLEAN`` por nombre es booleano. El ``JSON`` de MariaDB llega como ``LONGTEXT`` y se lee como texto ilimitado (D-2);
el de MySQL, como ``JSON``. ``TINYTEXT``, ``TEXT`` y ``MEDIUMTEXT`` (y sus ``BLOB``) conservan su máximo en bytes;
``LONGTEXT`` y ``LONGBLOB`` son ilimitados (D-5). ``BIT`` trae los bits en ``precision``.
"""

from __future__ import annotations

from collections.abc import Callable

from ...ir.models import CanonicalColumn
from ..canonical import CanonicalType, TypeKind
from ._common import binary, decimal, fsp, make, positive, text

_Rule = Callable[[CanonicalColumn], CanonicalType]
_INTEGER_BYTES = {
    "TINYINT": 1,
    "SMALLINT": 2,
    "MEDIUMINT": 3,
    "INT": 4,
    "INTEGER": 4,
    "BIGINT": 8,
}
#: Máximo en bytes de cada tipo de la familia ``TEXT``/``BLOB`` con límite.
_SIZED_BYTES = {
    "TINYTEXT": 255,
    "TEXT": 65535,
    "MEDIUMTEXT": 16777215,
    "TINYBLOB": 255,
    "BLOB": 65535,
    "MEDIUMBLOB": 16777215,
}
_SPATIAL = frozenset(
    {
        "GEOMETRY",
        "POINT",
        "LINESTRING",
        "POLYGON",
        "MULTIPOINT",
        "MULTILINESTRING",
        "MULTIPOLYGON",
        "GEOMETRYCOLLECTION",
    }
)


def _integer(size: int) -> _Rule:
    def rule(column: CanonicalColumn) -> CanonicalType:
        width = column.display_width
        return make(
            TypeKind.INTEGER,
            column,
            byte_size=size,
            unsigned=column.unsigned,
            display_width=width if isinstance(width, int) and width >= 0 else None,
        )

    return rule


def _float(size: int) -> _Rule:
    return lambda c: make(TypeKind.FLOAT, c, byte_size=size, unsigned=c.unsigned)


def _sized_text(base: str) -> _Rule:
    return lambda c: text(c, unit="BYTE", length=positive(c.char_length) or _SIZED_BYTES[base])


def _sized_blob(base: str) -> _Rule:
    return lambda c: binary(c, length=positive(c.char_length) or _SIZED_BYTES[base])


def _values(kind: TypeKind) -> _Rule:
    def rule(column: CanonicalColumn) -> CanonicalType:
        values = tuple(column.enum_values or ())
        return make(kind, column, values=values) if values else make(TypeKind.UNKNOWN, column)

    return rule


def _temporal(kind: TypeKind, time_zone: str) -> _Rule:
    return lambda c: make(kind, c, fsp=fsp(c.fractional_precision, None), time_zone=time_zone)


_RULES: dict[str, _Rule] = {
    **{name: _integer(size) for name, size in _INTEGER_BYTES.items()},
    # Solo si el nombre llega así (no del catálogo, que da TINYINT): v1 los trata como booleanos (R-3a).
    "BOOL": lambda c: make(TypeKind.BOOLEAN, c),
    "BOOLEAN": lambda c: make(TypeKind.BOOLEAN, c),
    **{name: (lambda c: decimal(c, unsigned=c.unsigned)) for name in ("DECIMAL", "NUMERIC", "DEC", "FIXED")},
    "FLOAT": _float(4),
    "DOUBLE": _float(8),
    "DOUBLE PRECISION": _float(8),
    "REAL": _float(8),
    "BIT": lambda c: make(TypeKind.BITS, c, length=positive(c.precision) or 1, fixed=True),
    "CHAR": lambda c: text(c, unit="CHAR", fixed=True),
    "VARCHAR": lambda c: text(c, unit="CHAR"),
    **{name: _sized_text(name) for name in ("TINYTEXT", "TEXT", "MEDIUMTEXT")},
    "LONGTEXT": lambda c: text(c, unit=None, unlimited=True),
    "BINARY": lambda c: binary(c, fixed=True),
    "VARBINARY": binary,
    **{name: _sized_blob(name) for name in ("TINYBLOB", "BLOB", "MEDIUMBLOB")},
    "LONGBLOB": lambda c: binary(c, unlimited=True),
    "ENUM": _values(TypeKind.ENUM),
    "SET": _values(TypeKind.SET),
    "DATE": lambda c: make(TypeKind.DATE, c),
    "DATETIME": _temporal(TypeKind.DATETIME, "none"),
    "TIMESTAMP": _temporal(TypeKind.DATETIME, "local"),
    "TIME": _temporal(TypeKind.TIME, "none"),
    "YEAR": lambda c: make(TypeKind.YEAR, c),
    "JSON": lambda c: make(TypeKind.JSON, c),
    "UUID": lambda c: make(TypeKind.UUID, c),
    "INET4": lambda c: make(TypeKind.NETWORK, c),
    "INET6": lambda c: make(TypeKind.NETWORK, c),
    **{name: (lambda c: make(TypeKind.SPATIAL, c)) for name in _SPATIAL},
}


def read(base: str, column: CanonicalColumn) -> CanonicalType:
    """``CanonicalType`` de ``column`` (``base``: tipo base en mayúsculas); ``UNKNOWN`` si no se reconoce."""
    rule = _RULES.get(base)
    return rule(column) if rule is not None else make(TypeKind.UNKNOWN, column)


__all__: list[str] = ["read"]
