"""Páginas globales del sitio HTML: todas las tablas, vistas, rutinas y el almacenamiento en una tabla cada una.

Separado de ``html_generator`` en 9.9.2 (división de ficheros grandes) sin cambios en las páginas generadas.
"""

from __future__ import annotations

import logging

from pathlib import Path
from typing import TYPE_CHECKING, Any

from ....._core.exceptions import DatabaseException
from ..shared.generator_shared import GeneratorRoutineRuntime, GeneratorTabularRuntime

if TYPE_CHECKING:
    from jinja2 import Template

    from ....application.ports import DocumentationManagerPort, HeadersConfig
    from ._text import HtmlText


class CollectionPages:
    """Páginas ``collections/*_all.html`` y los datos de cada una."""

    def __init__(self, database: str, headers: HeadersConfig, text: HtmlText) -> None:
        # Mismo logger que antes de separar este código de ``html_generator``: los registros no cambian de nombre.
        self.logger: logging.Logger = logging.getLogger("util_bbdd.doc.infrastructure.renderers.html_generator")
        self.database: str = database
        self.headers: HeadersConfig = headers
        self._text = text

    def render_collection_pages(
        self,
        *,
        collection_template: Template,
        output_dir: Path,
        generated_at: str,
        tables_index: list[dict[str, str]],
        views_index: list[dict[str, str]],
        routines_index: list[dict[str, str]],
        storage_entries: list[dict[str, str]],
        storage_report: dict[str, Any],
        data_provider: DocumentationManagerPort,
    ) -> dict[str, str]:
        """Genera páginas HTML globales por categoría con búsqueda, orden y exportación."""
        collections_dir: Path = output_dir / "collections"
        collections_dir.mkdir(parents=True, exist_ok=True)

        procedures_index: list[dict[str, str]] = [
            item for item in routines_index if str(item.get("routine_type", "")).upper() == "PROCEDURE"
        ]
        functions_index: list[dict[str, str]] = [
            item for item in routines_index if str(item.get("routine_type", "")).upper() == "FUNCTION"
        ]

        tables_headers, tables_rows = self.build_table_collection_dataset(
            tables_index=tables_index,
            data_provider=data_provider,
        )
        views_headers, views_rows = self.build_view_collection_dataset(
            views_index=views_index,
            data_provider=data_provider,
        )
        procedures_headers, procedures_rows = self.build_routine_collection_dataset(
            routines_index=procedures_index,
            data_provider=data_provider,
        )
        functions_headers, functions_rows = self.build_routine_collection_dataset(
            routines_index=functions_index,
            data_provider=data_provider,
        )

        storage_headers, storage_rows = self.build_storage_collection_dataset(
            storage_entries=storage_entries,
            storage_report=storage_report,
        )

        pages: list[tuple[str, str, list[str], list[list[str]], str]] = [
            (
                "tables",
                self._text.t("collection.tables"),
                tables_headers,
                tables_rows,
                "tables_all.html",
            ),
            (
                "views",
                self._text.t("collection.views"),
                views_headers,
                views_rows,
                "views_all.html",
            ),
            (
                "procedures",
                self._text.t("collection.procedures"),
                procedures_headers,
                procedures_rows,
                "procedures_all.html",
            ),
            (
                "functions",
                self._text.t("collection.functions"),
                functions_headers,
                functions_rows,
                "functions_all.html",
            ),
            (
                "storage",
                self._text.t("collection.storage"),
                storage_headers,
                storage_rows,
                "storage_all.html",
            ),
        ]

        collection_links: dict[str, str] = {}
        for key, title, headers, rows, filename in pages:
            rel_path: Path = Path("collections") / filename
            output_file: Path = output_dir / rel_path
            rendered: str = collection_template.render(
                database=self.database,
                generated_at=generated_at,
                collection_key=key,
                title=title,
                headers=headers,
                rows=rows,
            )
            output_file.write_text(rendered, encoding="utf-8", errors="replace")
            collection_links[key] = str(rel_path).replace("\\", "/")
        return collection_links

    def build_storage_collection_dataset(
        self, storage_entries: list[dict[str, str]], storage_report: dict[str, Any]
    ) -> tuple[list[str], list[list[str]]]:
        """Construye el dataset detallado de almacenamiento para la página global HTML."""
        sections: list[dict[str, Any]] = list(storage_report.get("sections", []))
        data_headers: list[str] = self._collect_storage_data_headers(sections)
        headers: list[str] = (
            [self._text.t("col.section"), self._text.t("col.status")]
            + data_headers
            + [self._text.t("col.message"), self._text.t("col.detail")]
        )
        rows: list[list[str]] = self._build_storage_collection_rows(
            storage_entries=storage_entries,
            sections=sections,
            data_headers=data_headers,
        )
        return headers, rows

    def _collect_storage_data_headers(self, sections: list[dict[str, Any]]) -> list[str]:
        """Recolecta encabezados únicos de todas las secciones de almacenamiento."""
        data_headers: list[str] = []
        seen_headers: set[str] = set()

        for section in sections:
            for header in self._normalize_storage_section_headers(section):
                if header in seen_headers:
                    continue
                seen_headers.add(header)
                data_headers.append(header)

        return data_headers

    def _build_storage_collection_rows(
        self,
        *,
        storage_entries: list[dict[str, str]],
        sections: list[dict[str, Any]],
        data_headers: list[str],
    ) -> list[list[str]]:
        """Construye las filas detalladas para la colección HTML de almacenamiento."""
        rows: list[list[str]] = []

        for index, entry in enumerate(storage_entries):
            section: dict[str, Any] = self._get_storage_section_by_index(sections, index)
            section_name: str = str(entry.get("name", ""))
            status: str = str(section.get("status", ""))
            message: str = str(entry.get("comment", ""))
            detail_path: str = str(entry.get("path", ""))
            rows.extend(
                self._build_storage_collection_entry_rows(
                    section=section,
                    section_name=section_name,
                    status=status,
                    message=message,
                    detail_path=detail_path,
                    data_headers=data_headers,
                )
            )

        return rows

    def _get_storage_section_by_index(self, sections: list[dict[str, Any]], index: int) -> dict[str, Any]:
        """Devuelve la sección de almacenamiento correspondiente al índice o un dict vacío."""
        return sections[index] if index < len(sections) else {}

    def _build_storage_collection_entry_rows(
        self,
        *,
        section: dict[str, Any],
        section_name: str,
        status: str,
        message: str,
        detail_path: str,
        data_headers: list[str],
    ) -> list[list[str]]:
        """Construye las filas asociadas a una entrada de almacenamiento."""
        section_rows: list[list[Any]] = list(section.get("rows", []))
        if not section_rows:
            return [[section_name, status] + [""] * len(data_headers) + [message, detail_path]]

        section_headers: list[str] = self._normalize_storage_section_headers(section)
        return [
            [section_name, status]
            + self._build_storage_collection_data_cells(raw_row, section_headers, data_headers)
            + [message, detail_path]
            for raw_row in section_rows
        ]

    def _normalize_storage_section_headers(self, section: dict[str, Any]) -> list[str]:
        """Normaliza los encabezados declarados en una sección de almacenamiento."""
        return [str(value) for value in section.get("headers", [])]

    def _build_storage_collection_data_cells(
        self,
        raw_row: list[Any],
        section_headers: list[str],
        data_headers: list[str],
    ) -> list[str]:
        """Alinea una fila de almacenamiento con el conjunto global de encabezados."""
        row_map: dict[str, str] = {
            header: self._stringify_storage_row_value(raw_row[column_index] if len(raw_row) > column_index else "")
            for column_index, header in enumerate(section_headers)
        }
        return [row_map.get(header, "") for header in data_headers]

    def _stringify_storage_row_value(self, value: Any) -> str:
        """Convierte valores de filas de almacenamiento a string preservando vacíos."""
        return "" if value is None else str(value)

    def build_table_collection_dataset(
        self,
        *,
        tables_index: list[dict[str, str]],
        data_provider: DocumentationManagerPort,
    ) -> tuple[list[str], list[list[str]]]:
        """Construye el dataset plano de tablas/columnas alineado con la hoja Columnas de Excel."""
        flat_headers: list[str] = [str(header) for header in self.headers.get("FLAT", [])]
        detail: str = self._text.t("col.detail")
        headers: list[str] = (
            flat_headers + [detail]
            if flat_headers
            else [self._text.t("col.table"), self._text.t("col.comment"), detail]
        )
        rows: list[list[str]] = []

        for item in tables_index:
            table_name: str = str(item.get("name", ""))
            table_comment: str = str(item.get("comment", ""))
            detail_path: str = str(item.get("path", ""))
            try:
                rows.extend(
                    self._build_table_collection_rows_for_table(
                        table_name=table_name,
                        table_comment=table_comment,
                        detail_path=detail_path,
                        data_provider=data_provider,
                    )
                )
            except DatabaseException as error:
                self.logger.warning(f"⚠️ No se pudo construir dataset HTML global para tabla {table_name}: {error}")
                rows.append(self._unread_row(headers, table_name, table_comment, detail_path, error, data_provider))

        return headers, rows

    def _unread_row(
        self,
        headers: list[str],
        name: str,
        comment: str,
        detail_path: str,
        error: DatabaseException,
        data_provider: DocumentationManagerPort,
    ) -> list[str]:
        """Fila de un objeto que no se pudo leer: el aviso donde irían sus columnas."""
        cells: list[str] = [name, comment, self._text.unread("COLUMNS", name, error, data_provider)]
        return [*cells, *[""] * max(0, len(headers) - 4), detail_path]

    def build_view_collection_dataset(
        self,
        *,
        views_index: list[dict[str, str]],
        data_provider: DocumentationManagerPort,
    ) -> tuple[list[str], list[list[str]]]:
        """Construye el dataset plano de vistas/columnas alineado con el detalle HTML de vistas."""
        base_headers: list[str] = [str(header) for header in self.headers.get("COLUMNAS", [])]
        headers: list[str] = (
            [self._text.t("col.view"), self._text.t("col.comment")] + base_headers + [self._text.t("col.detail")]
        )
        rows: list[list[str]] = []

        for item in views_index:
            view_name: str = str(item.get("name", ""))
            view_comment: str = str(item.get("comment", ""))
            detail_path: str = str(item.get("path", ""))
            try:
                columns = data_provider.get_columns(view_name)
                processed_columns = GeneratorTabularRuntime.process_columns_data(columns)
                for column in processed_columns:
                    rows.append([view_name, view_comment] + [str(value) for value in column] + [detail_path])
            except DatabaseException as error:
                self.logger.warning(f"⚠️ No se pudo construir dataset HTML global para vista {view_name}: {error}")
                rows.append(self._unread_row(headers, view_name, view_comment, detail_path, error, data_provider))

        return headers, rows

    def build_routine_collection_dataset(
        self,
        *,
        routines_index: list[dict[str, str]],
        data_provider: DocumentationManagerPort,
    ) -> tuple[list[str], list[list[str]]]:
        """Construye el dataset plano de rutinas/parámetros para la página global HTML."""
        parameter_headers: list[str] = [
            str(header)
            for header in self.headers.get(
                "PARAMETROS_RUTINA",
                [self._text.t(f"col.param_{key}") for key in ("mode", "name", "type", "default", "position")],
            )
        ]
        headers: list[str] = (
            [self._text.t("col.routine"), self._text.t("col.routine_type"), self._text.t("col.comment")]
            + parameter_headers
            + [self._text.t("col.detail")]
        )
        rows: list[list[str]] = []

        for item in routines_index:
            routine_name: str = str(item.get("name", ""))
            routine_type: str = str(item.get("routine_type", ""))
            routine_comment: str = str(item.get("comment", ""))
            detail_path: str = str(item.get("path", ""))
            try:
                parameters = data_provider.get_routine_parameters(routine_name, routine_type)
                normalized_parameters = GeneratorRoutineRuntime.parameter_rows(parameters)
            except DatabaseException as error:
                self.logger.warning(
                    f"⚠️ No se pudo construir dataset HTML global para rutina {routine_type}:{routine_name}: {error}"
                )
                normalized_parameters = []

            if not normalized_parameters:
                normalized_parameters = [["", "", "", "", ""]]

            for parameter_row in normalized_parameters:
                rows.append(
                    [routine_name, routine_type, routine_comment]
                    + [str(value) for value in parameter_row]
                    + [detail_path]
                )

        return headers, rows

    def _build_table_collection_rows_for_table(
        self,
        *,
        table_name: str,
        table_comment: str,
        detail_path: str,
        data_provider: DocumentationManagerPort,
    ) -> list[list[str]]:
        """Construye filas planas de una tabla para la página global HTML."""
        # D1: PK, FK e índices por columna en todos los motores (antes solo Oracle, PostgreSQL y HSQLDB; H-15)
        return GeneratorTabularRuntime.build_enriched_flat_rows_for_table(
            table_name=table_name,
            table_comment=table_comment,
            columns=list(data_provider.get_columns(table_name)),
            data_provider=data_provider,
            detail_path=detail_path,
            fk_arrow="->",
            translator=self._text.tr,
        )
