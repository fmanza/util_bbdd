"""Lector de Oracle: columna del IR → ``CanonicalType`` (R-2 de TY-11).

``source_type`` lleva los parámetros dentro en las fechas y los intervalos (``TIMESTAMP(6) WITH TIME ZONE``,
``INTERVAL DAY(2) TO SECOND(6)``) y no los lleva en el resto (``VARCHAR2`` con ``char_length``). La semántica
``CHAR``/``BYTE`` de ``VARCHAR2`` y ``CHAR`` no llega al IR: quedan sin unidad (D-1); los nacionales cuentan siempre
caracteres. Las fracciones y precisiones que el IR no trae quedan sin declarar. ``NUMBER`` es decimal aunque no tenga escala, y ``FLOAT(p)``, coma flotante de 8 bytes (D-4). ``DATE``
tiene hora.
"""

from __future__ import annotations

import re

from collections.abc import Callable

from ...ir.models import CanonicalColumn
from ..canonical import CanonicalType, TypeKind
from ._common import binary, decimal, fsp, make, positive, text

_Rule = Callable[[CanonicalColumn], CanonicalType]
_TIMESTAMP = re.compile(r"TIMESTAMP(?:\((?P<fsp>\d+)\))?(?P<zone> WITH (?:LOCAL )?TIME ZONE)?")
_DAY_SECOND = re.compile(r"INTERVAL DAY(?:\((?P<p>\d+)\))? TO SECOND(?:\((?P<s>\d+)\))?")
_YEAR_MONTH = re.compile(r"INTERVAL YEAR(?:\((?P<p>\d+)\))? TO MONTH")


def _number(column: CanonicalColumn) -> CanonicalType:
    """``NUMBER``/``DECIMAL``. Una escala negativa añade cifras enteras (M-12, 9.7.0): ``NUMBER(4,-2)`` llega a 999900."""
    precision, scale = positive(column.precision), column.scale
    if precision is None or scale is None or scale >= 0:
        return decimal(column)
    return make(TypeKind.DECIMAL, column, precision=precision - scale, scale=0)


#: Sin valores por defecto: lo que no declaran ``source_type`` ni el IR queda sin declarar (el extractor ya rellena las
#: fracciones por defecto de Oracle en ``fractional_precision``).

_RULES: dict[str, _Rule] = {
    "NUMBER": _number,
    "INTEGER": lambda c: make(TypeKind.DECIMAL, c, precision=38, scale=0),
    # Alias ANSI (R-3a): Oracle los guarda como NUMBER(38), NUMBER(p,s), FLOAT(63) y FLOAT(126); el catálogo da NUMBER y
    # FLOAT, pero v1 los conoce por nombre.
    "INT": lambda c: make(TypeKind.DECIMAL, c, precision=38, scale=0),
    "SMALLINT": lambda c: make(TypeKind.DECIMAL, c, precision=38, scale=0),
    "NUMERIC": _number,
    "DECIMAL": _number,
    "REAL": lambda c: make(TypeKind.FLOAT, c, byte_size=8, precision=63),
    "DOUBLE PRECISION": lambda c: make(TypeKind.FLOAT, c, byte_size=8, precision=126),
    "FLOAT": lambda c: make(TypeKind.FLOAT, c, byte_size=8, precision=positive(c.precision)),
    "BINARY_FLOAT": lambda c: make(TypeKind.FLOAT, c, byte_size=4),
    "BINARY_DOUBLE": lambda c: make(TypeKind.FLOAT, c, byte_size=8),
    "VARCHAR2": lambda c: text(c, unit=None),
    "VARCHAR": lambda c: text(c, unit=None),
    "CHAR": lambda c: text(c, unit=None, fixed=True),
    "NVARCHAR2": lambda c: text(c, unit="CHAR", national=True),
    "NCHAR": lambda c: text(c, unit="CHAR", national=True, fixed=True),
    "CLOB": lambda c: text(c, unit=None, unlimited=True),
    "LONG": lambda c: text(c, unit=None, unlimited=True),
    "NCLOB": lambda c: text(c, unit=None, national=True, unlimited=True),
    "RAW": binary,
    "BLOB": lambda c: binary(c, unlimited=True),
    "LONG RAW": lambda c: binary(c, unlimited=True),
    "BFILE": lambda c: binary(c, unlimited=True),
    "DATE": lambda c: make(TypeKind.DATETIME, c, fsp=0, time_zone="none"),
    "ROWID": lambda c: make(TypeKind.ROWID, c),
    "UROWID": lambda c: make(TypeKind.ROWID, c),
    "XMLTYPE": lambda c: make(TypeKind.XML, c),
    "JSON": lambda c: make(TypeKind.JSON, c),
    "BOOLEAN": lambda c: make(TypeKind.BOOLEAN, c),
    "SDO_GEOMETRY": lambda c: make(TypeKind.SPATIAL, c),
}


def _parametrized(column: CanonicalColumn) -> CanonicalType | None:
    """Fechas e intervalos con los parámetros dentro de ``source_type``; ``None`` si no es uno de ellos."""
    name = " ".join(column.source_type.upper().split())
    if match := _TIMESTAMP.fullmatch(name):
        zone = "none" if not match["zone"] else ("local" if "LOCAL" in match["zone"] else "offset")
        # La fracción es la de fractional_precision, que el extractor rellena siempre. Sin ella (IR construido a mano), la
        # de ``scale``, donde la guarda el catálogo de Oracle (DATA_SCALE), y si tampoco, sin declarar: como v1, que no
        # leía la ``(n)`` de ``source_type`` (R-5 de TY-11: los transformers sin planificador dan lo mismo que en 9.3.0)
        fraction = fsp(column.fractional_precision, fsp(column.scale, None))
        return make(TypeKind.DATETIME, column, fsp=fraction, time_zone=zone)
    if match := _DAY_SECOND.fullmatch(name):
        leading = positive(column.precision) or (int(match["p"]) if match["p"] else None)
        seconds = fsp(column.scale, fsp(int(match["s"]), None) if match["s"] else None)
        return make(TypeKind.INTERVAL_DAY_SECOND, column, precision=positive(leading), fsp=seconds)
    if match := _YEAR_MONTH.fullmatch(name):
        leading = positive(column.precision) or (int(match["p"]) if match["p"] else None)
        return make(TypeKind.INTERVAL_YEAR_MONTH, column, precision=positive(leading))
    return None


def read(base: str, column: CanonicalColumn) -> CanonicalType:
    """``CanonicalType`` de ``column`` (``base``: tipo base en mayúsculas); ``UNKNOWN`` si no se reconoce."""
    parametrized = _parametrized(column)
    if parametrized is not None:
        return parametrized
    rule = _RULES.get(base)
    return rule(column) if rule is not None else make(TypeKind.UNKNOWN, column)


__all__: list[str] = ["read"]
