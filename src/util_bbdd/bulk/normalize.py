"""
Módulo de normalización de datos para operaciones SQL.

Proporciona funciones para convertir tipos de datos de pandas/numpy a tipos
nativos de Python que son compatibles con drivers de bases de datos.

Este módulo maneja:
- Tipos escalares de numpy (np.int64, np.float64, etc.)
- Tipos de pandas (pd.Timestamp, pd.NA, etc.)
- Datos binarios (bytes, bytearray)
- JSON (dict, list)
- Strings (str, unicode, bytes decodificables)
- Valores nulos (None, pd.NA, np.nan, pd.NaT)

Versión: 3.0.0
Fecha: Febrero 2026
"""

import datetime
import decimal
import json
import math
import re
import uuid

from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import Any, Literal

import numpy as np
import pandas as pd

from pandas.api.extensions import ExtensionDtype

# La misma conversión que ``DataFrame.to_dict`` aplica a las columnas object y de tipo extensión (Int64, boolean, str,
# category, fechas con zona...). Se usa para que dataframe_to_sql_records sea idéntica a to_dict + normalizar.
from pandas.core.dtypes.cast import maybe_box_native  # type: ignore[attr-defined]  # no está en pandas-stubs
from sqlalchemy import JSON, Boolean, DateTime, Float, Integer, LargeBinary, String, Text

#: Familia del tipo de la columna de destino que decide la conversión de sus valores (L1.2, D-01): ``"binary"``,
#: ``"text"`` o ``"integer"``. Las demás columnas no llevan entrada y sus valores no cambian.
ColumnTarget = Literal["binary", "text", "integer", "uuid", "char1", "bits"]

#: Conversión de las columnas normalizadas de un ``DataFrame``: recibe el original y sus columnas (9.5.0).
ColumnsCoercer = Callable[[pd.DataFrame, list[list[Any]]], list[list[Any]]]

_ONE_MICROSECOND = datetime.timedelta(microseconds=1)


def _detect_type_from_sample(sample: Any) -> Any:
    """Detecta el tipo SQLAlchemy basado en una muestra de dato."""
    if isinstance(sample, (dict, list)):
        return JSON
    if isinstance(sample, (bytes, bytearray)):
        return LargeBinary
    return String(255)


def _get_string_type(series: pd.Series) -> Any:
    """Obtiene el tipo String apropiado según longitud máxima."""
    max_len: int = series.astype(str).str.len().max()
    if pd.isna(max_len):
        return String(255)
    return String(int(max_len) + 1) if max_len < 4000 else Text


def _detect_object_dtype(series: pd.Series) -> Any:
    """Detecta el tipo SQLAlchemy para dtype object."""
    for sample in series:
        try:
            if pd.isna(sample):
                continue
        except TypeError, ValueError:
            pass
        return _detect_type_from_sample(sample)
    return String(255)


def _detect_binary_or_string_dtype(series: pd.Series) -> Any:
    """Detecta tipo SQLAlchemy para tipos binarios o strings."""
    if len(series) == 0:
        return String(255)
    non_null = series.dropna()
    if non_null.empty:
        return String(255)
    primer = non_null.iloc[0]
    if isinstance(primer, bytes):
        return LargeBinary
    if isinstance(primer, str):
        return _get_string_type(series)
    return String(255)


def _is_bytes_dtype(dtype: Any) -> bool:
    """Compatibilidad: detecta bytes dtype con o sin is_bytes_dtype."""
    is_bytes = getattr(pd.api.types, "is_bytes_dtype", None)
    if callable(is_bytes):
        return bool(is_bytes(dtype))
    return getattr(dtype, "kind", None) in ["S", "V"]


