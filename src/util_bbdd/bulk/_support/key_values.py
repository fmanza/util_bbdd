"""Claves primarias que casan solo con su fila (BK-01, BK-04, BK-16 y BK-17, 10.1.0).

Cuando el valor de una clave no es del tipo de su columna, cada motor lo convierte a su manera y sin avisar: recorta el
texto, redondea los decimales o compara como números dos textos distintos. El UPDATE, el DELETE y el recuento de
``preview`` tocaban entonces filas que nadie había pedido. Aquí la clave se lleva antes a la forma en que el INSERT la
habría guardado y, si no puede estar en la columna, a ``None``, que no casa con ninguna fila.
"""

from __future__ import annotations

import datetime
import decimal
import re

from collections.abc import Sequence
from typing import Any

import numpy as np

from sqlalchemy.dialects.mssql import MONEY, SMALLMONEY
from sqlalchemy.dialects.postgresql import DOMAIN
from sqlalchemy.types import CHAR, Enum, Float, Integer, Numeric, String, UserDefinedType

from .dialect import MYSQL_FAMILY

NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,3})?")

#: Motores que convierten la clave. SQLite no: guarda y compara el valor como llega.
_CONVERTING_DIALECTS: frozenset[str] = MYSQL_FAMILY | {"postgresql", "mssql", "oracle"}
#: Drivers de SQL Server con los que un ``float`` lo convierte a texto el servidor (``pymssql``, si lleva exponente).
SERVER_FLOAT_DRIVERS: frozenset[str] = frozenset({"pymssql", "mssqlpython"})
_NUMBERS = (int, float, decimal.Decimal, np.integer, np.floating)


class _BpChar(UserDefinedType[str]):
    """``CHAR`` de PostgreSQL de cualquier longitud: ``CHAR`` a secas es ``CHAR(1)``."""

    cache_ok = True

    def get_col_spec(self, **_kw: Any) -> str:
        return "BPCHAR"


def base_type(column_type: Any) -> Any:
    """El tipo de datos de un ``DOMAIN`` de PostgreSQL; los demás, igual."""
    while isinstance(column_type, DOMAIN):
        column_type = column_type.data_type
    return column_type


def pg_key_type(column_type: Any) -> Any:
    """Tipo con el que PostgreSQL compara una clave: el de la columna, sin longitud ni escala (BK-01).

    Un ``CAST`` a ``VARCHAR(5)`` recorta sin error y a ``NUMERIC(6, 2)`` redondea: la clave ``abcdeXYZ`` borraba la fila
    ``abcde``. Las fechas conservan su precisión, que es la que aplica también el INSERT.
    """
    column_type = base_type(column_type)
    if isinstance(column_type, CHAR):
        return _BpChar()
    if type(column_type).__name__.upper() in ("VARCHAR", "STRING"):
        return String()
    if isinstance(column_type, Numeric) and not isinstance(column_type, Float):
        return Numeric()
    return column_type


def is_text_key(column_type: Any) -> bool:
    """Si la columna guarda texto libre (un ``ENUM`` acepta también su posición)."""
    column_type = base_type(column_type)
    return isinstance(column_type, String) and not isinstance(column_type, Enum) and _name(column_type) != "SET"


def _name(column_type: Any) -> str:
    return type(column_type).__name__.upper()


def matching_values(values: Sequence[Any], column_type: Any, dialect: str, driver: str = "") -> list[Any] | None:
    """``values`` como los guarda la columna de una PK; ``None`` si no hay que cambiar ninguno.

    - Número hacia texto: el texto que habría guardado el INSERT de ese motor (``1234``, no ``01234``).
    - Número que se redondearía (``1.5`` en un entero, ``1.234`` en ``NUMERIC(6, 2)``): ``None``.
    - El resto, igual.
    """
    if dialect not in _CONVERTING_DIALECTS:
        return None
    if is_text_key(column_type):
        kinds = set(map(type, values))
        if not any(issubclass(kind, (*_NUMBERS, np.bool_)) for kind in kinds):
            return None
        return [_as_text(value, dialect, driver) for value in values]
    scale = _scale(column_type)
    if scale is None:
        return None
    try:
        if all(map(decimal.Decimal(1).scaleb(-scale).same_quantum, values)):  # lo normal: los decimales de la columna
            return None
    except TypeError:  # hay algo que no es Decimal ni entero
        pass
    changed = False
    result: list[Any] = []
    for value in values:
        exact = _exact(value, scale)
        changed = changed or exact is not value
        result.append(exact)
    return result if changed else None


