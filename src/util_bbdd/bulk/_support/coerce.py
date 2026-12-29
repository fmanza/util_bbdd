"""Conversión del texto al tipo de la columna destino y política de zona horaria (B-13 y B-2, 9.5.0).

Un ``DataFrame`` leído de un fichero sin interpretar (:func:`util_bbdd.bulk.read_tabular`) lleva texto en todas las
columnas. Aquí el destino decide el tipo: ``"01234"`` sigue siendo texto en un ``VARCHAR`` y es ``1234`` en un ``INT``.
Solo cambia el **texto** que va a una columna numérica, lógica o de fecha y que se convierte sin pérdida; lo demás se
envía como está y decide el motor. Los valores que ya llegan con su tipo no se tocan, salvo tres casos: las fechas con
zona hacia una columna que no la guarda, los enteros mezclados con ``float`` en una columna ``FLOAT`` y, desde 11.2.0,
los números y lógicos de una columna de objetos (las celdas de un Excel) hacia una de texto: Oracle y SQL Server
rechazaban el lote si los llevaba junto con textos, o cambiaban los textos. En SQL Server y SQLite, un ``Decimal`` hacia
una columna de texto va como texto también sin ``coerce_to_table`` (11.2.3 y 11.2.5), que es como carga ``dump``; en SQL
Server, también un ``float`` si lo convertiría el servidor. Con el conector de MariaDB, los enteros que no caben en 64
bits van como ``Decimal`` (11.2.5). En SQLite, que no admite ``Decimal``, los que van a una columna entera, ``JSON``,
``BLOB`` o sin tipo se envían como un valor que sí admite, sin redondearlos (11.2.6). Con ``psycopg``, un número sin decimales hacia una columna entera va como
``int`` y, con ``pyodbc``, un ``Decimal`` hacia una columna numérica va como lo guarda SQL Server (11.2.6).
"""

from __future__ import annotations

import datetime
import decimal
import functools
import math
import re

from collections.abc import Callable, Sequence
from typing import Any, Literal

import numpy as np
import pandas as pd

from sqlalchemy import Table
from sqlalchemy.dialects.mssql import MONEY, SMALLMONEY
from sqlalchemy.dialects.mysql import TINYINT
from sqlalchemy.types import JSON, Boolean, Date, DateTime, Float, Integer, LargeBinary, NullType, Numeric

from ..._core.exceptions import InvalidArgumentError
from ..normalize import key_column_as_inserted
from .key_values import (
    NUMBER as _NUMBER,
    SERVER_FLOAT_DRIVERS,
    as_stored_text,
    base_type,
    beyond_oracle_number,
    is_not_a_number,
    is_text_key,
    matching_floats,
    matching_values,
    needs_check,
    reads_text_as_number,
    shortest_floats,
)
from .sql_helpers import column_targets

TimezonePolicy = Literal["naive", "utc"]
_Kind = Literal["integer", "decimal", "float", "boolean", "bit_integer", "datetime", "datetime_tz", "date"]

_INTEGER = re.compile(r"([+-]?[0-9]+)(?:\.0*)?")
#: ISO 8601 con separadores, hasta microsegundos (``fromisoformat`` truncaría en silencio los decimales de más).
_ISO_DATETIME = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
    r"(?:[T ][0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,6})?)?(?P<zone>Z|[+-][0-9]{2}:?[0-9]{2})?)?"
)
_BOOLEANS: dict[str, bool] = {"true": True, "1": True, "false": False, "0": False}
#: Rango de los enteros de los motores soportados (``BIGINT`` y ``BIGINT UNSIGNED``); fuera de él, sigue como texto.
_MIN_INTEGER, _MAX_INTEGER = -(2**63), 2**64 - 1


def _to_integer(text: str) -> int | None:
    match = _INTEGER.fullmatch(text)
    if match is None or len(match.group(1)) > 40:
        return None
    value = int(match.group(1))
    return value if _MIN_INTEGER <= value <= _MAX_INTEGER else None


def _to_decimal(text: str) -> decimal.Decimal | None:
    return decimal.Decimal(text) if _NUMBER.fullmatch(text) else None


def _to_float(text: str) -> float | None:
    if not _NUMBER.fullmatch(text):
        return None
    value = float(text)
    return value if math.isfinite(value) else None


def _to_boolean(text: str) -> bool | None:
    return _BOOLEANS.get(text.lower())


