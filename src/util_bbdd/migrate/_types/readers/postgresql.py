"""Lector de PostgreSQL: columna del IR → ``CanonicalType`` (R-2 de TY-11).

La ``precision`` de los enteros son bits (16/32/64) y no se usa. ``CHARACTER VARYING`` sin longitud es ilimitado.
``TIMESTAMP WITH TIME ZONE`` guarda un instante (``local``) y ``TIME WITH TIME ZONE`` el desfase (``offset``).
``INTERVAL`` es un intervalo general (D-3); ``ARRAY`` y ``USER-DEFINED`` son desconocidos (D-7).
"""

from __future__ import annotations

from collections.abc import Callable

from ...ir.models import CanonicalColumn
from ..canonical import CanonicalType, TypeKind
from ._common import binary, decimal, fsp, make, positive, text

_Rule = Callable[[CanonicalColumn], CanonicalType]
_INTEGER_BYTES = {"SMALLINT": 2, "INTEGER": 4, "BIGINT": 8}
_NETWORK = frozenset({"INET", "CIDR", "MACADDR", "MACADDR8"})
_SPATIAL = frozenset({"POINT", "LINE", "LSEG", "BOX", "PATH", "POLYGON", "CIRCLE"})


def _integer(size: int) -> _Rule:
    return lambda c: make(TypeKind.INTEGER, c, byte_size=size)


def _temporal(kind: TypeKind, time_zone: str) -> _Rule:
    return lambda c: make(kind, c, fsp=fsp(c.fractional_precision, None), time_zone=time_zone)


def _bits(fixed: bool) -> _Rule:
    def rule(column: CanonicalColumn) -> CanonicalType:
        length = positive(column.char_length)
        return make(TypeKind.BITS, column, length=length, fixed=fixed, unlimited=not fixed and length is None)

    return rule


_RULES: dict[str, _Rule] = {
    **{name: _integer(size) for name, size in _INTEGER_BYTES.items()},
    "OID": lambda c: make(TypeKind.INTEGER, c, byte_size=4, unsigned=True),
    "NUMERIC": decimal,
    "DECIMAL": decimal,
    "REAL": lambda c: make(TypeKind.FLOAT, c, byte_size=4),
    "DOUBLE PRECISION": lambda c: make(TypeKind.FLOAT, c, byte_size=8),
    "MONEY": lambda c: make(TypeKind.MONEY, c),
    "CHARACTER": lambda c: text(c, unit="CHAR", fixed=True),
    "CHARACTER VARYING": lambda c: text(c, unit="CHAR", unlimited=positive(c.char_length) is None),
    "TEXT": lambda c: text(c, unit=None, unlimited=True),
    "BYTEA": lambda c: binary(c, unlimited=True),
    "BIT": _bits(fixed=True),
    "BIT VARYING": _bits(fixed=False),
    "BOOLEAN": lambda c: make(TypeKind.BOOLEAN, c),
    "DATE": lambda c: make(TypeKind.DATE, c),
    "TIMESTAMP WITHOUT TIME ZONE": _temporal(TypeKind.DATETIME, "none"),
    "TIMESTAMP WITH TIME ZONE": _temporal(TypeKind.DATETIME, "local"),
    "TIME WITHOUT TIME ZONE": _temporal(TypeKind.TIME, "none"),
    "TIME WITH TIME ZONE": _temporal(TypeKind.TIME, "offset"),
    "INTERVAL": lambda c: make(TypeKind.INTERVAL, c, fsp=fsp(c.fractional_precision, None)),
    "UUID": lambda c: make(TypeKind.UUID, c),
    "JSON": lambda c: make(TypeKind.JSON, c),
    "JSONB": lambda c: make(TypeKind.JSON, c, binary_json=True),
    "XML": lambda c: make(TypeKind.XML, c),
    **{name: (lambda c: make(TypeKind.NETWORK, c)) for name in _NETWORK},
    **{name: (lambda c: make(TypeKind.SPATIAL, c)) for name in _SPATIAL},
}


def read(base: str, column: CanonicalColumn) -> CanonicalType:
    """``CanonicalType`` de ``column`` (``base``: tipo base en mayúsculas); ``UNKNOWN`` si no se reconoce."""
    rule = _RULES.get(base)
    return rule(column) if rule is not None else make(TypeKind.UNKNOWN, column)


__all__: list[str] = ["read"]
