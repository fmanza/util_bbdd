"""Lectura de CSV y Excel sin interpretar los valores, para que el tipo lo decida la tabla destino (B-13, 9.5.0).

``pandas.read_csv`` y ``read_excel`` deducen los tipos del contenido: ``01234`` pasa a ser ``1234``, ``NA`` pasa a ser
nulo y un entero con huecos, ``float``. Aquí cada celda llega como está en el fichero y ``BulkCrud`` la convierte según
la columna (``ExecutionOptions.coerce_to_table``).
"""

from __future__ import annotations

import re

from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any, Literal

import pandas as pd

from util_bbdd._core.exceptions import InvalidArgumentError

TabularKind = Literal["csv", "excel"]

#: Nombre que pandas da a una columna repetida (``nombre.1``); también puede ser el del fichero.
_NUMBERED = re.compile(r"(.+)\.[0-9]+", re.DOTALL)

#: Textos que pandas toma por nulos, para ``ExecutionOptions.null_markers``: son NULL en las columnas numéricas, lógicas
#: y de fecha, y texto en las de texto.
DEFAULT_NULL_MARKERS: tuple[str, ...] = (
    "", "#N/A", "#N/A N/A", "#NA", "-1.#IND", "-1.#QNAN", "-NaN", "-nan", "1.#IND", "1.#QNAN", "<NA>", "N/A", "NA",
    "NULL", "NaN", "None", "n/a", "nan", "null",
)  # fmt: skip


def read_tabular(
    path: str | Path | pd.ExcelFile,
    kind: TabularKind = "csv",
    *,
    delimiter: str = ",",
    encoding: str = "utf-8-sig",
    compression: Literal["infer", "gzip"] | None = "infer",
    sheet: str | int = 0,
    excel_engine: Literal["openpyxl", "calamine"] | None = None,
    nrows: int | None = None,
) -> pd.DataFrame:
    """Lee un CSV o una hoja de Excel sin deducir tipos; solo la celda vacía es nula.

    CSV: todas las columnas son texto. Excel: cada celda conserva su tipo (texto, número, fecha, lógico).

    Si la cabecera repite un nombre, el ``DataFrame`` también (11.2.0): ``BulkCrud`` rechaza la carga si esa columna va a la
    tabla (``BULK_REPEATED_TARGET``). ``pandas`` la llamaría ``nombre.1`` y se ignoraría sin avisar.

    No valida el fichero: no limita su tamaño ni detecta la codificación o el separador. Si viene de un tercero,
    compruébalo antes.

    Args:
        path: Fichero. Con ``kind="excel"``, también un ``pandas.ExcelFile`` ya abierto (sin ``excel_engine``).
        kind: ``"csv"`` o ``"excel"``.
        delimiter: Separador del CSV.
        encoding: Codificación del CSV. Por defecto UTF-8, con o sin BOM.
        compression: Compresión del CSV; ``"infer"``: por la extensión.
        sheet: Nombre o posición de la hoja de Excel.
        excel_engine: Lector de Excel; ``None``: el de pandas para la extensión (``openpyxl`` en ``.xlsx``).
            ``"calamine"`` necesita el paquete ``python-calamine``.
        nrows: Leer solo las primeras filas.

    Returns:
        ``DataFrame`` para ``BulkCrud``.

    Raises:
        ValueError: Si ``kind`` no es ``"csv"`` ni ``"excel"``, o el fichero no se puede interpretar.
        InvalidArgumentError: ``TABULAR_EXTRA_FIELDS``: las filas del CSV tienen más campos que la cabecera (11.2.0).

    Example:
        >>> df = read_tabular("clientes.csv", delimiter=";")  # doctest: +SKIP
        >>> crud.bulk_insert_from_df(df, "clientes")  # doctest: +SKIP
    """
    if kind == "excel":
        options: dict[str, Any] = {
            "sheet_name": sheet,
            "engine": excel_engine,
            "dtype": object,
            "keep_default_na": False,
            "na_values": [""],
        }
        cells: pd.DataFrame = pd.read_excel(path, nrows=nrows, **options)
        cells.columns = _file_names(cells.columns, lambda: pd.read_excel(path, header=None, nrows=1, **options))
        return cells
    _check_csv(kind)
    if isinstance(path, pd.ExcelFile):
        raise InvalidArgumentError(
            "Un pandas.ExcelFile solo se puede leer con kind='excel'",
            code="OPTION_VALUE_INVALID",
            params={"option": "kind", "value": repr(kind), "supported": ["excel"]},
        )
    csv = _csv_options(delimiter, encoding, compression)
    frame = _same_fields(pd.read_csv(path, nrows=nrows, **csv))
    frame.columns = _file_names(frame.columns, lambda: pd.read_csv(path, header=None, nrows=1, **csv))
    return frame