def _to_bit_integer(text: str) -> int | None:
    value = _BOOLEANS.get(text.lower())
    return _to_integer(text) if value is None else int(value)


def _to_datetime(text: str) -> datetime.datetime | None:
    if not _ISO_DATETIME.fullmatch(text):
        return None
    try:
        return datetime.datetime.fromisoformat(text)
    except ValueError:  # 2024-02-30, 0000-00-00…
        return None


def _to_date(text: str) -> datetime.date | None:
    value = _to_datetime(text)
    return value.date() if value is not None and value.tzinfo is None and value.time() == datetime.time() else None


_CONVERTERS: dict[str, Callable[[str], Any]] = {
    "integer": _to_integer,
    "decimal": _to_decimal,
    "float": _to_float,
    "boolean": _to_boolean,
    "bit_integer": _to_bit_integer,
    "datetime": _to_datetime,
    "datetime_tz": _to_datetime,
    "date": _to_date,
}


def _column_kind(column_type: Any) -> _Kind | None:
    """Conversión que corresponde al tipo de una columna; ``None`` si el texto se envía tal cual."""
    if isinstance(column_type, Boolean):
        return "boolean"
    if isinstance(column_type, Float):
        return "float"
    if isinstance(column_type, Numeric):  # antes que Integer: el NUMBER de Oracle es las dos cosas
        return "decimal"
    if isinstance(column_type, Integer):
        is_boolean = isinstance(column_type, TINYINT) and column_type.display_width == 1
        return "bit_integer" if is_boolean else "integer"
    if isinstance(column_type, DateTime):
        return "datetime_tz" if has_timezone(column_type) else "datetime"
    return "date" if isinstance(column_type, Date) else None


def has_timezone(column_type: Any) -> bool:
    """Si la columna guarda la zona horaria (o el instante)."""
    return bool(
        getattr(column_type, "timezone", False)
        or getattr(column_type, "local_timezone", False)
        or type(column_type).__name__.upper() == "DATETIMEOFFSET"
    )


def _may_hold_text_or_zone(series: pd.Series) -> bool:
    """``False`` en las columnas numpy, que no llevan texto ni zona y no necesitan pasada."""
    dtype = series.dtype
    return not (isinstance(dtype, np.dtype) and dtype.kind != "O")


def _objects(series: pd.Series) -> Any:
    """Los valores uno a uno, sin copiar la columna si ya son objetos."""
    return series.to_numpy() if series.dtype == object else list(series.astype(object))


