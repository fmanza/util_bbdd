"""Piezas comunes de los lectores: tipo base y atributos del IR saneados (R-2 de TY-11).

Regla común: lo que el IR no trae no se inventa (las fracciones por defecto ya las rellena el extractor; si faltan,
quedan sin declarar). El IR lo rellenan los extractores contra catálogos reales; un valor fuera de rango (longitud 0, precisión negativa,
fracciones mayores que 9) no debe impedir leer la columna: se descarta y el ``CanonicalType`` queda sin ese atributo.
"""

from __future__ import annotations

from typing import Any

from ...ir.models import CanonicalColumn
from ..canonical import CanonicalType, LengthUnit, TypeKind

#: ``char_length`` con el que SQL Server marca ``(MAX)``.
MAX_LENGTH = -1
_MAX_FSP = 9


def base_type(source_type: str) -> str:
    """``"varchar(30)"`` → ``"VARCHAR"``; ``"int(10) unsigned"`` → ``"INT"``; espacios internos normalizados."""
    head = source_type.split("(", 1)[0]
    words = head.upper().split()
    if words and words[-1] in ("UNSIGNED", "SIGNED", "ZEROFILL"):
        words = words[:-1]
    return " ".join(words)


def positive(value: Any) -> int | None:
    """``value`` si es un entero positivo; ``None`` en otro caso (bool incluido)."""
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def integer(value: Any) -> int | None:
    """``value`` si es un entero (puede ser 0 o negativo, como la escala de ``NUMBER(5,-2)``)."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def fsp(value: Any, default: int | None) -> int | None:
    """Decimales de segundo de ``value`` (0 a 9) o ``default`` si no vale."""
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= _MAX_FSP else default


def make(kind: TypeKind, column: CanonicalColumn, **attrs: Any) -> CanonicalType:
    """``CanonicalType`` de ``column`` con ``source_type`` del IR."""
    return CanonicalType(kind, source_type=column.source_type, **attrs)


def text(
    column: CanonicalColumn,
    *,
    unit: LengthUnit | None,
    national: bool = False,
    fixed: bool = False,
    unlimited: bool = False,
    length: int | None = None,
) -> CanonicalType:
    """Texto: ``unlimited`` (o ``(MAX)``) sin longitud; si no, la de ``length`` o ``char_length``."""
    size = positive(length if length is not None else column.char_length)
    if unlimited or (column.char_length == MAX_LENGTH and not fixed):
        return make(TypeKind.TEXT, column, unlimited=True, national=national)
    return make(TypeKind.TEXT, column, length=size, length_unit=unit if size else None, national=national, fixed=fixed)


def binary(
    column: CanonicalColumn, *, fixed: bool = False, unlimited: bool = False, length: int | None = None
) -> CanonicalType:
    """Binario: como :func:`text`, sin unidad (siempre bytes)."""
    if unlimited or (column.char_length == MAX_LENGTH and not fixed):
        return make(TypeKind.BINARY, column, unlimited=True)
    return make(
        TypeKind.BINARY, column, length=positive(length if length is not None else column.char_length), fixed=fixed
    )


def decimal(column: CanonicalColumn, *, unsigned: bool = False) -> CanonicalType:
    """Decimal exacto con la precisión y escala del IR (``None``: sin declarar)."""
    return make(
        TypeKind.DECIMAL, column, precision=positive(column.precision), scale=integer(column.scale), unsigned=unsigned
    )


__all__: list[str] = ["MAX_LENGTH", "base_type", "binary", "decimal", "fsp", "integer", "make", "positive", "text"]