def pandas_dtype_to_sqlalchemy(series: pd.Series) -> Any:
    """
    Convierte un tipo de datos de pandas a un tipo SQLAlchemy.

    Args:
        series: Serie de pandas para mapear su tipo

    Returns:
        Tipo SQLAlchemy correspondiente (Integer, String, JSON, etc.)

    Ejemplos:
        >>> import pandas as pd
        >>> s_int = pd.Series([1, 2, 3])
        >>> pandas_dtype_to_sqlalchemy(s_int)
        <class 'sqlalchemy.sql.sqltypes.Integer'>

        >>> s_str = pd.Series(['a', 'b', 'c'])
        >>> pandas_dtype_to_sqlalchemy(s_str)
        <class 'sqlalchemy.sql.sqltypes.String'>
    """
    dtype = series.dtype

    # Tipos numéricos y booleanos
    if pd.api.types.is_integer_dtype(dtype):
        return Integer
    if pd.api.types.is_float_dtype(dtype):
        return Float
    if pd.api.types.is_bool_dtype(dtype):
        return Boolean
    if pd.api.types.is_datetime64_any_dtype(dtype):
        return DateTime

    if pd.api.types.is_timedelta64_dtype(dtype):
        return String(255)

    # Tipos objeto y string específicos
    if pd.api.types.is_object_dtype(dtype):
        return _detect_object_dtype(series)

    if _is_bytes_dtype(dtype):
        return LargeBinary

    if pd.api.types.is_string_dtype(dtype):
        return _get_string_type(series)

    # Tipos binarios (numpy S/V) y unicode (U) no capturados por las ramas anteriores
    if series.dtype.kind in ["S", "V", "U"]:
        return _detect_binary_or_string_dtype(series)

    return String(255)


def iter_normalize_records(records: Sequence[dict[Any, Any]]) -> Iterator[dict[str, Any]]:
    """
    Procesa una secuencia de registros y los normaliza para SQL, devolviendo un iterador.

    Esta es una versión eficiente en memoria que procesa los registros uno a uno,
    ideal para conjuntos de datos muy grandes.

    Args:
        records: Secuencia de diccionarios con datos a normalizar

    Yields:
        Diccionarios con claves y valores normalizados para SQL

    Ejemplo:
        >>> records = [{'id': 1, 'name': 'Alice'}, {'id': 2, 'name': 'Bob'}]
        >>> list(iter_normalize_records(records))
        [{'id': 1, 'name': 'Alice'}, {'id': 2, 'name': 'Bob'}]
    """
    return ({str(k): normalize_sql_literal(v) for k, v in row.items()} for row in records)


def normalize_records_for_sql(records: Sequence[dict[Any, Any]]) -> list[dict[str, Any]]:
    """
    Normaliza una secuencia de registros para SQL, devolviendo una nueva lista materializada.

    Esta función consume más memoria que `iter_normalize_records` pero es compatible
    con operaciones que requieren una lista completa (ej. acceso por índice, múltiples pasadas).

    Args:
        records: Secuencia de diccionarios con datos a normalizar

    Returns:
        Nueva lista con registros normalizados

    Ejemplo:
        >>> records = [{'id': np.int64(1), 'name': 'Alice'}]
        >>> normalized = normalize_records_for_sql(records)
        >>> normalized[0]['id']
        1
    """
    return list(iter_normalize_records(records))


def dataframe_to_sql_records(
    df: pd.DataFrame,
    *,
    strip_strings: bool = True,
    targets: Mapping[str, ColumnTarget] | None = None,
    keep_nan: bool = False,
    coerce: ColumnsCoercer | None = None,
) -> list[dict[str, Any]]:
    """Registros normalizados para SQL a partir de un DataFrame, preparados por columnas.

    Produce exactamente lo mismo que ``normalize_records_for_sql(df.to_dict(orient="records"))`` (mismas claves, orden,
    valores y tipos Python), pero convierte en bloque las columnas numpy numéricas, booleanas y de fecha en lugar de
    pasar celda a celda por ``normalize_sql_literal``. P-03 (performance-audit de bulk): la preparación celda a celda
    era ~62 % del tiempo de un INSERT de 1M filas en SQLite.

    Args:
        df: DataFrame con las columnas a enviar.
        strip_strings: Si ``True`` (default), quita los espacios de los extremos de las cadenas, como
            ``normalize_sql_literal``. ``False`` las deja intactas (``dump``: copia fiel del origen, PD-05).
        targets: Familia del tipo de destino por columna (:data:`ColumnTarget`), que adapta los valores que el
            driver no convertiría: ``bytes`` sin decodificar hacia un binario, ``UUID`` y ``time`` a texto, ``UUID`` a
            16 bytes, ``timedelta`` a microsegundos hacia un entero (L1.2). ``None`` (default): sin adaptación.
        coerce: Conversión final de las columnas ya normalizadas al tipo del destino (9.5.0,
            ``TableCoercer.frame_columns``). ``None`` (default): sin conversión.

    Returns:
        Lista de diccionarios ``{str(columna): valor}``, uno por fila.
    """
    keys, columns = dataframe_to_sql_columns(
        df, strip_strings=strip_strings, targets=targets, keep_nan=keep_nan, coerce=coerce
    )
    # Sin columnas, zip() no produce filas: igual que to_dict, que devuelve [] aunque haya filas.
    return [dict(zip(keys, row, strict=True)) for row in zip(*columns, strict=True)]