class TableCoercer:
    """Convierte los valores de cada columna de una tabla según ``ExecutionOptions``.

    Args:
        table: Tabla destino reflejada.
        coerce: ``ExecutionOptions.coerce_to_table``.
        null_markers: ``ExecutionOptions.null_markers``.
        timezone_policy: ``ExecutionOptions.timezone_policy``.
        strip_strings: ``ExecutionOptions.strip_strings``; solo en :meth:`keys` y :meth:`unconvertible`, que reciben
            los valores sin normalizar.
        dialect_name: Motor del destino; sin él, las claves no se ajustan a su columna (:meth:`matching_keys`).
        driver_name: Driver: el texto con el que se guarda un número depende de él en SQL Server.
        native_boolean: ``Dialect.supports_native_boolean``: el texto con el que Oracle guarda un lógico (11.2.1).
    """

    def __init__(
        self,
        table: Table,
        *,
        coerce: bool,
        null_markers: Sequence[str] = (),
        timezone_policy: TimezonePolicy = "naive",
        strip_strings: bool = True,
        dialect_name: str = "",
        driver_name: str = "",
        native_boolean: bool = True,
    ) -> None:
        self._table = table
        self._dialect = dialect_name
        self._driver = driver_name
        self._native_boolean = native_boolean
        self._kinds: dict[str, _Kind] = {}
        for column in table.columns:
            kind = _column_kind(column.type)
            if kind is not None:
                self._kinds[column.name] = kind
        self._texts: frozenset[str] = frozenset(column.name for column in table.columns if is_text_key(column.type))
        #: SQLite: columnas a las que SQLAlchemy pasa el número tal cual (enteras, JSON y sin tipo) y las binarias.
        self._plain: dict[str, bool] = {}
        self._binaries: frozenset[str] = frozenset()
        if dialect_name == "sqlite":
            self._plain = {
                column.name: isinstance(column.type, NullType)
                for column in table.columns
                if isinstance(column.type, (Integer, JSON, NullType))
            }
            self._binaries = frozenset(c.name for c in table.columns if isinstance(c.type, LargeBinary))
        #: ``psycopg`` carga con COPY, que rechaza ``1.0`` en estas columnas.
        self._copied_integers: frozenset[str] = frozenset(
            column.name
            for column in table.columns
            if driver_name == "psycopg" and isinstance(base_type(column.type), Integer)
        )
        #: ``pyodbc``: cómo guarda SQL Server un ``Decimal`` en cada columna numérica.
        self._pyodbc: dict[str, Callable[[decimal.Decimal], Any]] = {}
        if dialect_name == "mssql" and driver_name == "pyodbc":
            for column in table.columns:
                if (converter := _pyodbc_converter(column.type)) is not None:
                    self._pyodbc[column.name] = converter
        self._coerce = coerce
        self._null_markers: frozenset[str] = frozenset(null_markers)
        self._utc = timezone_policy == "utc"
        self._strip = strip_strings
        self._server_converts_floats = dialect_name == "mssql" and driver_name in SERVER_FLOAT_DRIVERS

    def values(self, name: str, values: list[Any]) -> list[Any]:
        """Valores ya normalizados de la columna ``name``, convertidos."""
        values = self._converted(name, values)
        if name in self._plain:
            return _sqlite_numbers(values, untyped=self._plain[name])
        if name in self._binaries:
            return [_number_as_bytes(value) for value in values]
        if name in self._copied_integers:
            return _whole_numbers_as_int(values)
        return _wide_integers_as_decimal(values) if self._driver == "mariadbconnector" else values

    def _converted(self, name: str, values: list[Any]) -> list[Any]:
        if name in self._texts:
            if not self._coerce:
                return self._numbers_as_text(values)
            return [
                as_stored_text(value, self._dialect, self._driver, native_boolean=self._native_boolean)
                for value in values
            ]
        kind = self._kinds.get(name)
        if kind is None or not (self._coerce or (self._utc and kind == "datetime")):
            return values
        if self._coerce:
            values = self._convert_text(kind, values)
        return self._drop_zone(values) if kind == "datetime" else values

    def _numbers_as_text(self, values: list[Any]) -> list[Any]:
        """SQL Server y SQLite: los números hacia una columna de texto, como texto, si el driver no los guarda bien.

        SQLite no admite ``Decimal`` como parámetro (11.2.5).

        En SQL Server, con algún ``Decimal`` (11.2.3): ``pyodbc`` con ``fast_executemany`` los rechazaba (``Converting
        decimal loses precision``). Con ``pymssql`` el servidor llevaba todos los del ``INSERT`` a una precisión común:
        ``1.5`` se guardaba como ``1.50`` y, por encima de 38 cifras, se perdían decimales sin error.

        También los enteros (11.2.4): un ``NUMBER`` de Oracle los entrega mezclados con ``Decimal`` y, junto a un texto,
        SQL Server lo convertía todo a ``int`` y rechazaba el lote.

        Y con algún ``float`` (11.2.5), si lo convierte el servidor: con ``pymssql``, uno con exponente dejaba en seis
        cifras los demás del ``INSERT``, sin error (``1234567.891`` se guardaba como ``1.23457e+006``).

        En Oracle, solo si alguno no cabe en un ``NUMBER`` (11.2.7): ``1.5e300`` daba ``DPY-4003``.
        """
        if self._dialect == "oracle" and any(map(beyond_oracle_number, values)):
            return [as_stored_text(v, "oracle", native_boolean=self._native_boolean) for v in values]
        if self._dialect not in ("mssql", "sqlite"):
            return values
        kinds = set(map(type, values))
        if decimal.Decimal not in kinds and not (
            self._server_converts_floats and any(issubclass(kind, (float, np.floating)) for kind in kinds)
        ):
            return values
        return [as_stored_text(value, self._dialect, self._driver) for value in values]

    def _convert_text(self, kind: _Kind, values: list[Any]) -> list[Any]:
        convert = _CONVERTERS[kind]
        markers = self._null_markers
        result: list[Any] = []
        for value in values:
            if isinstance(value, str):
                if value in markers:
                    value = None
                else:
                    converted = convert(value)
                    if converted is not None:
                        value = converted
            result.append(value)
        return _uniform_floats(result) if kind == "float" else result

    def _drop_zone(self, values: list[Any]) -> list[Any]:
        """Hacia una columna sin zona: la hora UTC (``"utc"``) o la hora local que trae el valor (``"naive"``).

        Con ``"naive"`` solo hace falta quitarla al texto convertido: los drivers ya la descartan, y así el resultado
        no depende del motor (MySQL 8 convertía el texto con desfase a la zona de la sesión).
        """
        result: list[Any] = []
        for value in values:
            if isinstance(value, datetime.datetime) and value.tzinfo is not None:
                value = (value.astimezone(datetime.UTC) if self._utc else value).replace(tzinfo=None)
            result.append(value)
        return result

    def frame_columns(self, df: pd.DataFrame, columns: list[list[Any]]) -> list[list[Any]]:
        """:meth:`values` sobre las columnas normalizadas de ``df`` (mismo orden), sin recorrer las numéricas.

        Salvo las de ``float`` hacia texto si las convertiría el servidor (:meth:`_numbers_as_text`), las que van a un
        ``BLOB`` de SQLite y las de ``float`` hacia una columna entera con ``psycopg``.
        """
        return [
            self._written(str(name), column)
            if _may_hold_text_or_zone(df.iloc[:, index])
            or str(name) in self._binaries
            or self._is_float_to_text(str(name), df.dtypes.iloc[index], column)
            or (str(name) in self._copied_integers and df.dtypes.iloc[index].kind == "f")
            else column
            for index, (name, column) in enumerate(zip(df.columns, columns, strict=True))
        ]

    def _written(self, name: str, values: list[Any]) -> list[Any]:
        """:meth:`values` de una columna que se va a escribir.

        Con ``pyodbc``, los ``Decimal`` van como los guarda SQL Server. En una clave (:meth:`keys`) no: ``1.5``
        borraría la fila ``1``.
        """
        values = self.values(name, values)
        convert = self._pyodbc.get(name)
        if convert is None or decimal.Decimal not in set(map(type, values)):
            return values
        return [convert(value) if type(value) is decimal.Decimal and value.is_finite() else value for value in values]

    def _is_float_to_text(self, name: str, dtype: Any, values: list[Any]) -> bool:
        if name not in self._texts or dtype.kind != "f":
            return False
        return self._server_converts_floats or (self._dialect == "oracle" and any(map(beyond_oracle_number, values)))

    def keys(self, df: pd.DataFrame, columns: Sequence[str], *, names: Sequence[str] | None = None) -> pd.DataFrame:
        """``df`` con ``columns`` recortadas y convertidas como las del INSERT y el UPDATE (B-4).

        El DELETE, el recuento de coincidencias y el reparto por clave usan el ``DataFrame`` original: sin esto,
        ``" a"`` o ``"01234"`` no encontraban la fila que el INSERT había guardado como ``a`` o ``1234``.

        Args:
            df: Datos.
            columns: Columnas de la clave en ``df``.
            names: Sus nombres en la tabla, si son otros.
        """
        changed: dict[str, pd.Series] = {}
        targets = column_targets(self._table, names or columns)
        for column, name in zip(columns, names or columns, strict=True):
            series = df[column]
            if not _may_hold_text_or_zone(series) and series.dtype.kind != "m":
                continue
            values = self.values(name, key_column_as_inserted(series, targets.get(name), self._strip))
            changed[column] = pd.Series(values, index=df.index, dtype=object)
        return self.matching_keys(df.assign(**changed) if changed else df, columns, names=names)

    def matching_keys(
        self, df: pd.DataFrame, columns: Sequence[str], *, names: Sequence[str] | None = None
    ) -> pd.DataFrame:
        """``df`` con las claves que cambiaría el motor al compararlas ya ajustadas (:mod:`.key_values`, 10.1.0).

        Solo las columnas de la PK: las demás (``ParallelOptions.partition_column``) son datos que se van a escribir.
        """
        changed: dict[str, pd.Series] = {}
        for column, name in zip(columns, names or columns, strict=True):
            target = self._table.c.get(name)
            if target is None or not target.primary_key:
                continue
            series, column_type = df[column], target.type
            if not needs_check(series.dtype, column_type):
                continue
            if isinstance(series.dtype, np.dtype) and series.dtype.kind == "f":
                exact = shortest_floats(series.to_numpy(), column_type)
                if exact.dtype != series.dtype:
                    series = changed[column] = pd.Series(exact, index=df.index)
                floats = matching_floats(exact, column_type, self._dialect)
                if floats is not None:
                    if floats.dtype != series.dtype:
                        changed[column] = pd.Series(floats, index=df.index)
                    continue
            values = matching_values(_objects(series), column_type, self._dialect, self._driver)
            if values is not None:
                changed[column] = pd.Series(values, index=df.index, dtype=object)
        return df.assign(**changed) if changed else df

    def require_numbers(self, df: pd.DataFrame, columns: Sequence[str], *, names: Sequence[str] | None = None) -> None:
        """Rechaza un DELETE con texto que no es un número en una PK numérica (BK-16): MariaDB borraría otra fila.

        Raises:
            InvalidArgumentError: ``BULK_KEY_NOT_A_NUMBER``, con las columnas.
        """
        if wrong := self._not_numbers(df, columns, names or columns):
            detail = ", ".join(f"{column} ({total})" for column, total in wrong.items())
            raise InvalidArgumentError(
                f"❌ DELETE en '{self._table.name}': hay claves que no son un número en columnas numéricas: {detail}.",
                code="BULK_KEY_NOT_A_NUMBER",
                params={"table": self._table.name, "columns": list(wrong)},
            )

    def _not_numbers(self, df: pd.DataFrame, columns: Sequence[str], names: Sequence[str]) -> dict[str, int]:
        found: dict[str, int] = {}
        for column, name in zip(columns, names, strict=True):
            series, column_type = df[column], self._table.c[name].type
            if reads_text_as_number(column_type, self._dialect) and _may_hold_text_or_zone(series):
                total = sum(is_not_a_number(value, column_type, self._dialect) for value in series)
                if total:
                    found[name] = total
        return found

    def _stripped(self, series: pd.Series) -> list[Any]:
        values: list[Any] = list(series.to_numpy(dtype=object))
        return [value.strip() if isinstance(value, str) else value for value in values] if self._strip else values

    def unconvertible(self, name: str, series: pd.Series) -> int:
        """Textos de ``series`` que no se convierten al tipo de la columna ``name`` y se enviarían como están."""
        kind = self._kinds.get(name)
        if not self._coerce or kind is None or not _may_hold_text_or_zone(series):
            return 0
        convert = _CONVERTERS[kind]
        return sum(
            isinstance(value, str) and value not in self._null_markers and convert(value) is None
            for value in self._stripped(series)
        )

    def loses_timezone(self, name: str, series: pd.Series) -> bool:
        """Si ``series`` trae fechas con zona hacia una columna que no la guarda, y no se pasan a UTC."""
        if self._utc or self._kinds.get(name) != "datetime" or not _may_hold_text_or_zone(series):
            return False
        if isinstance(series.dtype, pd.DatetimeTZDtype):
            return bool(series.notna().any())
        for value in self._stripped(series):
            if isinstance(value, datetime.datetime) and value.tzinfo is not None:
                return True
            if isinstance(value, str) and (match := _ISO_DATETIME.fullmatch(value)) and match.group("zone"):
                return True
        return False


