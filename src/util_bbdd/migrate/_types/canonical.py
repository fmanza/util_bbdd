"""Tipo canónico de una columna, independiente del motor (R-1 de TY-11, 9.3.0).

Describe **qué es** un tipo (texto de hasta 100 caracteres, fecha y hora con 3 decimales y zona horaria…) en lugar de
cómo se escribe en un motor. El motor de tipos v2 (R-2 y R-3) leerá cada columna del origen a un ``CanonicalType`` y
elegirá el tipo destino según las capacidades del motor (:mod:`.capabilities`). v1 (los ``type_map_*`` y los
transformers por par) no lo usa.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

LengthUnit = Literal["CHAR", "BYTE"]
TimeZone = Literal["none", "offset", "local"]


class TypeKind(StrEnum):
    """Concepto de un tipo (los de R-0 § 2, agrupados)."""

    BOOLEAN = "boolean"
    #: Entero de ``byte_size`` 1, 2, 3, 4 u 8 bytes.
    INTEGER = "integer"
    #: Decimal exacto con ``precision`` y ``scale`` (``None``: sin precisión declarada).
    DECIMAL = "decimal"
    #: Coma flotante de ``byte_size`` 4 u 8 bytes.
    FLOAT = "float"
    MONEY = "money"
    TEXT = "text"
    BINARY = "binary"
    #: Cadena de bits (``BIT(n)`` de MariaDB/MySQL y PostgreSQL, ``BIT VARYING``).
    BITS = "bits"
    DATE = "date"
    #: Fecha y hora; con ``time_zone`` y ``fsp``.
    DATETIME = "datetime"
    TIME = "time"
    INTERVAL_YEAR_MONTH = "interval_year_month"
    #: Intervalo general, con meses y días-segundos a la vez (``INTERVAL`` de PostgreSQL; R-2, D-3).
    INTERVAL = "interval"
    INTERVAL_DAY_SECOND = "interval_day_second"
    YEAR = "year"
    UUID = "uuid"
    JSON = "json"
    XML = "xml"
    ENUM = "enum"
    SET = "set"
    SPATIAL = "spatial"
    #: Direcciones de red y similares (``INET``, ``CIDR``, ``MACADDR`` de PostgreSQL).
    NETWORK = "network"
    ROWID = "rowid"
    UNKNOWN = "unknown"


_LENGTH_KINDS = frozenset({TypeKind.TEXT, TypeKind.BINARY, TypeKind.BITS})
_FIXED_KINDS = _LENGTH_KINDS
_SIZE_BYTES: dict[TypeKind, frozenset[int]] = {
    TypeKind.INTEGER: frozenset({1, 2, 3, 4, 8}),
    TypeKind.FLOAT: frozenset({4, 8}),
}
_PRECISION_KINDS = frozenset(
    {
        TypeKind.DECIMAL,
        TypeKind.FLOAT,
        TypeKind.MONEY,
        TypeKind.INTERVAL_YEAR_MONTH,
        TypeKind.INTERVAL_DAY_SECOND,
    }
)
_SCALE_KINDS = frozenset({TypeKind.DECIMAL, TypeKind.MONEY})
_FSP_KINDS = frozenset({TypeKind.DATETIME, TypeKind.TIME, TypeKind.INTERVAL_DAY_SECOND, TypeKind.INTERVAL})
_TIME_ZONE_KINDS = frozenset({TypeKind.DATETIME, TypeKind.TIME})
_UNSIGNED_KINDS = frozenset({TypeKind.INTEGER, TypeKind.DECIMAL, TypeKind.FLOAT})
_DISPLAY_WIDTH_KINDS = frozenset({TypeKind.INTEGER, TypeKind.BOOLEAN})
_VALUES_KINDS = frozenset({TypeKind.ENUM, TypeKind.SET})
#: Decimales de segundo que admite algún motor (Oracle llega a 9).
_MAX_FSP = 9


@dataclass(frozen=True, slots=True)
class CanonicalType:
    """Tipo de una columna independiente del motor.

    Solo admite los atributos que tienen sentido para su ``kind`` (p. ej. ``fsp`` solo en fechas y horas): una
    combinación sin sentido lanza ``ValueError`` al crearlo, para que un lector de catálogo con un error no produzca un
    tipo que el resto del motor interprete a medias.

    Attributes:
        kind: Concepto del tipo.
        length: Longitud de texto, binario o bits; ``None`` si no se declaró o es ilimitada.
        unlimited: Sin límite de longitud (``CLOB``, ``TEXT``, ``VARCHAR(MAX)``, ``BYTEA``); excluye ``length``.
        length_unit: Unidad de ``length`` de un texto: ``"CHAR"`` (caracteres) o ``"BYTE"``.
        national: Texto en el juego nacional (``NVARCHAR``, ``NCHAR``, ``NVARCHAR2``).
        fixed: Longitud fija con relleno (``CHAR``, ``BINARY``, ``BIT`` de longitud fija).
        byte_size: Bytes de un entero (1/2/3/4/8) o de una coma flotante (4/8).
        precision: Dígitos de un decimal o moneda, bits de una coma flotante o precisión del campo inicial de un
            intervalo.
        scale: Decimales de un decimal o moneda (negativa en Oracle: ``NUMBER(5,-2)``).
        fsp: Decimales de segundo (0 a 9) de una fecha y hora, hora o intervalo (día-segundo o general).
        time_zone: ``"offset"`` (guarda el desfase), ``"local"`` (se normaliza a la zona de la sesión) o ``"none"``.
        unsigned: Numérico sin signo (MariaDB/MySQL).
        display_width: Ancho de visualización de un entero de MariaDB/MySQL (``TINYINT(1)``).
        values: Valores de un ``ENUM`` o ``SET``, en el orden declarado.
        binary_json: JSON en formato binario (``JSONB``).
        source_type: Tipo tal como lo escribe el origen, para los mensajes.

    Example:
        >>> CanonicalType(TypeKind.TEXT, length=100, source_type="VARCHAR2").length
        100
        >>> CanonicalType(TypeKind.DATE, fsp=3)
        Traceback (most recent call last):
        ...
        ValueError: CanonicalType(date): fsp solo en datetime, interval, interval_day_second, time
    """

    kind: TypeKind
    length: int | None = None
    unlimited: bool = False
    length_unit: LengthUnit | None = None
    national: bool = False
    fixed: bool = False
    byte_size: int | None = None
    precision: int | None = None
    scale: int | None = None
    fsp: int | None = None
    time_zone: TimeZone | None = None
    unsigned: bool = False
    display_width: int | None = None
    values: tuple[str, ...] | None = None
    binary_json: bool = False
    source_type: str = ""

    def __post_init__(self) -> None:
        kind = TypeKind(self.kind)
        self._only("length", self.length is not None, _LENGTH_KINDS)
        self._only("unlimited", self.unlimited, _LENGTH_KINDS)
        self._only("length_unit", self.length_unit is not None, {TypeKind.TEXT})
        self._only("national", self.national, {TypeKind.TEXT})
        self._only("fixed", self.fixed, _FIXED_KINDS)
        self._only("byte_size", self.byte_size is not None, set(_SIZE_BYTES))
        self._only("precision", self.precision is not None, _PRECISION_KINDS)
        self._only("scale", self.scale is not None, _SCALE_KINDS)
        self._only("fsp", self.fsp is not None, _FSP_KINDS)
        self._only("time_zone", self.time_zone is not None, _TIME_ZONE_KINDS)
        self._only("unsigned", self.unsigned, _UNSIGNED_KINDS)
        self._only("display_width", self.display_width is not None, _DISPLAY_WIDTH_KINDS)
        self._only("values", self.values is not None, _VALUES_KINDS)
        self._only("binary_json", self.binary_json, {TypeKind.JSON})
        if self.length is not None and self.length <= 0:
            self._fail(f"length {self.length} debe ser positiva")
        if self.length is not None and self.unlimited:
            self._fail("length y unlimited se excluyen")
        if self.unlimited and self.fixed:
            self._fail("fixed y unlimited se excluyen")
        if kind in _SIZE_BYTES and self.byte_size is not None and self.byte_size not in _SIZE_BYTES[kind]:
            self._fail(f"byte_size {self.byte_size} no es uno de {sorted(_SIZE_BYTES[kind])}")
        if self.precision is not None and self.precision <= 0:
            self._fail(f"precision {self.precision} debe ser positiva")
        if self.fsp is not None and not 0 <= self.fsp <= _MAX_FSP:
            self._fail(f"fsp {self.fsp} fuera de 0..{_MAX_FSP}")
        if self.display_width is not None and self.display_width < 0:
            self._fail(f"display_width {self.display_width} no puede ser negativo")
        if kind in _VALUES_KINDS and not self.values:
            self._fail("ENUM y SET necesitan values")
        if self.values is not None and not isinstance(self.values, tuple):
            self._fail("values debe ser una tupla (el tipo es inmutable)")

    def _only(self, name: str, present: bool, kinds: frozenset[TypeKind] | set[TypeKind]) -> None:
        if present and self.kind not in kinds:
            self._fail(f"{name} solo en {', '.join(sorted(str(k) for k in kinds))}")

    def _fail(self, detail: str) -> None:
        raise ValueError(f"CanonicalType({self.kind}): {detail}")


__all__: list[str] = ["CanonicalType", "LengthUnit", "TimeZone", "TypeKind"]