def _scale(column_type: Any) -> int | None:
    """Decimales que guarda una columna numérica exacta; ``None`` si no es de esas o no los limita."""
    column_type = base_type(column_type)
    if isinstance(column_type, Float):
        return None
    if isinstance(column_type, Numeric):  # antes que Integer: el NUMBER de Oracle es las dos cosas
        return column_type.scale
    if isinstance(column_type, (MONEY, SMALLMONEY)):
        return 4
    return 0 if isinstance(column_type, Integer) else None


def needs_check(values_dtype: Any, column_type: Any) -> bool:
    """``False`` si una columna numpy no puede traer valores que convertir: evita recorrer las enteras."""
    if not isinstance(values_dtype, np.dtype) or values_dtype.kind == "O":
        return True
    return is_text_key(column_type) or values_dtype.kind == "f"


def shortest_floats(values: np.ndarray[Any, Any], column_type: Any) -> np.ndarray[Any, Any]:
    """``float32`` hacia una columna decimal: 1.1 es 1.10000002384 y la fila guardada, 1.10."""
    if values.dtype == np.float64 or _scale(column_type) is None:
        return values
    return np.array([float(str(value)) for value in values], dtype=np.float64)


def matching_floats(values: np.ndarray[Any, Any], column_type: Any, dialect: str) -> np.ndarray[Any, Any] | None:
    """:func:`matching_values` sin recorrer uno a uno los ``float`` que ya caben; ``None`` si hay que hacerlo."""
    scale = _scale(column_type)
    if dialect not in _CONVERTING_DIALECTS or (scale is None and not is_text_key(column_type)):
        return values
    if scale is None or not 0 <= scale <= 15:
        return None
    # Hasta 2**53 el float es exacto y, si redondear no lo cambia, su texto no tiene más decimales que la columna.
    if not (np.abs(values) * 10.0**scale < 2**53).all() or not (np.round(values, scale) == values).all():
        return None
    return values.astype(np.int64) if scale == 0 else values


def _exact(value: Any, scale: int) -> Any:
    """``value`` si cabe con ``scale`` decimales sin redondear; un ``float`` entero, como ``int``; si no, ``None``."""
    if isinstance(value, (float, np.floating)):
        if value != value:  # NaN: nulo, como en el INSERT; en una lista con enteros, psycopg la rechazaba
            return None
        if isinstance(value, np.floating) and not isinstance(value, float):
            value = float(str(value))  # float32
        if value.is_integer():
            return int(value) if scale == 0 else value
        return value if _fits(decimal.Decimal(repr(float(value))), scale) else None
    if isinstance(value, decimal.Decimal):
        return value if value.is_nan() or _fits(value, scale) else None
    if isinstance(value, str) and ("." in value or "e" in value or "E" in value):
        text = value.strip()
        return None if NUMBER.fullmatch(text) and not _fits(decimal.Decimal(text), scale) else value
    return value


def _fits(number: decimal.Decimal, scale: int) -> bool:
    if not number.is_finite():
        return False
    exponent = number.as_tuple().exponent
    if isinstance(exponent, int) and exponent >= -scale:
        return True
    with decimal.localcontext(prec=400):
        return number == number.quantize(decimal.Decimal(1).scaleb(-scale))


def _as_text(value: Any, dialect: str, driver: str) -> Any:
    """El texto que deja en una columna ``VARCHAR`` el INSERT de ``value`` en ese motor (medido, 10.1.0)."""
    if isinstance(value, (bool, np.bool_)):
        return str(int(value)) if dialect in MYSQL_FAMILY or dialect == "mssql" else value
    if not isinstance(value, _NUMBERS):
        return value
    if value != value:
        return None
    if isinstance(value, (int, np.integer)):
        return str(int(value))
    if dialect == "oracle":  # TO_CHAR: sin ceros finales ni el cero de las unidades
        number = value if isinstance(value, decimal.Decimal) else decimal.Decimal(repr(float(value)))
        if not number.is_finite():
            return None
        text = format(number, "f")
        text = text.rstrip("0").rstrip(".") if "." in text else text
        return re.sub(r"^(-?)0\.", r"\1.", text)
    if isinstance(value, decimal.Decimal):
        return format(value, "f")
    as_float = float(value)
    text = repr(as_float)
    if dialect in MYSQL_FAMILY:
        if abs(as_float) >= 1e15:  # lo guarda con exponente
            return None
        text = text.removesuffix(".0")
    elif driver == "mssqlpython":  # lo convierte el servidor, con seis cifras: 1234.0 se guarda como 1234
        text = format(as_float, ".6g")
        if float(text) != as_float:
            return None
    # Con exponente, el texto depende del driver: no se puede saber cuál es la fila.
    return None if "e" in text and dialect != "postgresql" else text