def _uniform_floats(values: list[Any]) -> list[Any]:
    """Enteros y ``float`` mezclados (las celdas de un Excel) → ``float``, si es exacto: un solo tipo por columna."""
    kinds = {type(value) for value in values if value is not None}
    if kinds != {int, float}:
        return values
    return [float(value) if type(value) is int and abs(value) <= 2**53 else value for value in values]


def _wide_integers_as_decimal(values: list[Any]) -> list[Any]:
    """Los enteros de una columna con alguno que no cabe en 64 bits, como ``Decimal`` (11.2.5).

    El conector ``mariadb`` guardaba otro número sin error (``10**20`` como ``18446744073709551615`` y ``-10**20`` como
    ``-1``) y, como clave, borraba o cambiaba la fila de ese otro número. Un ``Decimal`` lo envía completo. Van todos
    los de la columna para que siga teniendo un solo tipo.
    """
    if not any(type(value) is int and not _MIN_INTEGER <= value <= _MAX_INTEGER for value in values):
        return values
    return [
        decimal.Decimal(int(value)) if isinstance(value, (int, np.integer)) and not isinstance(value, bool) else value
        for value in values
    ]


def _whole_numbers_as_int(values: list[Any]) -> list[Any]:
    """Los ``float`` y ``Decimal`` sin decimales, como ``int`` (11.2.6).

    pandas pasa a ``float`` una columna de enteros con nulos, y COPY no admite ``1.0`` en una columna entera. Uno con
    decimales se queda igual y PostgreSQL lo rechaza: redondearlo cambiaría el dato sin avisar.
    """
    if not any(issubclass(kind, (float, decimal.Decimal)) for kind in set(map(type, values))):
        return values
    return [
        int(value)
        if isinstance(value, (float, decimal.Decimal)) and math.isfinite(value) and value == math.trunc(value)
        else value
        for value in values
    ]


