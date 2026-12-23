"""Escritor común de tablas en hojas de Excel: cabecera, ancho, fila fija, autofiltro y corte de textos largos (9.12.0).

Lo usan los libros nuevos (plan de migración y vista previa del volcado) y la hoja de comentarios de la comparación. Los
informes anteriores conservan su propio código y solo toman de aquí :func:`add_autofilter`.

Trabaja siempre sobre ``SafeWorkbook``: quita los caracteres de control y guarda como texto lo que parezca una fórmula.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import ClassVar, Final

from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from .export_safety import SafeWorkbook
from .i18n import Translator

#: Caracteres que admite una celda de Excel. openpyxl corta el resto sin avisar; :class:`SheetWriter` lo indica.
EXCEL_CELL_LIMIT: Final[int] = 32_767

CellValue = str | int | float | bool | None
"""Valor de una celda. ``bool`` sale como «Sí»/«No» y ``None`` deja la celda vacía."""


def add_autofilter(ws: Worksheet, *, columns: int, last_row: int, header_row: int = 1) -> None:
    """Pone el autofiltro en la tabla que empieza en ``header_row``; sin filas de datos no hace nada.

    El rango es explícito para que no entren las notas o tablas que haya debajo.

    Args:
        ws: Hoja.
        columns: Número de columnas de la tabla, desde la A.
        last_row: Última fila con datos.
        header_row: Fila de la cabecera.
    """
    if last_row > header_row:
        ws.auto_filter.ref = f"A{header_row}:{get_column_letter(columns)}{last_row}"


def _utf16_length(text: str) -> int:
    """Longitud en unidades UTF-16: un carácter fuera del plano básico (un emoji) ocupa dos."""
    return len(text) + sum(1 for char in text if char > "\uffff")


def fit_cell(text: str, notice: str) -> str:
    """``text`` si cabe en una celda; si no, su comienzo seguido de ``notice``, sin pasar de :data:`EXCEL_CELL_LIMIT`.

    La longitud se mide en unidades UTF-16, la medida más estricta: así el texto cabe se cuente como se cuente.
    """
    if len(text) <= EXCEL_CELL_LIMIT // 2 or _utf16_length(text) <= EXCEL_CELL_LIMIT:
        return text
    room = (EXCEL_CELL_LIMIT - _utf16_length(notice)) * 2
    return text.encode("utf-16-le", "surrogatepass")[:room].decode("utf-16-le", "ignore") + notice


class SheetWriter:
    """Añade hojas con una tabla al final de un libro.

    Args:
        workbook: Libro de destino.
        translator: Idioma de los textos propios («Sí», «Sin datos», aviso de texto cortado).
        header_fill: Color de la cabecera (ARGB).
    """

    _MIN_WIDTH: ClassVar[int] = 10
    _MAX_WIDTH: ClassVar[int] = 60

    def __init__(self, workbook: SafeWorkbook, translator: Translator, *, header_fill: str = "FF1E3A5F") -> None:
        self._wb = workbook
        self._yes: str = translator.t("_excel.yes")
        self._no: str = translator.t("_excel.no")
        self._empty: str = translator.t("_excel.empty")
        self._truncated: str = translator.t("_excel.truncated")
        # Un solo objeto por estilo: crearlos por celda es lo que más tarda en openpyxl.
        self._header_font = Font(bold=True, color="FFFFFFFF")
        self._header_fill = PatternFill("solid", fgColor=header_fill)
        self._header_align = Alignment(horizontal="center", vertical="center", wrap_text=True)
        self._wrap = Alignment(vertical="top", wrap_text=True)

    def add_table(
        self,
        title: str,
        headers: Sequence[str],
        rows: Iterable[Sequence[CellValue]],
        *,
        fills: Mapping[int, Mapping[str, str]] | None = None,
        wrap: Collection[int] = (),
        autofilter: bool = True,
    ) -> Worksheet:
        """Escribe ``rows`` en una hoja nueva con la cabecera fija y autofiltro.

        Args:
            title: Nombre de la hoja.
            headers: Cabeceras.
            rows: Filas, con un valor por cabecera. Sin ninguna, la hoja dice que no hay datos.
            fills: Color de fondo (ARGB) por columna (desde 0) y valor.
            wrap: Columnas (desde 0) cuyo texto se ajusta en varias líneas.
            autofilter: ``False`` en las hojas de concepto y valor.

        Returns:
            La hoja creada.
        """
        ws = self._wb.create_sheet(title)
        solid = {
            column: {value: PatternFill("solid", fgColor=color) for value, color in by_value.items()}
            for column, by_value in (fills or {}).items()
        }
        widths = [len(header) for header in headers]
        for column, header in enumerate(headers, 1):
            cell = ws.cell(row=1, column=column, value=header)
            cell.font = self._header_font
            cell.fill = self._header_fill
            cell.alignment = self._header_align
        ws.freeze_panes = "A2"

        last_row = 1
        for last_row, row in enumerate(rows, 2):
            for index, raw in enumerate(row):
                value = self._cell_value(raw)
                if value is None:
                    continue
                cell = ws.cell(row=last_row, column=index + 1, value=value)
                if index in wrap:
                    cell.alignment = self._wrap
                fill = solid[index].get(str(raw)) if index in solid else None
                if fill is not None:
                    cell.fill = fill
                widths[index] = max(widths[index], len(str(value)))
        if last_row == 1:
            ws.cell(row=2, column=1, value=self._empty).font = Font(italic=True)
            widths[0] = max(widths[0], len(self._empty))

        for column, width in enumerate(widths, 1):
            fitted = min(max(width + 2, self._MIN_WIDTH), self._MAX_WIDTH)
            ws.column_dimensions[get_column_letter(column)].width = fitted
        if autofilter:
            add_autofilter(ws, columns=len(headers), last_row=last_row)
        return ws

    def _cell_value(self, value: CellValue) -> str | int | float | None:
        if isinstance(value, bool):
            return self._yes if value else self._no
        if isinstance(value, str):
            return fit_cell(value, self._truncated) if value else None
        return value


def new_workbook() -> SafeWorkbook:
    """Libro seguro sin la hoja vacía con la que openpyxl los crea."""
    workbook = SafeWorkbook()
    if workbook.active is not None:
        workbook.remove(workbook.active)
    return workbook


__all__: list[str] = ["EXCEL_CELL_LIMIT", "CellValue", "SheetWriter", "add_autofilter", "fit_cell", "new_workbook"]