def dataframe_to_sql_columns(
    df: pd.DataFrame,
    *,
    strip_strings: bool = True,
    targets: Mapping[str, ColumnTarget] | None = None,
    keep_nan: bool = False,
    coerce: ColumnsCoercer | None = None,
) -> tuple[list[str], list[list[Any]]]:
    """Los mismos valores que :func:`dataframe_to_sql_records`, por columnas y sin construir un diccionario por fila.

    P-34 (performance-audit de serialización SQL 2026-09-25): la generación de SQL renderiza por columnas, así que el
    diccionario por fila solo se construía para volver a leerlo.

    Returns:
        ``(claves, columnas)``: ``str(columna)`` de cada columna y la lista de valores normalizados de cada una, en el
        orden del DataFrame (con los nombres repetidos que tenga).

    Con ``keep_nan=True`` los ``NaN`` de ``float`` del DataFrame vuelven a su sitio tras la normalización, que los
    convierte en ``None`` (``DumpConfig.nan_policy="keep"``, 9.1.0).
    """
    keys: list[str] = [str(column) for column in df.columns]
    targets = targets or {}
    columns = [_normalize_column(df.iloc[:, index], strip_strings, targets.get(key)) for index, key in enumerate(keys)]
    if coerce is not None:
        columns = coerce(df, columns)
    if keep_nan:
        columns = [_restore_nan(list(df.iloc[:, index]), column) for index, column in enumerate(columns)]
    return keys, columns


def _restore_nan(original: list[Any], normalized: list[Any]) -> list[Any]:
    """Devuelve a ``normalized`` los ``NaN`` de ``float`` de ``original`` (``keep_nan``); sin ``NaN``, la misma lista."""
    positions = [i for i, value in enumerate(original) if isinstance(value, (float, np.floating)) and math.isnan(value)]
    if not positions:
        return normalized
    restored = list(normalized)
    for i in positions:
        restored[i] = float("nan")
    return restored


def _normalize_column(series: pd.Series, strip_strings: bool = True, target: ColumnTarget | None = None) -> list[Any]:
    """Valores normalizados de una columna, idénticos a los de ``to_dict`` + ``normalize_sql_literal``.

    Con ``strip_strings=False`` las cadenas ``str`` se dejan como están en lugar de aplicarles ``strip()``. Con
    ``target`` (L1.2), se adaptan al destino las columnas object y de extensión, y las ``bool`` hacia un texto de longitud
    1 (11.1.0): las demás numpy no tienen valores que adaptar.
    """
    dtype = series.dtype
    if isinstance(dtype, np.dtype) and dtype.kind in "iub":
        # int/uint/bool numpy: to_dict ya da int/bool nativos y normalize_sql_literal los devuelve tal cual.
        # Variable anotada: con numpy 2.5 ``tolist()`` está tipado como ``Any`` (no-any-return en mypy).
        native: list[Any] = series.to_numpy().tolist()
        # BK-13 (11.1.0): en un texto de longitud 1, '1'/'0' como con nulos o con la dtype ``boolean``
        return _adapt_values(native, target) if dtype.kind == "b" and target == "char1" else native
    if isinstance(dtype, np.dtype) and dtype.kind == "f":
        # float numpy: float nativo; NaN → None (pd.isna en normalize_sql_literal).
        return _normalize_float_values(series.to_numpy().tolist())
    if pd.api.types.is_datetime64_any_dtype(dtype):
        # Fechas (sin y con zona): series.dt.to_pydatetime() devuelve datetime.datetime (o timezone-aware),
        # y pd.NaT se normaliza a None. Usamos .dt en lugar de series.array para evitar el acceso no tipado
        # a ExtensionArray.to_pydatetime() que reporta el analizador estático.
        datetimes = list(series.dt.to_pydatetime())
        return [None if value is pd.NaT else value for value in datetimes]
    if dtype == np.dtype(object) or isinstance(dtype, pd.StringDtype):
        # P-33 (performance-audit de serialización SQL): ``to_numpy(dtype=object)`` da los mismos objetos que
        # ``list(series)`` y es ~12 veces más rápido con la dtype ``str`` respaldada por pyarrow.
        values: list[Any] = list(series.to_numpy(dtype=object))
        if target == "binary":  # también la dtype ``str``: un texto UUID va como sus 16 bytes (9.3.0)
            return _normalize_binary_values(values, strip_strings)
        if target == "bits":  # 9.3.0: la cadena de bits de PostgreSQL va como entero a BIT(n) de MariaDB/MySQL
            return _adapt_values(_normalize_values(values, box=True, strip_strings=strip_strings), target)
        text: list[Any] | None = _normalize_text_values(values, strip_strings)
        if text is not None:
            return text
        if dtype == np.dtype(object) and _is_passthrough(values):
            return _adapt_values(values, target)
        return _adapt_values(_normalize_values(values, box=True, strip_strings=strip_strings), target)
    return _adapt_values(
        _normalize_values(list(series), box=isinstance(dtype, ExtensionDtype), strip_strings=strip_strings), target
    )


