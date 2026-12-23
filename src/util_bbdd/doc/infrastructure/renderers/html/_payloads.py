"""Datos de la página de detalle de una tabla, una vista o una rutina.

Separado de ``html_generator`` en 9.9.2 (división de ficheros grandes) sin cambios en las páginas generadas.
"""

from __future__ import annotations

import logging

from typing import TYPE_CHECKING, Any

from ....._core.exceptions import DatabaseException
from ....._core.filenames import safe_file_stem
from ....._core.sanitize import sanitize_error_message
from ....application.use_cases.schema_sections import schema_sections_of
from ..shared.generator_shared import GeneratorRoutineRuntime, GeneratorTabularRuntime

if TYPE_CHECKING:
    from pathlib import Path

    from .....analysis.graphviz_ext import GraphvizRelationshipGraphExt
    from ....application.ports import DocumentationManagerPort, HeadersConfig
    from ._diagrams import DiagramTabs
    from ._text import HtmlText


class EntityPayloads:
    """Lo que recibe la plantilla de detalle de cada objeto, leído de ``data_provider``."""

    def __init__(self, headers: HeadersConfig, text: HtmlText, diagrams: DiagramTabs) -> None:
        # Mismo logger que antes de separar este código de ``html_generator``: los registros no cambian de nombre.
        self.logger: logging.Logger = logging.getLogger("util_bbdd.doc.infrastructure.renderers.html_generator")
        self.headers: HeadersConfig = headers
        self._text = text
        self._diagrams = diagrams

    def build_table_payload(
        self,
        table_name: str,
        comentario: str,
        data_provider: DocumentationManagerPort,
        section_flags: list[bool],
        include_diagrams: bool,
        graph_generator: GraphvizRelationshipGraphExt | None,
        diagram_options: dict[str, Any],
        output_dir: Path,
        svg_navigation_links: dict[str, str],
        charset_collation: str | None = None,
        include_columns_charset: bool = False,
        file_stem: str | None = None,
    ) -> dict[str, Any]:
        """Construye el payload HTML de una tabla (``file_stem``: nombre de fichero de sus SVG, por defecto el saneado)."""
        payload: dict[str, Any] = self._initialize_table_payload(
            table_name, comentario, charset_collation, section_flags, include_columns_charset
        )

        self._populate_table_payload_sections(
            payload, data_provider, table_name, section_flags, include_columns_charset
        )

        if include_diagrams and graph_generator is not None:
            diagram_tabs, diagram_paths, raw_diagram_summary = self._diagrams.generate_svg_for_table(
                table_name=table_name,
                graph_generator=graph_generator,
                diagram_options=diagram_options,
                output_dir=output_dir,
                navigation_links=svg_navigation_links,
                file_stem=file_stem or safe_file_stem(table_name),
            )
            summary_enabled = bool(diagram_options.get("summary", {}).get("enabled", True))
            diagram_summary = raw_diagram_summary if summary_enabled else {}
            payload["diagram_tabs"] = diagram_tabs
            payload["diagram_paths"] = diagram_paths
            payload["diagram_summary"] = diagram_summary
            payload["diagram_legend"] = self._diagrams.build_diagram_legend_payload()
            payload["diagram_viewer"] = self._diagrams.build_diagram_viewer_payload(
                diagram_summary=raw_diagram_summary,
                diagram_tabs=diagram_tabs,
            )

        return payload

    def _initialize_table_payload(
        self,
        table_name: str,
        comentario: str,
        charset_collation: str | None,
        section_flags: list[bool],
        include_columns_charset: bool,
    ) -> dict[str, Any]:
        """Inicializa la estructura base del payload de tabla."""
        return {
            "name": table_name,
            "comment": comentario or "",
            "charset_collation": charset_collation or "",
            "ddl": None,
            "show_columnas": bool(section_flags[1]),
            "columnas": {"headers": self.headers.get("COLUMNAS", []), "rows": []},
            "show_columns_charset": include_columns_charset,
            "columns_charset": {"headers": [self._text.t("col.column"), "Charset", "Collation"], "rows": []},
            "show_pk": bool(section_flags[2]),
            "pk": None,
            "show_fk": bool(section_flags[3]),
            "fk": None,
            "show_unicas": bool(section_flags[4]),
            "unicas": None,
            "show_indices": bool(section_flags[5]),
            "indices": None,
            "notices": [],
            "checks": None,
            "diagram_tabs": [],
            "diagram_summary": {},
            "diagram_legend": {},
            "diagram_viewer": {},
            "diagram_paths": [],
        }

    def _populate_table_payload_sections(
        self,
        payload: dict[str, Any],
        data_provider: DocumentationManagerPort,
        table_name: str,
        section_flags: list[bool],
        include_columns_charset: bool,
    ) -> None:
        """Rellena las secciones del payload según los flags activados."""
        self._populate_ddl_section(payload, data_provider, table_name, section_flags)
        self._populate_columns_section(payload, data_provider, table_name, section_flags, include_columns_charset)
        self.populate_constraints_and_indices(payload, data_provider, table_name, section_flags)

    def _populate_ddl_section(
        self,
        payload: dict[str, Any],
        data_provider: DocumentationManagerPort,
        table_name: str,
        section_flags: list[bool],
    ) -> None:
        """Rellena la sección DDL del payload."""
        if section_flags[0]:
            try:
                ddl: str = data_provider.get_ddl(table_name)
                payload["ddl"] = ddl or ""
            except DatabaseException as error:
                payload["ddl"] = self._text.t("detail.ddl_error", error=sanitize_error_message(error))

    def _populate_columns_section(
        self,
        payload: dict[str, Any],
        data_provider: DocumentationManagerPort,
        table_name: str,
        section_flags: list[bool],
        include_columns_charset: bool,
    ) -> None:
        """Rellena la sección de columnas del payload."""
        if not section_flags[1]:
            return

        try:
            columnas = data_provider.get_columns(table_name)
            payload["columnas"]["rows"] = GeneratorTabularRuntime.process_columns_data(columnas)
            self._populate_columns_charset(payload, data_provider, table_name, include_columns_charset)
        except DatabaseException as error:
            payload["show_columnas"] = payload["show_columns_charset"] = False
            payload["notices"].append(self._text.unread("COLUMNS", table_name, error, data_provider))

    def _populate_columns_charset(
        self,
        payload: dict[str, Any],
        data_provider: DocumentationManagerPort,
        table_name: str,
        include_columns_charset: bool,
    ) -> None:
        """Rellena información de charset/collation de columnas."""
        if not include_columns_charset:
            return

        try:
            charset_info = data_provider.get_columns_charset_collation(table_name)
        except DatabaseException as e:
            self.logger.debug(f"⚠️  No se pudo obtener charset/collation de columnas para {table_name}: {e}")
            charset_info = None
        self._set_columns_charset(payload, charset_info)

    def _set_columns_charset(self, payload: dict[str, Any], charset_info: list[Any] | None) -> None:
        """Filas de charset; ``None`` = no se pudo leer, y se dice: no es «todas usan el de la base de datos»."""
        if charset_info is None:
            payload["show_columns_charset"] = False
            payload["notices"].append(f"⚠️ {self._text.tr.t('doc.error.charset_unread')}")
            return
        payload["columns_charset"]["rows"] = [[row[0], row[1] or "", row[2] or ""] for row in charset_info]

    def populate_constraints_and_indices(
        self,
        payload: dict[str, Any],
        data_provider: DocumentationManagerPort,
        table_name: str,
        section_flags: list[bool],
    ) -> None:
        """Rellena las secciones de restricciones e índices del payload."""
        if section_flags[2]:
            payload["pk"] = data_provider.get_primary_keys(table_name)

        if section_flags[3]:
            payload["fk"] = data_provider.get_foreign_keys(table_name)

        if section_flags[4]:
            unique_constraints = data_provider.get_unique_constraints(table_name)
            payload["unicas"] = GeneratorTabularRuntime.process_unique_constraints_data(unique_constraints)

        if section_flags[5]:
            indices = data_provider.get_indices(table_name)
            payload["indices"] = GeneratorTabularRuntime.process_indices_data(indices)

        if len(section_flags) > 6 and section_flags[6]:
            builder = schema_sections_of(data_provider)
            if builder is not None:
                section = builder.checks([table_name])
                payload["checks"] = {
                    "title": section.title,
                    "headers": list(section.headers),
                    "rows": [list(row) for row in section.rows],
                    "message": " ".join(section.notices),
                }

    def build_view_payload(
        self,
        view_name: str,
        comentario: str,
        data_provider: DocumentationManagerPort,
        section_flags: list[bool],
        include_diagrams: bool = False,
        diagram_options: dict[str, Any] | None = None,
        include_columns_charset: bool = False,
    ) -> dict[str, Any]:
        """Construye el payload HTML de una vista."""
        payload: dict[str, Any] = {
            "name": view_name,
            "comment": comentario or "",
            "notices": [],
            "ddl": None,
            "show_columnas": bool(section_flags[1]),
            "columnas": {"headers": self.headers.get("COLUMNAS", []), "rows": []},
            "show_columns_charset": include_columns_charset,
            "columns_charset": {"headers": [self._text.t("col.column"), "Charset", "Collation"], "rows": []},
            "diagram_policy": self._build_view_diagram_policy_payload(
                view_name=view_name,
                include_diagrams=include_diagrams,
                diagram_options=diagram_options or {},
            ),
        }

        self._populate_view_ddl_section(payload, data_provider, view_name, section_flags)
        self._populate_view_columns_section(payload, data_provider, view_name, section_flags, include_columns_charset)

        return payload

    def _build_view_diagram_policy_payload(
        self,
        *,
        view_name: str,
        include_diagrams: bool,
        diagram_options: dict[str, Any],
    ) -> dict[str, Any]:
        """Expone la política actual de diagramado de vistas para el detalle HTML."""
        if not include_diagrams:
            return {}

        policy: str = str(diagram_options.get("view_policy", "exclude")).strip().lower() or "exclude"
        if policy != "exclude":
            policy = "exclude"

        return {
            "state": policy,
            "title": self._text.t("view_policy.title"),
            "label": self._text.t("view_policy.label"),
            "description": self._text.t("view_policy.description", view=view_name),
            "reasons": [self._text.t("view_policy.reason.fk"), self._text.t("view_policy.reason.noise")],
            "notes": [self._text.t("view_policy.note.future")],
        }

    def _populate_view_ddl_section(
        self,
        payload: dict[str, Any],
        data_provider: DocumentationManagerPort,
        view_name: str,
        section_flags: list[bool],
    ) -> None:
        """Rellena la sección DDL del payload de vista."""
        if section_flags[0]:
            try:
                ddl: str = data_provider.get_view_ddl(view_name)
                payload["ddl"] = ddl or ""
            except DatabaseException as error:
                payload["ddl"] = self._text.t("detail.ddl_error", error=sanitize_error_message(error))

    def _populate_view_columns_section(
        self,
        payload: dict[str, Any],
        data_provider: DocumentationManagerPort,
        view_name: str,
        section_flags: list[bool],
        include_columns_charset: bool,
    ) -> None:
        """Rellena la sección de columnas del payload de vista."""
        if not section_flags[1]:
            return

        try:
            columnas = data_provider.get_columns(view_name)
            payload["columnas"]["rows"] = GeneratorTabularRuntime.process_columns_data(columnas)
            self._populate_view_columns_charset(payload, data_provider, view_name, include_columns_charset)
        except DatabaseException as error:
            payload["show_columnas"] = payload["show_columns_charset"] = False
            payload["notices"].append(self._text.unread("COLUMNS", view_name, error, data_provider))

    def _populate_view_columns_charset(
        self,
        payload: dict[str, Any],
        data_provider: DocumentationManagerPort,
        view_name: str,
        include_columns_charset: bool,
    ) -> None:
        """Rellena información de charset/collation de columnas de vista."""
        if not include_columns_charset:
            return

        try:
            charset_info = data_provider.get_columns_charset_collation(view_name)
        except DatabaseException as e:
            self.logger.debug(f"⚠️  No se pudo obtener charset/collation de columnas para {view_name}: {e}")
            charset_info = None
        self._set_columns_charset(payload, charset_info)

    def build_routine_payload(
        self,
        routine_name: str,
        routine_type: str,
        comentario: str,
        data_provider: DocumentationManagerPort,
    ) -> dict[str, Any]:
        """Construye el payload HTML de una rutina (procedure/función)."""
        payload: dict[str, Any] = {
            "name": routine_name,
            "routine_type": routine_type,
            "comment": comentario or "",
            "notices": [],
            "ddl": None,
            "parametros": {"headers": self.headers.get("PARAMETROS_RUTINA", []), "rows": []},
        }

        try:
            ddl: str = data_provider.get_routine_ddl(routine_name, routine_type)
            payload["ddl"] = ddl or ""
        except DatabaseException as error:
            payload["ddl"] = self._text.t("detail.ddl_error", error=sanitize_error_message(error))

        try:
            parametros = data_provider.get_routine_parameters(routine_name, routine_type)
            payload["parametros"]["rows"] = GeneratorRoutineRuntime.parameter_rows(parametros)
        except DatabaseException as error:
            payload["notices"].append(self._text.unread("PARAMETERS", routine_name, error, data_provider))

        return payload