def _pyodbc_converter(column_type: Any) -> Callable[[decimal.Decimal], Any] | None:
    """Cómo guarda SQL Server un ``Decimal`` en una columna numérica (11.2.6); ``None`` si no es de esas.

    Es lo que hace con los demás drivers o con una sola fila. Con varias, ``fast_executemany`` de ``pyodbc`` toma la
    escala del primer valor o de la columna y rechazaba los que tenían más decimales (``Converting decimal loses
    precision``).
    """
    if isinstance(column_type, Float):  # antes que Numeric: según la versión de SQLAlchemy, es una de ellas
        return _decimal_as_float
    if isinstance(column_type, Integer):
        return _decimal_as_int
    scale = 4 if isinstance(column_type, (MONEY, SMALLMONEY)) else getattr(column_type, "scale", None)
    if scale is None or not isinstance(column_type, (Numeric, MONEY, SMALLMONEY)):
        return None
    return functools.partial(_decimal_rounded, scale=scale)


def _decimal_as_float(value: decimal.Decimal) -> Any:
    as_float = float(value)
    return as_float if math.isfinite(as_float) else value


def _decimal_as_int(value: decimal.Decimal) -> Any:
    """Sin los decimales. Lo que no cabe en un ``BIGINT`` se queda igual, y falla."""
    whole = math.trunc(value)
    return whole if -(2**63) <= whole < 2**63 else value