def iter_tabular(
    path: str | Path,
    kind: TabularKind = "csv",
    *,
    chunk_rows: int = 50_000,
    delimiter: str = ",",
    encoding: str = "utf-8-sig",
    compression: Literal["infer", "gzip"] | None = "infer",
) -> Generator[pd.DataFrame]:
    """:func:`read_tabular` de un CSV por bloques de ``chunk_rows`` filas, sin cargarlo entero.

    Para ``BulkCrud.bulk_insert_from_chunks`` y las demás ``*_from_chunks``. Un CSV con solo la cabecera da un bloque
    vacío con sus columnas. Un Excel no se puede leer por bloques: usa :func:`read_tabular`.

    Raises:
        ValueError: Si ``kind`` no es ``"csv"`` o el fichero no se puede interpretar.
        InvalidArgumentError: ``TABULAR_EXTRA_FIELDS``, como :func:`read_tabular`.
    """
    _check_csv(kind)
    options = _csv_options(delimiter, encoding, compression)
    with pd.read_csv(path, chunksize=chunk_rows, **options) as reader:
        names: pd.Index[Any] | None = None
        for frame in reader:
            _same_fields(frame)
            if names is None:
                names = _file_names(frame.columns, lambda: pd.read_csv(path, header=None, nrows=1, **options))
            frame.columns = names
            yield frame


def _file_names(columns: pd.Index[Any], read_header: Callable[[], pd.DataFrame]) -> pd.Index[Any]:
    """``columns`` con los nombres repetidos del fichero, sin el número que les añade pandas.

    Solo vuelve a leer la cabecera si algún nombre puede ser de esos: ``nombre.1`` también puede venir en el fichero.
    """
    known = {str(name) for name in columns}
    if not any((match := _NUMBERED.fullmatch(str(name))) and match.group(1) in known for name in columns):
        return columns
    names = list(columns)
    for index, original in enumerate(read_header().iloc[0].tolist()[: len(names)]):
        match = _NUMBERED.fullmatch(str(names[index]))
        if match and str(names[index]) != str(original) and match.group(1) == str(original):
            names[index] = original
    restored: pd.Index[Any] = pd.Index(names)
    return restored


def _same_fields(frame: pd.DataFrame) -> pd.DataFrame:
    """``frame`` si sus filas no tienen más campos que la cabecera (G105 de util_bbdd_web, 11.2.0).

    Si los tiene la primera fila, pandas toma las primeras columnas por el índice y los demás valores quedan bajo el nombre
    de otra columna. ``index_col=False`` descartaría los que sobran. En las filas siguientes ya es un ``ParserError``.
    """
    if len(frame) and not isinstance(frame.index, pd.RangeIndex):
        header = len(frame.columns)
        fields = header + frame.index.nlevels
        raise InvalidArgumentError(
            f"La primera fila del CSV tiene {fields} campos y la cabecera, {header}: revisa el separador, las comillas y "
            "los separadores al final de línea",
            code="TABULAR_EXTRA_FIELDS",
            params={"header": header, "fields": fields},
        )
    return frame


def _check_csv(kind: str) -> None:
    if kind != "csv":
        raise InvalidArgumentError(
            f"kind no válido para esta lectura: {kind!r}",
            code="OPTION_VALUE_INVALID",
            params={"option": "kind", "value": repr(kind), "supported": ["csv"]},
        )


def _csv_options(delimiter: str, encoding: str, compression: str | None) -> dict[str, Any]:
    return {
        "sep": delimiter,
        "encoding": encoding,
        "compression": compression,
        "dtype": str,
        "keep_default_na": False,
        "na_values": [""],
    }


__all__: list[str] = ["DEFAULT_NULL_MARKERS", "TabularKind", "iter_tabular", "read_tabular"]