def _normalize_binary_values(values: list[Any], strip_strings: bool = True) -> list[Any]:
    """Valores de una columna object con destino binario (L1.2): los ``bytes`` se envían sin decodificar.

    ``normalize_sql_literal`` decodifica a ``str`` los ``bytes`` que son UTF-8 válido y ``restore_binary_values`` los
    volvía a codificar después: dos copias de cada valor, el coste principal con BLOB grandes. ``bytearray`` y
    ``memoryview`` → ``bytes``; ``UUID``, y desde 9.3.0 su texto canónico (``8-4-4-4-12``, el ``UUID`` de MariaDB),
    → sus 16 bytes; el resto de ``str`` como en el resto de columnas (``restore_binary_values`` la codifica después);
    el resto (nulos, numpy…) como ``normalize_sql_literal``.
    """
    result: list[Any] = []
    for value in values:
        kind = type(value)
        if kind is bytes or value is None:
            result.append(value)
        elif kind is bytearray or kind is memoryview:
            result.append(bytes(value))
        elif isinstance(value, uuid.UUID):
            result.append(value.bytes)
        elif isinstance(value, str):
            text = value.strip() if strip_strings else str(value)
            result.append(uuid.UUID(text).bytes if _UUID_TEXT.fullmatch(text) else text)
        else:
            result.append(normalize_sql_literal(maybe_box_native(value)))
    return result


def _uuid_from_bytes(value: Any) -> Any:
    """16 bytes (``RAW(16)``, ``BINARY(16)``) → texto del UUID (orden RFC 4122); otro valor, tal cual."""
    return str(uuid.UUID(bytes=bytes(value))) if isinstance(value, (bytes, bytearray)) and len(value) == 16 else value


#: Texto canónico de un UUID (``8-4-4-4-12``, sin llaves).
_UUID_TEXT = re.compile(r"[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}")


def _uuid_to_bytes(value: Any) -> Any:
    """``UUID``, o su texto canónico (``8-4-4-4-12``), → sus 16 bytes.

    El texto es el ``UUID`` de MariaDB y el ``UNIQUEIDENTIFIER`` de pyodbc y mssql-python (9.3.0, C-12 de R-0); en
    una columna binaria fallaría igual, porque no es hexadecimal.
    """
    if isinstance(value, uuid.UUID):
        return value.bytes
    if isinstance(value, str) and _UUID_TEXT.fullmatch(value):
        return uuid.UUID(value).bytes
    return value


def _bool_to_char(value: Any) -> Any:
    """Booleano → ``'1'``/``'0'`` (``CHAR(1)``)."""
    return ("1" if value else "0") if isinstance(value, (bool, np.bool_)) else value


#: Cadena de bits (``BIT(n)`` de PostgreSQL): solo ``0`` y ``1``.
_BIT_STRING = re.compile(r"[01]+")


def _bits_to_int(value: Any) -> Any:
    """Cadena de bits → entero (``'10100101'`` → 165), que es lo que acepta ``BIT(n)`` de MariaDB/MySQL (9.3.0).

    psycopg entrega el ``BIT(n)`` de PostgreSQL como texto; MariaDB/MySQL lo rechazaban (error 1406). Otro valor, tal
    cual.
    """
    return int(value, 2) if isinstance(value, str) and _BIT_STRING.fullmatch(value) else value


def _timedelta_to_micros(value: Any) -> Any:
    """``timedelta`` → microsegundos (entero)."""
    return value // _ONE_MICROSECOND if isinstance(value, datetime.timedelta) else value


