"""Generador del informe Excel de auditoría para volcados de datos.

Genera un único fichero ``.xlsx`` con tres hojas fijas y hasta cinco opcionales, en este orden:
  - ``Auditoría Tablas``: volumetría origen vs. destino por tabla.
  - ``Tablas Faltantes``: tablas del origen sin correspondencia en destino.
  - ``Columnas Inexistentes``: columnas presentes en origen pero ausentes en destino.
  - ``Índices`` (opcional): índices secundarios deshabilitados y reconstruidos.
  - ``Auditoría Bulk`` (opcional): resumen del CSV de auditoría de ``bulk`` y contadores del volcado.
  - ``Secuencias PK`` (opcional): resincronización de los contadores de PK en destino.
  - ``Errores de Reactivación`` (opcional): fallo general al reactivar constraints en destino.
  - ``Condiciones del motor`` (opcional; ``DumpOrchestrator`` la pide siempre): ``EngineReadinessAdvisor`` de origen y
    destino.

Las hojas opcionales se añaden siempre al final, para no mover las demás. Los nombres de hoja y los textos fijos
salen del catálogo ``dump`` del idioma de ``DumpConfig.locale`` (5.10.0); arriba, los del español.
"""

from __future__ import annotations

import logging

from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import ClassVar

import openpyxl

from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from .._core.excel_sheets import add_autofilter
from .._core.exceptions import DumpReportError
from .._core.export_safety import SafeWorkbook
from .._core.i18n import Translator
from ..audit.readiness import ReadinessBlock, ReadinessSheetWriter
from ._constraints import ConstraintResult
from ._models import ConsistentReadMode, DumpAuditSummary, IndexActionResult, PKSyncResult, TableDumpResult