def _decimal_rounded(value: decimal.Decimal, scale: int) -> decimal.Decimal:
    """Con los decimales de la columna: la mitad se aleja del cero (``0.005`` es ``0.01``)."""
    exponent = value.as_tuple().exponent
    if not isinstance(exponent, int) or exponent >= -scale:
        return value
    with decimal.localcontext(prec=400):
        return value.quantize(decimal.Decimal(1).scaleb(-scale), rounding=decimal.ROUND_HALF_UP)


def _sqlite_numbers(values: list[Any], *, untyped: bool) -> list[Any]:
    """Los ``Decimal`` de una columna, como un valor que admite ``sqlite3`` (11.2.6)."""
    if decimal.Decimal not in set(map(type, values)):
        return values
    return [_sqlite_number(value, untyped=untyped) for value in values]


def _sqlite_number(value: Any, *, untyped: bool) -> Any:
    """``int`` o ``float`` si guardan el número exacto.

    Si no, en una columna sin tipo va como texto, que SQLite guarda como llega. En una entera se queda igual y la carga
    falla: SQLite pasaría ese texto a ``REAL`` y perdería cifras sin error.
    """
    if type(value) not in (int, decimal.Decimal):
        return value
    number = decimal.Decimal(value)
    if number.is_nan():
        return None  # como en una columna NUMERIC
    if number.is_finite() and number.adjusted() < 19 and number == int(number) and -(2**63) <= number < 2**63:
        return int(number)
    as_float = float(number)
    # Un desbordamiento da infinito, que no es igual al número.
    if decimal.Decimal(repr(as_float)) == number:
        return as_float
    return format(number, "f") if untyped else value


def _number_as_bytes(value: Any) -> Any:
    """Un número hacia un ``BLOB`` de SQLite, como los bytes de su texto: SQLAlchemy solo admite bytes (11.2.6)."""
    if isinstance(value, (bool, np.bool_)):
        return value
    if isinstance(value, decimal.Decimal) and value.is_nan():
        return None
    text = as_stored_text(value, "sqlite") if isinstance(value, (int, float, decimal.Decimal, np.number)) else value
    return text.encode() if isinstance(text, str) and not isinstance(value, str) else value


__all__: list[str] = ["TableCoercer", "TimezonePolicy", "has_timezone"]