def _timedelta_to_text(value: Any) -> Any:
    """``timedelta`` → duración ISO 8601 (``P1DT2H3M4.5S``, ``-P0DT0H0M1S``); hasta 28 caracteres."""
    if not isinstance(value, datetime.timedelta):
        return value
    micros = value // _ONE_MICROSECOND
    sign, micros = ("-" if micros < 0 else ""), abs(micros)
    days, micros = divmod(micros, 86_400_000_000)
    hours, micros = divmod(micros, 3_600_000_000)
    minutes, micros = divmod(micros, 60_000_000)
    seconds, micros = divmod(micros, 1_000_000)
    second_text = f"{seconds}.{micros:06d}".rstrip("0") if micros else str(seconds)
    return f"{sign}P{days}DT{hours}H{minutes}M{second_text}S"


#: Conversiones de valores por nombre (9.1.0, TY-13 C). ``TypeChoice.value_adapters`` de ``migrate`` usa estos
#: nombres; :func:`_adapt_values` las aplica según la familia del tipo de la columna destino.
VALUE_ADAPTERS: dict[str, Callable[[Any], Any]] = {
    "uuid_from_bytes": _uuid_from_bytes,
    "uuid_to_bytes": _uuid_to_bytes,
    "bool_to_char": _bool_to_char,
    "timedelta_to_micros": _timedelta_to_micros,
    "timedelta_to_text": _timedelta_to_text,
}


def _text_value(value: Any) -> Any:
    if isinstance(value, uuid.UUID):
        return str(value)
    if type(value) is datetime.time:
        return value.isoformat()
    return _timedelta_to_text(value)


def _adapt_values(values: list[Any], target: ColumnTarget | None) -> list[Any]:
    """Convierte los valores que el driver no aceptaría en una columna de la familia ``target`` (L1.2, D-01).

    - ``"text"``: ``UUID`` → ``str``; ``time`` → ISO 8601 (``oracledb`` rechaza los dos); ``timedelta`` → duración
      ISO 8601 (9.1.0).
    - ``"char1"`` (texto de longitud 1, 9.1.0): lo de ``"text"`` y booleano → ``'1'``/``'0'``.
    - ``"binary"``: ``UUID`` → 16 bytes.
    - ``"integer"``: ``timedelta`` → microsegundos.
    - ``"uuid"`` (9.1.0): 16 bytes → UUID.
    - ``"bits"`` (9.3.0, ``BIT(n)`` de MariaDB/MySQL): cadena de bits → entero.

    El resto de valores no cambia. Sin ``target``, devuelve ``values`` tal cual.
    """
    if target == "text":
        return [_text_value(value) for value in values]
    if target == "char1":
        return [_text_value(_bool_to_char(value)) for value in values]
    if target == "binary":
        return [_uuid_to_bytes(value) for value in values]
    if target == "integer":
        return [_timedelta_to_micros(value) for value in values]
    if target == "uuid":
        return [_uuid_from_bytes(value) for value in values]
    if target == "bits":
        return [_bits_to_int(value) for value in values]
    return values


def key_column_as_inserted(series: pd.Series, target: ColumnTarget | None, strip_strings: bool = True) -> list[Any]:
    """Valores de una clave tal como los guardó el INSERT, con su misma conversión (BK-05, 10.6.0).

    El DELETE no pasa por :func:`dataframe_to_sql_records`: un ``UUID`` hacia ``BINARY(16)`` llegaba al driver como texto,
    y MySQL borraba 0 filas sin error.
    """
    values = _normalize_column(series, strip_strings, target)
    if target == "binary":  # como restore_binary_values en el INSERT
        return [value.encode("utf-8") if isinstance(value, str) else value for value in values]
    return values


def _normalize_float_values(values: list[Any]) -> list[Any]:
    """Normaliza valores float de numpy, convirtiendo NaN en None."""
    return [None if isinstance(value, (float, np.floating)) and math.isnan(value) else value for value in values]


def _normalize_values(values: list[Any], *, box: bool, strip_strings: bool = True) -> list[Any]:
    """Camino general, celda a celda; ``box`` aplica antes ``maybe_box_native`` (columnas object y de extensión)."""
    if box:
        values = [maybe_box_native(value) for value in values]
    if not strip_strings:
        # A3 (audit-code 2026-09-26): isinstance para no recortar subclases de str (numpy.str_); se envían como str.
        return [str(value) if isinstance(value, str) else normalize_sql_literal(value) for value in values]
    return [normalize_sql_literal(value) for value in values]


