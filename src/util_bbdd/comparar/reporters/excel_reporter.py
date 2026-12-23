"""Reporter de SchemaDiff en formato Excel usando openpyxl."""

from __future__ import annotations

import logging

from typing import TYPE_CHECKING, ClassVar

from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from util_bbdd._core.excel_sheets import SheetWriter, add_autofilter
from util_bbdd._core.export_safety import SafeWorkbook
from util_bbdd._core.i18n import Translator

if TYPE_CHECKING:
    from pathlib import Path

    from openpyxl import Workbook
    from openpyxl.cell import Cell
    from openpyxl.worksheet.worksheet import Worksheet

    from util_bbdd.comparar.models import RoutineDiff, SchemaDiff, TableDiff, ViewDiff

from ._base import (
    DdlNormalizer,
    DiffSummary,
    build_diff_summary,
    definition_texts,
    localized_summary,
    not_compared_texts,
    status_labels,
)


class ExcelDiffReporter:
    """Genera un reporte Excel del SchemaDiff con hojas por categoría.

    Implementa ``DiffReporterProtocol``.

    Estructura del libro:
    - **Resumen**: tarjeta de metadatos y contadores globales.
    - **Tablas**: fila por tabla con estado y conteo de sub-diferencias.
    - **Columnas**: detalle de diferencias de columna por tabla.
    - **Índices**: detalle de diferencias de índice.
    - **ForeignKeys**: detalle de diferencias de FK.
    - **Vistas**: diferencias de vistas.
    - **Rutinas**: diferencias de rutinas.
    - **Restricciones** y **No comparado** (9.8.0), si hay alguna.
    - **Comentarios** (10.0.0), la última y solo si hay alguna diferencia: comentario en el origen y en el destino.

    Las hojas con una fila por diferencia llevan autofiltro (10.0.0).

    Args:
        translator: Idioma de los textos (hojas, cabeceras, estados); por defecto, español (5.10.0).
    """

    # Paleta de colores por estado (ARGB sin '#')
    _FILL_ADDED: ClassVar[str] = "FFD1FAE5"  # verde claro
    _FILL_REMOVED: ClassVar[str] = "FFFEE2E2"  # rojo claro
    _FILL_MODIFIED: ClassVar[str] = "FFFEF3C7"  # ámbar claro
    _FILL_HEADER: ClassVar[str] = "FF1E3A5F"  # azul oscuro
    _FONT_HEADER: ClassVar[Font] = Font(bold=True, color="FFFFFFFF")
    _ALIGN_CENTER: ClassVar[Alignment] = Alignment(horizontal="center", vertical="center", wrap_text=True)
    _ALIGN_LEFT: ClassVar[Alignment] = Alignment(horizontal="left", vertical="center", wrap_text=True)
    _STATUS_FILL: ClassVar[dict[str, str]] = {
        "added": "FFD1FAE5",
        "removed": "FFFEE2E2",
        "modified": "FFFEF3C7",
    }

    def __init__(self, *, translator: Translator | None = None) -> None:
        """Inicializa ExcelDiffReporter con logger e idioma de salida."""
        self.logger: logging.Logger = logging.getLogger(__name__)
        self._tr: Translator = translator or Translator()
        self._status: dict[str, str] = status_labels(self._tr)

    def _t(self, key: str, /, **params: object) -> str:
        """Texto ``comparar.<key>`` en el idioma de salida."""
        return self._tr.t(f"comparar.{key}", **params)

    def _yes_no(self, value: object) -> str:
        """``Sí``/``No`` en el idioma de salida."""
        return self._t("value.yes") if value else self._t("value.no")

    def render(self, diff: SchemaDiff, output: Path) -> Path:
        """Genera el fichero ``.xlsx`` en la ruta indicada.

        Args:
            diff: Resultado de la comparación de esquemas.
            output: Ruta completa del fichero ``.xlsx`` a generar.

        Returns:
            La ruta del fichero generado.
        """
        output.parent.mkdir(parents=True, exist_ok=True)
        summary: DiffSummary = build_diff_summary(diff)

        # SafeWorkbook: etiquetas, comentarios y DDL del catálogo sin caracteres de control ni fórmulas.
        wb = SafeWorkbook()
        if wb.active is not None:
            wb.remove(wb.active)

        self._add_summary_sheet(wb, diff, summary)
        if diff.table_diffs:
            self._add_tables_sheet(wb, diff.table_diffs)
            self._add_columns_sheet(wb, diff.table_diffs)
            self._add_indices_sheet(wb, diff.table_diffs)
            self._add_fk_sheet(wb, diff.table_diffs)
            if any(td.constraint_diffs for td in diff.table_diffs):
                self._add_constraints_sheet(wb, diff.table_diffs)
        if diff.view_diffs:
            self._add_views_sheet(wb, diff.view_diffs)
        if diff.routine_diffs:
            self._add_routines_sheet(wb, diff.routine_diffs)
        if diff.not_compared:
            self._add_not_compared_sheet(wb, diff)
        if any(td.comment_diffs for td in diff.table_diffs):
            self._add_comments_sheet(wb, diff.table_diffs)

        wb.save(output)
        self.logger.info("Excel diff report generado: %s", output)
        return output

    # ------------------------------------------------------------------
    # Helpers de formato
    # ------------------------------------------------------------------

    def _header_row(self, ws: Worksheet, headers: list[str], row: int = 1) -> None:
        """Rellena una fila de cabecera con estilo de encabezado."""
        for col_idx, title in enumerate(headers, 1):
            cell: Cell = ws.cell(row=row, column=col_idx, value=title)
            cell.font = self._FONT_HEADER
            cell.fill = PatternFill("solid", fgColor=self._FILL_HEADER)
            cell.alignment = self._ALIGN_CENTER

    def _get_status_fill(self, status: str) -> PatternFill:
        """Devuelve el relleno de color correspondiente al estado."""
        fg_color: str = self._STATUS_FILL.get(status, "FFFFFFFF")
        return PatternFill("solid", fgColor=fg_color)

    @staticmethod
    def _autofit(ws: Worksheet, min_width: int = 10, max_width: int = 60) -> None:
        """Ajusta el ancho de columnas al contenido."""
        for col in ws.columns:
            max_len: int = max((len(str(cell.value or "")) for cell in col), default=min_width)
            width: int = min(max(max_len + 2, min_width), max_width)
            col_idx: int | None = col[0].column
            if col_idx is not None:
                ws.column_dimensions[get_column_letter(col_idx)].width = width

    # ------------------------------------------------------------------
    # Hojas del libro
    # ------------------------------------------------------------------

    def _add_summary_sheet(self, wb: Workbook, diff: SchemaDiff, summary: object) -> None:
        ws: Worksheet = wb.create_sheet(self._t("sheet.summary"))
        ws.freeze_panes = "A2"

        meta: list[tuple[str, str]] = [
            (self._t("label.source"), diff.source_label),
            (self._t("label.target"), diff.target_label),
            (self._t("meta.tables_added"), str(summary.tables_added)),  # type: ignore[attr-defined]
            (self._t("meta.tables_removed"), str(summary.tables_removed)),  # type: ignore[attr-defined]
            (self._t("meta.tables_modified"), str(summary.tables_modified)),  # type: ignore[attr-defined]
            (self._t("meta.views_with_diff"), str(summary.total_views)),  # type: ignore[attr-defined]
            (self._t("meta.routines_with_diff"), str(summary.total_routines)),  # type: ignore[attr-defined]
            (self._t("meta.has_differences"), self._yes_no(summary.has_differences)),  # type: ignore[attr-defined]
        ]
        if diff.summary:
            meta.append((self._t("meta.summary"), localized_summary(diff, self._tr)))

        self._header_row(ws, [self._t("label.concept"), self._t("label.value")])
        for row_idx, (key, val) in enumerate(meta, 2):
            ws.cell(row=row_idx, column=1, value=key).alignment = self._ALIGN_LEFT
            ws.cell(row=row_idx, column=2, value=val).alignment = self._ALIGN_LEFT

        self._autofit(ws)

    def _add_tables_sheet(self, wb: Workbook, table_diffs: tuple[TableDiff, ...]) -> None:
        ws: Worksheet = wb.create_sheet(self._t("sheet.tables"))
        ws.freeze_panes = "A2"
        self._header_row(
            ws,
            [
                self._t("col.table"),
                self._t("col.status"),
                self._t("col.cols_diff"),
                self._t("col.indexes_diff"),
                self._t("col.fks_diff"),
                self._t("col.comments_diff"),
                self._t("col.constraints_diff"),
            ],
        )

        for row_idx, td in enumerate(table_diffs, 2):
            ws.cell(row=row_idx, column=1, value=td.table_name).alignment = self._ALIGN_LEFT
            estado_cell: Cell = ws.cell(row=row_idx, column=2, value=self._status.get(td.status, td.status))
            estado_cell.fill = self._get_status_fill(td.status)
            estado_cell.alignment = self._ALIGN_CENTER
            ws.cell(row=row_idx, column=3, value=len(td.column_diffs)).alignment = self._ALIGN_CENTER
            ws.cell(row=row_idx, column=4, value=len(td.index_diffs)).alignment = self._ALIGN_CENTER
            ws.cell(row=row_idx, column=5, value=len(td.fk_diffs)).alignment = self._ALIGN_CENTER
            ws.cell(row=row_idx, column=6, value=len(td.comment_diffs)).alignment = self._ALIGN_CENTER
            ws.cell(row=row_idx, column=7, value=len(td.constraint_diffs)).alignment = self._ALIGN_CENTER

        self._autofit(ws)
        add_autofilter(ws, columns=ws.max_column, last_row=ws.max_row)

    def _add_columns_sheet(self, wb: Workbook, table_diffs: tuple[TableDiff, ...]) -> None:
        ws: Worksheet = wb.create_sheet(self._t("sheet.columns"))
        ws.freeze_panes = "A2"
        self._header_row(
            ws,
            [
                self._t("col.table"),
                self._t("col.table_status"),
                self._t("col.column"),
                self._t("col.attribute"),
                self._t("col.source_value"),
                self._t("col.target_value"),
            ],
        )

        row_idx = 2
        for td in table_diffs:
            for cd in td.column_diffs:
                ws.cell(row=row_idx, column=1, value=td.table_name).alignment = self._ALIGN_LEFT
                estado_cell: Cell = ws.cell(row=row_idx, column=2, value=self._status.get(td.status, td.status))
                estado_cell.fill = self._get_status_fill(td.status)
                estado_cell.alignment = self._ALIGN_CENTER
                ws.cell(row=row_idx, column=3, value=cd.column_name).alignment = self._ALIGN_LEFT
                ws.cell(row=row_idx, column=4, value=cd.attribute).alignment = self._ALIGN_LEFT
                ws.cell(row=row_idx, column=5, value=cd.source_value).alignment = self._ALIGN_LEFT
                ws.cell(row=row_idx, column=6, value=cd.target_value).alignment = self._ALIGN_LEFT
                row_idx += 1

        self._autofit(ws)
        add_autofilter(ws, columns=ws.max_column, last_row=ws.max_row)

    def _add_indices_sheet(self, wb: Workbook, table_diffs: tuple[TableDiff, ...]) -> None:
        ws: Worksheet = wb.create_sheet(self._t("sheet.indexes"))
        ws.freeze_panes = "A2"
        self._header_row(
            ws,
            [
                self._t("col.table"),
                self._t("col.index"),
                self._t("col.status"),
                self._t("col.source_cols"),
                self._t("col.target_cols"),
                self._t("col.source_unique"),
                self._t("col.target_unique"),
            ],
        )

        row_idx = 2
        for td in table_diffs:
            for idx in td.index_diffs:
                ws.cell(row=row_idx, column=1, value=td.table_name).alignment = self._ALIGN_LEFT
                ws.cell(row=row_idx, column=2, value=idx.index_name).alignment = self._ALIGN_LEFT
                estado_cell: Cell = ws.cell(row=row_idx, column=3, value=self._status.get(idx.status, idx.status))
                estado_cell.fill = self._get_status_fill(idx.status)
                estado_cell.alignment = self._ALIGN_CENTER
                ws.cell(row=row_idx, column=4, value=idx.source_text).alignment = self._ALIGN_LEFT
                ws.cell(row=row_idx, column=5, value=idx.target_text).alignment = self._ALIGN_LEFT
                ws.cell(row=row_idx, column=6, value=self._yes_no(idx.source_unique)).alignment = self._ALIGN_CENTER
                ws.cell(row=row_idx, column=7, value=self._yes_no(idx.target_unique)).alignment = self._ALIGN_CENTER
                row_idx += 1

        self._autofit(ws)
        add_autofilter(ws, columns=ws.max_column, last_row=ws.max_row)

    def _add_fk_sheet(self, wb: Workbook, table_diffs: tuple[TableDiff, ...]) -> None:
        ws: Worksheet = wb.create_sheet(self._t("sheet.foreign_keys"))
        ws.freeze_panes = "A2"
        self._header_row(
            ws,
            [
                self._t("col.table"),
                self._t("col.fk"),
                self._t("col.status"),
                self._t("col.source_cols"),
                self._t("col.source_ref_table"),
                self._t("col.target_cols_short"),
                self._t("col.target_ref_table"),
            ],
        )

        row_idx = 2
        for td in table_diffs:
            for fk in td.fk_diffs:
                ws.cell(row=row_idx, column=1, value=td.table_name).alignment = self._ALIGN_LEFT
                ws.cell(row=row_idx, column=2, value=fk.fk_name).alignment = self._ALIGN_LEFT
                estado_cell: Cell = ws.cell(row=row_idx, column=3, value=self._status.get(fk.status, fk.status))
                estado_cell.fill = self._get_status_fill(fk.status)
                estado_cell.alignment = self._ALIGN_CENTER
                ws.cell(row=row_idx, column=4, value=fk.source_columns).alignment = self._ALIGN_LEFT
                ws.cell(row=row_idx, column=5, value=fk.source_reference).alignment = self._ALIGN_LEFT
                ws.cell(row=row_idx, column=6, value=fk.target_columns).alignment = self._ALIGN_LEFT
                ws.cell(row=row_idx, column=7, value=fk.target_reference).alignment = self._ALIGN_LEFT
                row_idx += 1

        self._autofit(ws)
        add_autofilter(ws, columns=ws.max_column, last_row=ws.max_row)

    def _add_constraints_sheet(self, wb: Workbook, table_diffs: tuple[TableDiff, ...]) -> None:
        """CHECK y orden de la clave primaria (9.8.0)."""
        ws: Worksheet = wb.create_sheet(self._t("section.constraints"))
        ws.freeze_panes = "A2"
        columns = ("table", "type", "object", "status", "source_definition", "target_definition")
        self._header_row(ws, [self._t(f"col.{name}") for name in columns])
        row_idx = 2
        for td in table_diffs:
            for ck in td.constraint_diffs:
                values = (
                    td.table_name,
                    ck.constraint_type,
                    ck.constraint_name,
                    self._status.get(ck.status, ck.status),
                    ck.source_definition,
                    ck.target_definition,
                )
                for col_idx, value in enumerate(values, 1):
                    ws.cell(row=row_idx, column=col_idx, value=value).alignment = self._ALIGN_LEFT
                ws.cell(row=row_idx, column=4).fill = self._get_status_fill(ck.status)
                row_idx += 1
        self._autofit(ws)
        add_autofilter(ws, columns=ws.max_column, last_row=ws.max_row)

    def _add_not_compared_sheet(self, wb: Workbook, diff: SchemaDiff) -> None:
        """Lo que no se ha podido comparar (9.8.0)."""
        ws: Worksheet = wb.create_sheet(self._t("section.not_compared"))
        self._header_row(ws, [self._t("section.not_compared")])
        ws.cell(row=2, column=1, value=self._t("not_compared.note")).alignment = self._ALIGN_LEFT
        for row_idx, text in enumerate(not_compared_texts(diff, self._tr), 3):
            ws.cell(row=row_idx, column=1, value=text).alignment = self._ALIGN_LEFT
        self._autofit(ws)

    def _add_comments_sheet(self, wb: SafeWorkbook, table_diffs: tuple[TableDiff, ...]) -> None:
        """Comentarios distintos en el origen y en el destino (10.0.0)."""
        table_word = self._t("label.table_word")
        SheetWriter(wb, self._tr, header_fill=self._FILL_HEADER).add_table(
            self._t("section.comments"),
            [self._t(f"col.{name}") for name in ("object", "column", "source_comment", "target_comment")],
            (
                (cm.object_name, cm.column_name or f"({table_word})", cm.source_comment, cm.target_comment)
                for td in table_diffs
                for cm in td.comment_diffs
            ),
            wrap={2, 3},
        )

    def _add_views_sheet(self, wb: Workbook, view_diffs: tuple[ViewDiff, ...]) -> None:
        ws: Worksheet = wb.create_sheet(self._t("sheet.views"))
        ws.freeze_panes = "A2"
        self._header_row(
            ws,
            [
                self._t("col.view"),
                self._t("col.status"),
                self._t("col.source_definition"),
                self._t("col.target_definition"),
            ],
        )

        for row_idx, vd in enumerate(view_diffs, 2):
            ws.cell(row=row_idx, column=1, value=vd.view_name).alignment = self._ALIGN_LEFT
            estado_cell: Cell = ws.cell(row=row_idx, column=2, value=self._status.get(vd.status, vd.status))
            estado_cell.fill = self._get_status_fill(vd.status)
            estado_cell.alignment = self._ALIGN_CENTER
            src_ddl, tgt_ddl = definition_texts(
                vd.source_definition, vd.target_definition, DdlNormalizer.normalize_view_ddl
            )
            ws.cell(row=row_idx, column=3, value=src_ddl).alignment = self._ALIGN_LEFT
            ws.cell(row=row_idx, column=4, value=tgt_ddl).alignment = self._ALIGN_LEFT

        self._autofit(ws)
        add_autofilter(ws, columns=ws.max_column, last_row=ws.max_row)

    def _add_routines_sheet(self, wb: Workbook, routine_diffs: tuple[RoutineDiff, ...]) -> None:
        ws: Worksheet = wb.create_sheet(self._t("sheet.routines"))
        ws.freeze_panes = "A2"
        self._header_row(
            ws,
            [
                self._t("col.routine"),
                self._t("col.type"),
                self._t("col.status"),
                self._t("col.source_definition"),
                self._t("col.target_definition"),
            ],
        )

        for row_idx, rd in enumerate(routine_diffs, 2):
            ws.cell(row=row_idx, column=1, value=rd.routine_name).alignment = self._ALIGN_LEFT
            ws.cell(row=row_idx, column=2, value=rd.routine_type).alignment = self._ALIGN_CENTER
            estado_cell: Cell = ws.cell(row=row_idx, column=3, value=self._status.get(rd.status, rd.status))
            estado_cell.fill = self._get_status_fill(rd.status)
            estado_cell.alignment = self._ALIGN_CENTER
            src_ddl, tgt_ddl = definition_texts(
                rd.source_definition, rd.target_definition, DdlNormalizer.normalize_routine_ddl
            )
            ws.cell(row=row_idx, column=4, value=src_ddl).alignment = self._ALIGN_LEFT
            ws.cell(row=row_idx, column=5, value=tgt_ddl).alignment = self._ALIGN_LEFT

        self._autofit(ws)
        add_autofilter(ws, columns=ws.max_column, last_row=ws.max_row)
