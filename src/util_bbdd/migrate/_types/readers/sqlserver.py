"""Lector de SQL Server: columna del IR → ``CanonicalType`` (R-2 de TY-11).

``(MAX)`` llega como ``char_length=-1``. La longitud de ``VARCHAR``/``CHAR`` es en bytes del código de página, que el IR
no trae: queda sin unidad (D-1). ``TIMESTAMP`` es ``ROWVERSION``, 8 bytes binarios (D-6).
"""

from __future__ import annotations

from collections.abc import Callable

from ...ir.models import CanonicalColumn
from ..canonical import CanonicalType, TypeKind
from ._common import binary, decimal, fsp, make, positive, text

_INTEGER_BYTES = {"SMALLINT": 2, "INT": 4, "INTEGER": 4, "BIGINT": 8}
#: Decimales de segundo fijos por el tipo (``DATETIME`` redondea a 1/300 s, ``SMALLDATETIME`` al minuto); el resto los
#: declara la columna y, si el IR no los trae, quedan sin declarar.
_FSP: dict[str, int | None] = {
    "DATETIME": 3,
    "DATETIME2": None,
    "SMALLDATETIME": 0,
    "DATETIMEOFFSET": None,
    "TIME": None,
}
_SPATIAL = frozenset({"GEOMETRY", "GEOGRAPHY"})

_Rule = Callable[[CanonicalColumn], CanonicalType]


def _integer(size: int) -> _Rule:
    return lambda c: make(TypeKind.INTEGER, c, byte_size=size)


def _float(column: CanonicalColumn) -> CanonicalType:
    precision = positive(column.precision)
    return make(TypeKind.FLOAT, column, byte_size=4 if precision is not None and precision <= 24 else 8)


def _datetime(base: str, time_zone: str) -> _Rule:
    def rule(column: CanonicalColumn) -> CanonicalType:
        kind = TypeKind.TIME if base == "TIME" else TypeKind.DATETIME
        return make(kind, column, fsp=fsp(column.fractional_precision, _FSP[base]), time_zone=time_zone)

    return rule


_RULES: dict[str, _Rule] = {
    "TINYINT": lambda c: make(TypeKind.INTEGER, c, byte_size=1, unsigned=True),
    **{name: _integer(size) for name, size in _INTEGER_BYTES.items()},
    "BIT": lambda c: make(TypeKind.BOOLEAN, c),
    "DECIMAL": decimal,
    "NUMERIC": decimal,
    "MONEY": lambda c: make(TypeKind.MONEY, c, precision=positive(c.precision), scale=c.scale),
    "SMALLMONEY": lambda c: make(TypeKind.MONEY, c, precision=positive(c.precision), scale=c.scale),
    "REAL": lambda c: make(TypeKind.FLOAT, c, byte_size=4),
    "FLOAT": _float,
    "CHAR": lambda c: text(c, unit=None, fixed=True),
    "VARCHAR": lambda c: text(c, unit=None),
    "NCHAR": lambda c: text(c, unit="CHAR", national=True, fixed=True),
    "NVARCHAR": lambda c: text(c, unit="CHAR", national=True),
    "TEXT": lambda c: text(c, unit=None, unlimited=True),
    "NTEXT": lambda c: text(c, unit=None, national=True, unlimited=True),
    "BINARY": lambda c: binary(c, fixed=True),
    "VARBINARY": binary,
    "IMAGE": lambda c: binary(c, unlimited=True),
    "TIMESTAMP": lambda c: binary(c, fixed=True, length=8),
    "ROWVERSION": lambda c: binary(c, fixed=True, length=8),
    "DATE": lambda c: make(TypeKind.DATE, c),
    "DATETIME": _datetime("DATETIME", "none"),
    "DATETIME2": _datetime("DATETIME2", "none"),
    "SMALLDATETIME": _datetime("SMALLDATETIME", "none"),
    "DATETIMEOFFSET": _datetime("DATETIMEOFFSET", "offset"),
    "TIME": _datetime("TIME", "none"),
    "UNIQUEIDENTIFIER": lambda c: make(TypeKind.UUID, c),
    "XML": lambda c: make(TypeKind.XML, c),
    "JSON": lambda c: make(TypeKind.JSON, c),
    **{name: (lambda c: make(TypeKind.SPATIAL, c)) for name in _SPATIAL},
}


def read(base: str, column: CanonicalColumn) -> CanonicalType:
    """``CanonicalType`` de ``column`` (``base``: tipo base en mayúsculas); ``UNKNOWN`` si no se reconoce."""
    rule = _RULES.get(base)
    return rule(column) if rule is not None else make(TypeKind.UNKNOWN, column)


__all__: list[str] = ["read"]