class DumpReporter:
    """Genera el informe Excel de auditoría de un volcado de datos.

    Genera un único fichero ``.xlsx`` con 3 hojas fijas y hasta 5 opcionales:

    - **Auditoría Tablas** (fija): volumetría origen vs. destino por tabla, estado, y
      sección de constraints con incidencia si aplica.
    - **Tablas Faltantes** (fija): tablas del origen que no existen en destino.
    - **Columnas Inexistentes** (fija): columnas presentes en origen pero ausentes en
      destino (omitidas de la carga).
    - **Índices** (opcional): índices secundarios deshabilitados/reconstruidos.
    - **Auditoría Bulk** (opcional): resumen del CSV de auditoría y contadores del volcado.
    - **Secuencias PK** (opcional): sincronización de contadores de PK en destino.
    - **Errores de Reactivación** (opcional): fallo general al reactivar constraints.
      Solo aparece si ``constraint_reactivation_error`` != None.
    - **Condiciones del motor** (opcional): condiciones de ejecución de origen y destino (``EngineReadinessAdvisor``).

    Las hojas opcionales se añaden siempre al final, para no mover las demás. Las que tienen una fila por tabla, columna o
    índice llevan autofiltro (10.0.0); en la primera no entra lo que va debajo de las tablas.
    """

    logger: ClassVar[logging.Logger] = logging.getLogger(__name__)

    # ------------------------------------------------------------------
    # Paleta de colores (ARGB)
    # ------------------------------------------------------------------

    _COL_HEADER_BLUE: ClassVar[str] = "FF4472C4"
    _COL_HEADER_ORANGE: ClassVar[str] = "FFED7D31"
    _COL_GREEN: ClassVar[str] = "FF92D050"
    _COL_RED: ClassVar[str] = "FFFF0000"
    _COL_YELLOW: ClassVar[str] = "FFFFFF00"
    _COL_ORANGE: ClassVar[str] = "FFFFC000"
    _COL_LIGHT_ORANGE: ClassVar[str] = "FFFCE4D6"
    _COL_WHITE_FONT: ClassVar[str] = "FFFFFFFF"
    _STATUS_BG: ClassVar[dict[str, str]] = {
        "success": "FF92D050",
        "error": "FFFF0000",
        "skipped": "FFFFFF00",
        "missing_target": "FFFFC000",
        "enabled": "FF92D050",
        "failed": "FFFF0000",
        "unverified": "FFFFFF00",
        "rebuilt": "FF92D050",
        "recreated": "FF92D050",
        "unsupported": "FFFFC000",
        "synced": "FF92D050",
        "no_rows": "FF92D050",
    }

    def __init__(self, output_dir: Path, translator: Translator | None = None) -> None:
        self._output_dir = output_dir
        self._tr: Translator = translator or Translator()

    def _t(self, key: str) -> str:
        return self._tr.t(f"dump.{key}")

    # ------------------------------------------------------------------
    # Helpers estáticos de escritura de celdas
    # ------------------------------------------------------------------

    @staticmethod
    def _header(ws: Worksheet, row: int, col: int, value: str, color: str = "FF4472C4") -> None:
        cell = ws.cell(row=row, column=col, value=value)
        cell.font = Font(bold=True, color=DumpReporter._COL_WHITE_FONT)
        cell.fill = PatternFill("solid", fgColor=color)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    @staticmethod
    def _cell(
        ws: Worksheet,
        row: int,
        col: int,
        value: str | int | float | bool | None,
        bg: str | None = None,
    ) -> None:
        cell = ws.cell(row=row, column=col, value=value)
        cell.alignment = Alignment(vertical="center", wrap_text=False)
        if bg:
            cell.fill = PatternFill("solid", fgColor=bg)

    @staticmethod
    def _autowidth(ws: Worksheet) -> None:
        for col_cells in ws.columns:
            width = max((len(str(c.value or "")) for c in col_cells), default=8)
            ws.column_dimensions[get_column_letter(col_cells[0].column or 1)].width = min(width + 4, 65)

    def _write_audit_rows(self, ws: Worksheet, table_results: list[TableDumpResult], cycle_set: set[str]) -> None:
        for row, res in enumerate(table_results, 2):
            bg = DumpReporter._STATUS_BG.get(res.status)
            pos = str(res.load_order_position) if res.load_order_position >= 0 else "—"
            DumpReporter._cell(ws, row, 1, res.table_name)
            DumpReporter._cell(ws, row, 2, pos)
            DumpReporter._cell(ws, row, 3, self._t("yes") if res.table_name in cycle_set else self._t("no"))
            DumpReporter._cell(ws, row, 4, res.source_rows if res.source_rows >= 0 else "—")
            DumpReporter._cell(ws, row, 5, res.target_rows_before if res.target_rows_before >= 0 else "—")
            DumpReporter._cell(ws, row, 6, res.target_rows_after if res.target_rows_after >= 0 else "—")
            DumpReporter._cell(ws, row, 7, res.rows_rejected)
            DumpReporter._cell(ws, row, 8, res.status.upper(), bg=bg)
            DumpReporter._cell(ws, row, 9, ", ".join(res.skipped_columns) if res.skipped_columns else "—")
            DumpReporter._cell(ws, row, 10, res.error_msg or "—")
            difference = res.row_difference
            DumpReporter._cell(
                ws,
                row,
                11,
                "—" if difference is None else difference,
                bg=DumpReporter._COL_YELLOW if difference else None,
            )
            DumpReporter._cell(ws, row, 12, self._t(f"server_copy.{res.server_copy}") if res.server_copy else "—")

    def _write_constraint_section(
        self,
        ws: Worksheet,
        constraint_results: list[ConstraintResult],
        table_count: int,
    ) -> None:
        failed = [r for r in constraint_results if r.status in ("failed", "unverified")]
        if not failed:
            return
        offset = table_count + 4
        DumpReporter._header(ws, offset, 1, self._t("constraints.heading"), color=DumpReporter._COL_HEADER_ORANGE)
        headers = [self._t(f"col.{key}") for key in ("table", "constraint", "dialect", "status", "message")]
        for col, h in enumerate(headers, 1):
            DumpReporter._header(ws, offset + 1, col, h, color=DumpReporter._COL_HEADER_ORANGE)
        for i, cr in enumerate(failed, offset + 2):
            DumpReporter._cell(ws, i, 1, cr.table_name)
            DumpReporter._cell(ws, i, 2, cr.constraint_name)
            DumpReporter._cell(ws, i, 3, cr.dialect)
            DumpReporter._cell(ws, i, 4, cr.status.upper(), bg=DumpReporter._STATUS_BG.get(cr.status))
            DumpReporter._cell(ws, i, 5, cr.error_msg or "—")

    def generate(
        self,
        table_results: list[TableDumpResult],
        missing_tables: list[str],
        constraint_results: list[ConstraintResult],
        cycles: list[list[str]],
        index_results: list[IndexActionResult] | None = None,
        audit_summary: DumpAuditSummary | None = None,
        pk_sync_results: list[PKSyncResult] | None = None,
        constraint_reactivation_error: str | None = None,
        engine_readiness: Sequence[ReadinessBlock] | None = None,
        consistent_read: ConsistentReadMode | None = None,
        omitted_columns: Mapping[str, Collection[str]] | None = None,
    ) -> Path:
        """Genera el fichero Excel y retorna su ruta.

        Args:
            table_results: Resultado por tabla volcada. ``skipped_columns`` alimenta
                la hoja "Columnas Inexistentes" (columnas presentes en origen y ausentes
                en destino), por lo que el informe no requiere comparar esquemas.
            missing_tables: Tablas del origen que no existen en el destino.
            constraint_results: Resultados de rehabilitación de constraints.
            cycles: Grupos de tablas con FK circular.
            index_results: Resultados de gestión de índices. ``None`` (default) cuando
                ``DumpConfig.manage_indexes=False``: no se añade la hoja "Índices".
            audit_summary: Resumen de la auditoría de ``bulk`` del volcado. ``None`` (default) cuando no hay
                ``DumpConfig.bulk_audit_path`` o no hubo nada que resumir: no se añade la hoja "Auditoría Bulk".
            pk_sync_results: Resultado de resincronizar los contadores de PK (``DumpResult.pk_sync_results``).
                ``None`` (default) cuando ``DumpConfig.sync_pk_sequences=False`` o no hubo tablas que sincronizar:
                no se añade la hoja "Secuencias PK".
            constraint_reactivation_error: Mensaje de error si la reactivación general de constraints falló.
                ``None`` (default) cuando la reactivación fue exitosa: no se añade la hoja "Errores de Reactivación".
            engine_readiness: Bloques (título, informe) de ``EngineReadinessAdvisor`` para la hoja "Condiciones del
                motor", la última. ``None`` (default): no se añade.
            consistent_read: Cómo se leyó el origen con ``read_consistency="snapshot"`` (``DumpResult.consistent_read``):
                una línea bajo las tablas de la primera hoja. ``None`` (default): no se añade.
            omitted_columns: Por tabla, las de ``skipped_columns`` que omite una opción (``unsupported_columns``,
                ``bfile_mode``) aunque existan en el destino: la hoja "Columnas Inexistentes" lo dice (10.8.0).

        Raises:
            DumpReportError: Ante cualquier fallo al generar el informe: directorio de salida, escritura del fichero
                (disco lleno, permisos, fichero abierto) o un valor que openpyxl no admite. ``output_path`` lleva la
                ruta prevista.
        """
        output_path = self._free_report_path(self._output_dir, datetime.now().strftime("%Y%m%d_%H%M%S"))
        try:
            self._output_dir.mkdir(parents=True, exist_ok=True)

            # SafeWorkbook: quita caracteres de control y guarda como texto lo que parezca fórmula (H12).
            wb = SafeWorkbook()
            if wb.active is not None:
                wb.remove(wb.active)

            self._sheet_audit(wb, table_results, constraint_results, cycles, consistent_read)
            self._sheet_missing_tables(wb, missing_tables)
            self._sheet_missing_columns(wb, table_results, omitted_columns or {})
            if index_results is not None:
                self._sheet_indexes(wb, index_results)
            if audit_summary is not None:
                self._sheet_bulk_audit(wb, audit_summary)
            if pk_sync_results is not None:
                self._sheet_pk_sync(wb, pk_sync_results)
            # Detrás de las opcionales anteriores (v1.2.0 la ponía 4.ª y desplazaba Índices, Auditoría Bulk y
            # Secuencias PK); «Condiciones del motor» sigue siendo la última.
            if constraint_reactivation_error is not None:
                self._sheet_constraint_reactivation_error(wb, constraint_reactivation_error)
            if engine_readiness is not None:
                ReadinessSheetWriter(self._tr).write(wb.create_sheet(self._t("sheet.readiness")), engine_readiness)

            wb.save(output_path)
        except Exception as exc:
            # No solo OSError: cualquier fallo del informe debe llegar como DumpReportError para que run() conserve el
            # resultado de la carga (IllegalCharacterError, p.ej., no es OSError ni ValueError).
            raise DumpReportError(
                f"Error generando el informe Excel de volcado '{output_path}': {exc}", output_path=output_path
            ) from exc

        self.logger.info("Informe Excel guardado en '%s'.", output_path)
        return output_path

    @staticmethod
    def _free_report_path(output_dir: Path, ts: str) -> Path:
        """``dump_report_<ts>.xlsx``, o con sufijo ``_2``, ``_3``… si ya existe (dos volcados en el mismo segundo).

        Sin reserva atómica: dos procesos que lo comprueben a la vez pueden elegir el mismo nombre.
        """
        candidate = output_dir / f"dump_report_{ts}.xlsx"
        n = 2
        while candidate.exists():
            candidate = output_dir / f"dump_report_{ts}_{n}.xlsx"
            n += 1
        return candidate

    # ------------------------------------------------------------------
    # Hoja 6: Secuencias PK (opcional)
    # ------------------------------------------------------------------

    def _sheet_pk_sync(self, wb: openpyxl.Workbook, pk_sync_results: list[PKSyncResult]) -> None:
        """Hoja "Secuencias PK": contadores de PK resincronizados en destino tras la carga."""
        ws: Worksheet = wb.create_sheet(self._t("sheet.pk_sync"))

        headers = [self._t(f"col.{key}") for key in ("table", "pk_column", "dialect", "max_pk", "status", "message")]
        for col, h in enumerate(headers, 1):
            self._header(ws, 1, col, h)
        ws.freeze_panes = "A2"

        if not pk_sync_results:
            cell = ws.cell(row=2, column=1, value=self._t("pk_sync.empty"))
            cell.font = Font(italic=True)
        else:
            for row, pr in enumerate(pk_sync_results, 2):
                self._cell(ws, row, 1, pr.table_name)
                self._cell(ws, row, 2, pr.column_name)
                self._cell(ws, row, 3, pr.engine_dialect)
                self._cell(ws, row, 4, pr.max_value if pr.max_value is not None else "—")
                self._cell(ws, row, 5, pr.status.upper(), bg=self._STATUS_BG.get(pr.status))
                self._cell(ws, row, 6, pr.error_msg or "—")

        self._autowidth(ws)
        add_autofilter(ws, columns=len(headers), last_row=len(pk_sync_results) + 1)

    # ------------------------------------------------------------------
    # Hoja 5: Auditoría bulk (opcional)
    # ------------------------------------------------------------------

    def _sheet_bulk_audit(self, wb: openpyxl.Workbook, summary: DumpAuditSummary) -> None:
        """Hoja "Auditoría Bulk": métricas del CSV de auditoría y contadores del propio volcado."""
        ws: Worksheet = wb.create_sheet(self._t("sheet.bulk_audit"))
        self._header(ws, 1, 1, self._t("col.metric"))
        self._header(ws, 1, 2, self._t("col.value"))
        ws.freeze_panes = "A2"

        discrepancia = self._COL_YELLOW if summary.total_filas != summary.audited_rows else None
        rows: list[tuple[str, str | int | float, str | None]] = [
            (self._t("bulk.audit_csv"), str(summary.audit_path), None),
            (self._t("bulk.operations"), summary.total_operaciones, None),
            (self._t("bulk.csv_rows"), summary.total_filas, discrepancia),
            (self._t("bulk.written_rows"), summary.audited_rows, discrepancia),
            (self._t("bulk.total_time"), summary.tiempo_total_seg, None),
            (self._t("bulk.avg_batch_time"), summary.tiempo_promedio_seg, None),
            (self._t("bulk.tables"), summary.tablas_auditadas, None),
            (self._t("bulk.most_active"), summary.tabla_mas_activa or "—", None),
            (self._t("bulk.failures"), summary.audit_failures, self._COL_RED if summary.audit_failures else None),
            (
                self._t("bulk.unaudited"),
                summary.unaudited_committed_rows,
                self._COL_ORANGE if summary.unaudited_committed_rows else None,
            ),
            (
                self._t("bulk.uncommitted"),
                summary.audit_uncommitted_records,
                self._COL_RED if summary.audit_uncommitted_records else None,
            ),
        ]
        for row, (metrica, valor, bg) in enumerate(rows, 2):
            self._cell(ws, row, 1, metrica, bg=bg)
            self._cell(ws, row, 2, valor, bg=bg)

        nota = ws.cell(
            row=len(rows) + 3,
            column=1,
            value=self._t("bulk.note"),
        )
        nota.font = Font(italic=True)
        self._autowidth(ws)
        ws.column_dimensions["A"].width = 34  # la nota no debe ensanchar la columna de métricas

    # ------------------------------------------------------------------
    # Hoja 7: Errores de reactivación de constraints (opcional)
    # ------------------------------------------------------------------

    def _sheet_constraint_reactivation_error(
        self,
        wb: openpyxl.Workbook,
        error_msg: str,
    ) -> None:
        """Hoja "Errores de Reactivación": fallo general al reactivar constraints en destino."""
        ws: Worksheet = wb.create_sheet(self._t("sheet.reactivation_errors"))

        self._header(ws, 1, 1, self._t("col.error_type"), color=self._COL_HEADER_ORANGE)
        self._header(ws, 1, 2, self._t("col.description"), color=self._COL_HEADER_ORANGE)
        ws.freeze_panes = "A2"

        self._cell(ws, 2, 1, self._t("reactivation.type"), bg=self._COL_RED)
        self._cell(ws, 2, 2, error_msg or self._t("reactivation.unknown"), bg=self._COL_RED)
        ws.cell(row=2, column=2).alignment = Alignment(vertical="top", wrap_text=True)  # mensajes largos del driver

        nota = ws.cell(
            row=4,
            column=1,
            value=self._t("reactivation.note"),
        )
        nota.font = Font(italic=True, size=9)
        # Anchos fijos y sin _autowidth: la nota de la fila 4 ensancharía A y un mensaje corto estrecharía B.
        ws.column_dimensions["A"].width = 30
        ws.column_dimensions["B"].width = 80

    # ------------------------------------------------------------------
    # Hoja 4: Índices gestionados (opcional)
    # ------------------------------------------------------------------

    def _sheet_indexes(
        self,
        wb: openpyxl.Workbook,
        index_results: list[IndexActionResult],
    ) -> None:
        """Hoja "Índices": resultado de deshabilitar/reconstruir índices secundarios."""
        ws: Worksheet = wb.create_sheet(self._t("sheet.indexes"))

        headers = [self._t(f"col.{key}") for key in ("table", "index", "dialect", "action", "message")]
        for col, h in enumerate(headers, 1):
            self._header(ws, 1, col, h)
        ws.freeze_panes = "A2"

        if not index_results:
            cell = ws.cell(row=2, column=1, value=self._t("indexes.empty"))
            cell.font = Font(italic=True)
        else:
            for row, ir in enumerate(index_results, 2):
                self._cell(ws, row, 1, ir.table_name)
                self._cell(ws, row, 2, ir.index_name)
                self._cell(ws, row, 3, ir.dialect)
                self._cell(ws, row, 4, ir.action.upper(), bg=self._STATUS_BG.get(ir.action))
                self._cell(ws, row, 5, ir.error_msg or "—")

        self._autowidth(ws)
        add_autofilter(ws, columns=len(headers), last_row=len(index_results) + 1)

    # ------------------------------------------------------------------
    # Hoja 1: Auditoría de tablas
    # ------------------------------------------------------------------

    def _sheet_audit(
        self,
        wb: openpyxl.Workbook,
        table_results: list[TableDumpResult],
        constraint_results: list[ConstraintResult],
        cycles: list[list[str]],
        consistent_read: ConsistentReadMode | None = None,
    ) -> None:
        ws: Worksheet = wb.create_sheet(self._t("sheet.tables"))

        keys = (
            "table", "load_position", "circular_fk", "source_rows", "target_rows_before", "target_rows_after",
            "rejected_rows", "status", "skipped_columns", "error", "row_difference", "server_copy",
        )  # fmt: skip
        headers = [self._t(f"col.{key}") for key in keys]
        for col, h in enumerate(headers, 1):
            self._header(ws, 1, col, h)
        ws.row_dimensions[1].height = 30
        ws.freeze_panes = "A2"

        cycle_set = {t for group in cycles for t in group}
        self._write_audit_rows(ws, table_results, cycle_set)
        if consistent_read is not None:
            row = len(table_results) + 3  # entre las tablas y la sección de constraints
            self._cell(ws, row, 1, self._t("consistent_read.label"))
            self._cell(ws, row, 2, self._t(f"consistent_read.{consistent_read}"))
        self._write_constraint_section(ws, constraint_results, len(table_results))
        self._autowidth(ws)
        add_autofilter(ws, columns=len(headers), last_row=len(table_results) + 1)

    # ------------------------------------------------------------------
    # Hoja 2: Tablas faltantes en destino
    # ------------------------------------------------------------------

    def _sheet_missing_tables(
        self,
        wb: openpyxl.Workbook,
        missing_tables: list[str],
    ) -> None:
        ws: Worksheet = wb.create_sheet(self._t("sheet.missing_tables"))

        headers = [self._t(f"col.{key}") for key in ("source_table", "reason", "suggested_action")]
        for col, h in enumerate(headers, 1):
            self._header(ws, 1, col, h, color=self._COL_HEADER_ORANGE)
        ws.freeze_panes = "A2"

        if not missing_tables:
            cell = ws.cell(row=2, column=1, value=self._t("missing_tables.empty"))
            cell.font = Font(italic=True)
        else:
            for row, table in enumerate(missing_tables, 2):
                self._cell(ws, row, 1, table, bg=self._COL_LIGHT_ORANGE)
                self._cell(ws, row, 2, self._t("missing_tables.reason"))
                self._cell(ws, row, 3, self._t("missing_tables.action"))

        self._autowidth(ws)
        add_autofilter(ws, columns=len(headers), last_row=len(missing_tables) + 1)

    # ------------------------------------------------------------------
    # Hoja 3: Columnas inexistentes en destino
    # ------------------------------------------------------------------

    def _sheet_missing_columns(
        self,
        wb: openpyxl.Workbook,
        table_results: list[TableDumpResult],
        omitted_columns: Mapping[str, Collection[str]],
    ) -> None:
        """Hoja "Columnas Inexistentes": columnas presentes en origen y ausentes en destino, y las omitidas por opción.

        Se deriva de ``TableDumpResult.skipped_columns`` (calculado durante la carga en
        ``DumpOrchestrator._common_columns``), evitando una comparación de esquemas
        independiente. Las tablas ausentes en destino (``status="missing_target"``) ya
        figuran en la hoja "Tablas Faltantes" y llegan con ``skipped_columns`` vacío.
        """
        ws: Worksheet = wb.create_sheet(self._t("sheet.missing_columns"))

        headers = [
            self._t(f"col.{key}")
            for key in ("table", "source_column", "source_value_type", "target_status", "suggested_action")
        ]
        for col, h in enumerate(headers, 1):
            self._header(ws, 1, col, h, color=self._COL_HEADER_ORANGE)
        ws.freeze_panes = "A2"

        missing_col_pairs = [(res.table_name, col_name) for res in table_results for col_name in res.skipped_columns]

        if not missing_col_pairs:
            cell = ws.cell(row=2, column=1, value=self._t("missing_columns.empty"))
            cell.font = Font(italic=True)
        else:
            for row, (table_name, col_name) in enumerate(missing_col_pairs, 2):
                self._cell(ws, row, 1, table_name)
                self._cell(ws, row, 2, col_name, bg=self._COL_YELLOW)
                self._cell(ws, row, 3, "exists")
                omitted = ".omitted" if col_name in omitted_columns.get(table_name, ()) else ""
                self._cell(ws, row, 4, self._t(f"missing_columns.status{omitted}"))
                self._cell(ws, row, 5, self._t(f"missing_columns.action{omitted}"))

        self._autowidth(ws)
        add_autofilter(ws, columns=len(headers), last_row=len(missing_col_pairs) + 1)