def _normalize_text_values(values: list[Any], strip_strings: bool = True) -> list[Any] | None:
    """Vía rápida (P-33) para columnas solo de ``str`` y nulos: lo mismo que ``normalize_sql_literal`` celda a celda.

    ``str`` → ``strip()`` (o intacta con ``strip_strings=False``); ``None``, ``pd.NA`` y ``NaN`` (``float``) → ``None``.
    Devuelve ``None`` si hay cualquier otro valor (incluidas subclases de ``str`` como ``np.str_``) para que la columna
    siga el camino general.
    """
    for value in values:
        if type(value) is str or value is None or value is pd.NA:
            continue
        if type(value) is not float or not math.isnan(value):
            return None
    if not strip_strings:
        return [value if type(value) is str else None for value in values]
    return [value.strip() if type(value) is str else None for value in values]


# Tipos que ``normalize_sql_literal`` (tras ``maybe_box_native``) devuelve sin cambios. Comparación por tipo exacto: una
# subclase (p. ej. ``pd.Timestamp``, que hereda de ``datetime``) sigue el camino general.
_PASSTHROUGH_TYPES: frozenset[type] = frozenset(
    {int, bool, datetime.datetime, datetime.date, datetime.time, datetime.timedelta}
)


def _is_passthrough(values: list[Any]) -> bool:
    """Vía rápida para columnas object cuyos valores ``normalize_sql_literal`` devuelve tal cual.

    PD-05 (performance-audit de dump 2026-09-25): ``dump`` construye los chunks con ``dtype=object`` para no perder
    precisión (enteros con NULL, ``Decimal``); sin esta vía, esas columnas pasaban celda a celda por el camino general.
    Acepta ``None``, ``float`` y ``Decimal`` que no sean NaN y los tipos de ``_PASSTHROUGH_TYPES``. Cualquier otro valor
    (``str``, ``bytes``, ``pd.NA``, NaN, tipos numpy…) hace que la columna siga el camino general.
    """
    for value in values:
        kind = type(value)
        if value is None or kind in _PASSTHROUGH_TYPES:
            continue
        if kind is float and not math.isnan(value):
            continue
        if kind is decimal.Decimal and not value.is_nan():
            continue
        return False
    return True


def _decode_bytes_to_string(value: bytes | bytearray | memoryview) -> str | bytes:
    """Intenta decodificar bytes a string UTF-8, retorna bytes si falla."""
    raw: bytes = bytes(value) if not isinstance(value, bytes) else value
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError, AttributeError, TypeError:
        return raw


def _convert_numpy_scalar(value: np.generic) -> Any:
    """Convierte tipos escalares de numpy a tipos nativos Python."""
    if isinstance(value, np.bool_):
        return bool(value)
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        return float(value)
    return value.item()


def normalize_sql_literal(value: Any) -> Any:
    """
    Normaliza un valor para su inserción segura en una consulta SQL.

    Convierte tipos de datos de pandas/numpy a tipos nativos de Python
    que son compatibles con los drivers de BBDD (a través de SQLAlchemy).

    Args:
        value: Valor a normalizar de cualquier tipo

    Returns:
        Valor normalizado compatible con SQL

    Maneja:
        - Tipos de Numpy escalares (np.int64, np.float64, np.bool_, etc.)
        - Tipos de Pandas (pd.Timestamp, pd.NA, pd.Categorical)
        - Strings (str, bytes decodificables, Unicode)
        - Binarios (bytes, bytearray, np.ndarray)
        - JSON (dict, list)
        - Nulos (None, pd.NA, np.nan, pd.NaT)

    Ejemplo:
        >>> import numpy as np
        >>> normalize_sql_literal(np.int64(42))
        42

        >>> normalize_sql_literal(pd.Timestamp('2026-02-06'))
        datetime.datetime(2026, 2, 6, 0, 0)

        >>> normalize_sql_literal({'key': 'value'})
        '{"key": "value"}'

        >>> normalize_sql_literal(None)
        None
    """
    # Tipos no escalares: list, dict, array
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, default=str)

    if isinstance(value, np.ndarray):
        return value.tobytes()

    # Strings y bytes (manejo especial)
    if isinstance(value, (bytes, bytearray)):
        return _decode_bytes_to_string(value)

    if isinstance(value, str):
        return value.strip() if value else value

    # Tipos de Pandas
    if isinstance(value, pd.Categorical):
        return str(value) if pd.notna(value) else None

    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime()

    if isinstance(value, pd.Timedelta):
        return value.to_pytimedelta()

    # Manejo de nulos
    try:
        if pd.isna(value):
            return None
    except TypeError, ValueError:
        pass

    # Tipos de Numpy escalares
    if isinstance(value, np.generic):
        return _convert_numpy_scalar(value)

    # Retorna el valor si no necesita conversión
    return value