def beyond_oracle_number(value: Any) -> bool:
    """Si un número no cabe en un ``NUMBER`` de Oracle: ``oracledb`` no lo envía (``DPY-4003``)."""
    if isinstance(value, decimal.Decimal):
        return value.is_finite() and value != 0 and not -130 <= value.adjusted() < 126
    if not isinstance(value, (float, np.floating)):
        return False
    size = abs(float(value))
    return 1e126 <= size < float("inf") or 0 < size < 1e-130


def as_stored_text(value: Any, dialect: str, driver: str = "", *, native_boolean: bool = True) -> Any:
    """Un número o un lógico hacia una columna de texto, como el texto que guardaría el motor; si no se sabe, igual.

    Un valor que no es texto cambia los demás de su columna, sin error (11.2.1): SQL Server convierte el bloque al tipo
    de un ``float`` o de una fecha (``01234`` se guardaba como ``1234``) y ``oracledb`` toma el tipo del primer valor
    (detrás de un lógico, todo era ``TRUE``).

    Args:
        value: Valor.
        dialect: Motor.
        driver: Driver.
        native_boolean: Oracle: si el servidor tiene ``BOOLEAN`` (23 o posterior); antes guarda ``1`` y ``0``.
    """
    if isinstance(value, str):
        return value
    if not isinstance(value, (*_NUMBERS, np.bool_)):
        # Los demás drivers de SQL Server ya envían las fechas como texto.
        return _mssqlpython_date(value) if driver == "mssqlpython" and isinstance(value, datetime.date) else value
    if dialect == "oracle" and isinstance(value, (bool, np.bool_)):
        return str(bool(value)).upper() if native_boolean else str(int(value))
    text = _as_text(value, dialect, driver)
    if text is None and driver in SERVER_FLOAT_DRIVERS and np.isfinite(float(value)):
        text = _server_float_text(float(value))
    return value if text is None else text


def _server_float_text(value: float) -> str:
    """``CONVERT`` de SQL Server de un ``FLOAT`` a texto (seis cifras y tres de exponente: ``1e-007``), sin perder cifras.

    Con más de seis, las que hagan falta (11.2.5): antes ``1.2345678e-12`` se guardaba como ``1.23457e-012``.
    """
    text = format(value, ".6g")
    if float(text) != value:
        text = repr(value).removesuffix(".0")
    return re.sub(r"(?<=e[+-])\d\d$", r"0\g<0>", text)


def pyodbc_float_text(value: float) -> str:
    """El texto en que el controlador ODBC de SQL Server convierte un ``float`` con exponente: ``1.0E+16`` (medido)."""
    mantissa, _, exponent = format(value, ".16e").partition("e")
    mantissa = mantissa.rstrip("0")
    return f"{mantissa}{'0' if mantissa.endswith('.') else ''}E{int(exponent):+d}"


def _mssqlpython_date(value: datetime.date) -> str:
    """El texto en que SQL Server convierte un ``DATE``, un ``DATETIME2`` o un ``DATETIMEOFFSET``."""
    if not isinstance(value, datetime.datetime):
        return value.isoformat()
    text = value.isoformat(" ", "microseconds")
    return f"{text[:26]}0 {text[26:]}".rstrip()


def is_not_a_number(value: Any, column_type: Any, dialect: str) -> bool:
    """MySQL y MariaDB: texto que no es un número hacia una PK numérica (BK-16).

    MariaDB lo lee como ``0`` (``abc``) o como su principio (``1234abc``) y el DELETE borraba esa fila.
    """
    return (
        isinstance(value, str)
        and reads_text_as_number(column_type, dialect)
        and NUMBER.fullmatch(value.strip()) is None
    )


def reads_text_as_number(column_type: Any, dialect: str) -> bool:
    """Si el motor convierte a número, sin error, un texto que no lo es (BK-16)."""
    return dialect in MYSQL_FAMILY and isinstance(column_type, (Integer, Numeric, Float))


__all__: list[str] = [
    "base_type",
    "NUMBER",
    "as_stored_text",
    "beyond_oracle_number",
    "is_not_a_number",
    "is_text_key",
    "matching_floats",
    "matching_values",
    "needs_check",
    "pg_key_type",
    "pyodbc_float_text",
    "reads_text_as_number",
    "shortest_floats",
]
