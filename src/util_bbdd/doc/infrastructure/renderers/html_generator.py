"""Módulo para generación de documentación en formato HTML."""

import json
import logging
import shutil

from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar

from jinja2 import Template

from ...._core.exceptions import DatabaseException
from ...._core.i18n import Translator
from ...._core.sanitize import sanitize_error_message
from ....analysis.graphviz_ext import GraphvizRelationshipGraphExt
from ...application.ports import DocumentationManagerPort, HeadersConfig
from ...application.use_cases.engine_conditions import EngineConditionsSectionBuilder
from ...application.use_cases.schema_sections import schema_sections_of
from .html._collections import CollectionPages
from .html._diagrams import DiagramTabs
from .html._payloads import EntityPayloads
from .html._text import HtmlText
from .shared.generator_shared import (
    GeneratorDatabaseInfoRuntime,
    GeneratorInventoryRuntime,
    GeneratorRoutineRuntime,
    GeneratorTableRuntime,
    build_graph_generator_from_options,
)
from .shared.print_config_manager import PrintConfigManager
from .shared.table_progress import TableProgress
from .shared.template_engine import TemplateEngine


class HtmlGenerator:
    """Clase para generar documentación en formato HTML."""

    DEFAULT_STORAGE_TITLE: str = "Inventario de almacenamiento"
    #: Carpetas de las páginas de detalle, relativas a la del sitio
    _PAGE_FOLDERS: ClassVar[tuple[str, ...]] = (
        "tables",
        "views",
        "routines",
        "storage",
        "schema",
        "condiciones",
        "info",
    )
    #: ``entity_kind`` (clave lógica de las plantillas, en español) → clave del texto visible en ``doc_html``.
    _ENTITY_LABEL_KEYS: ClassVar[dict[str, str]] = {
        "tabla": "kind.tabla",
        "vista": "kind.vista",
        "rutina": "kind.rutina",
        "almacenamiento": "kind.almacenamiento",
        "condiciones del motor": "kind.condiciones",
        "información": "kind.informacion",
        "esquema": "kind.esquema",
    }
    #: Longitud máxima del nombre de fichero de un objeto, sin extensión (la del Markdown; DOC-9)
    _MAX_FILE_STEM: ClassVar[int] = 80

    def __init__(
        self,
        database: str,
        headers: HeadersConfig,
        template_file: Path | None = None,
        translator: Translator | None = None,
    ):
        self.logger: logging.Logger = logging.getLogger(__name__)
        self._tr: Translator = translator or Translator()
        self.database: str = database
        self.headers: HeadersConfig = dict(headers)  # copia: la sesión comparte el suyo entre formatos (A-12)
        self._text = HtmlText(self._tr)
        self.headers.setdefault("UNIQUE", [self._t("col.constraint_name"), self._t("col.field")])
        self._doc_root: Path = Path(__file__).resolve().parents[2]
        self.templates_root: Path = self._doc_root / "templates"
        self.default_template_file: Path = self.templates_root / "pages" / "detail.html.j2"
        self.default_index_template_file: Path = self.templates_root / "pages" / "index.html.j2"
        self.default_collection_template_file: Path = self.templates_root / "pages" / "collection.html.j2"
        self.template_file: Path = template_file if template_file is not None else self.default_template_file
        self._collections = CollectionPages(database, self.headers, self._text)
        self._diagrams = DiagramTabs(self._text)
        self._written: set[Path] = set()
        #: Páginas y diagramas que ya estaban en la carpeta y esta generación no ha escrito
        self.stale_files: tuple[Path, ...] = ()
        self._payloads = EntityPayloads(self.headers, self._text, self._diagrams)
        # Nombres de antes de separar estos métodos en ``html/`` (9.9.2)
        self._render_collection_pages = self._collections.render_collection_pages
        self._build_storage_collection_dataset = self._collections.build_storage_collection_dataset
        self._build_table_collection_dataset = self._collections.build_table_collection_dataset
        self._build_view_collection_dataset = self._collections.build_view_collection_dataset
        self._build_routine_collection_dataset = self._collections.build_routine_collection_dataset
        self._build_table_payload = self._payloads.build_table_payload
        self._build_view_payload = self._payloads.build_view_payload
        self._populate_constraints_and_indices = self._payloads.populate_constraints_and_indices
        self._generate_svg_for_table = self._diagrams.generate_svg_for_table
        self._build_diagram_tab_payload = self._diagrams.build_diagram_tab_payload
        self._build_diagram_legend_payload = self._diagrams.build_diagram_legend_payload

    def _t(self, key: str, **params: Any) -> str:
        """Texto del catálogo ``doc_html`` en el idioma de salida."""
        return self._text.t(key, **params)

    def _header_aliases(self) -> dict[str, str]:
        """Cabecera visible → cabecera española equivalente, para que ``header_key`` (clases CSS) no dependa del idioma.

        En español no hay alias (la clase sale de la propia cabecera, como siempre). En otro idioma se emparejan por
        posición las cabeceras por defecto (``headers_config.json`` y ``headers_config.<locale>.json``) y las cabeceras
        ``col.*`` del catálogo ``doc_html``.
        """
        if self._tr.locale == "es":
            return {}
        spanish = Translator("es")
        aliases: dict[str, str] = {}
        data_dir: Path = self._doc_root / "data"
        localized_file: Path = data_dir / f"headers_config.{self._tr.locale}.json"
        if localized_file.is_file():
            base: dict[str, Any] = json.loads((data_dir / "headers_config.json").read_text(encoding="utf-8"))
            localized: dict[str, Any] = json.loads(localized_file.read_text(encoding="utf-8"))
            for section, spec in localized.get("headers", {}).items():
                base_values = base.get("headers", {}).get(section, {}).get("base", [])
                for local_value, base_value in zip(spec.get("base", []), base_values, strict=False):
                    aliases.setdefault(str(local_value), str(base_value))
        for key in ("section", "status", "message", "detail", "table", "view", "comment", "routine", "routine_type"):
            aliases.setdefault(self._t(f"col.{key}"), spanish.t(f"doc_html.col.{key}"))
        return aliases

    def generate_document(
        self,
        tables: list[tuple[Any, ...]],
        views: list[tuple[Any, ...]],
        routines: list[tuple[Any, ...]],
        data_provider: DocumentationManagerPort,
        output_target: Path,
        print_config: dict[str, Any] | None = None,
        graph_generator: GraphvizRelationshipGraphExt | None = None,
    ) -> None:
        """Genera la documentación HTML completa.

        Args:
            tables: lista de tablas.
            views: lista de vistas.
            routines: lista de rutinas.
            output_target: Carpeta de salida del sitio HTML.
            print_config: Configuración unificada de secciones y gráficos.
        """
        self.logger.info(f"🟢 Iniciando generación de documentación HTML para base de datos: {self.database}")

        resolved: dict[str, Any] = self._resolve_print_config(print_config, data_provider, output_target)
        include_database_info: bool = resolved.get("include_database_info", False)

        self.logger.debug(
            f"⚙️  Configuración HTML resuelta: "
            f"tables={resolved.get('include_tables', False)}, views={resolved.get('include_views', False)}, "
            f"storage={resolved.get('include_storage', False)}, database_info={include_database_info}, "
            f"database_info_flags={resolved.get('database_info_flags', [False, False])}"
        )

        # Diagnóstico: verificar si la información de BD está deshabilitada
        if not include_database_info:
            self.logger.info(
                "ℹ️  La información de la base de datos NO se incluirá en la documentación. "
                "Si desea incluirla, configure [imprimir.info_database] en el archivo TOML con imprimir_info_database = true"
            )

        generated_at: str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        self._written.clear()
        self._diagrams.written.clear()
        self._prepare_output_directories(output_target, resolved)

        storage_report: dict[str, Any] = (
            self._get_storage_report(data_provider=data_provider)
            if resolved["include_storage"]
            else {"sections": [], "total_rows": 0}
        )

        detail_template, index_template, collection_template = self._setup_templates(resolved["template_path"])

        database_info_entries: list[dict[str, str]] = (
            self._process_database_info(
                data_provider=data_provider,
                database_info_flags=resolved.get("database_info_flags", [False, False]),
                output_dir=output_target,
                generated_at=generated_at,
                detail_template=detail_template,
            )
            if resolved.get("include_database_info", False)
            else []
        )

        table_slug_map, view_slug_map, selected_routines, routine_slug_map, svg_navigation_links = (
            self._build_slug_maps_and_filters(tables, views, routines, resolved)
        )

        resolved_graph_generator: GraphvizRelationshipGraphExt | None = (
            graph_generator if resolved["include_diagrams"] else None
        )
        if resolved["include_diagrams"] and resolved_graph_generator is None:
            self.logger.debug("🟢 Inicializando generador de grafos para diagramas HTML")
            resolved_graph_generator = self._build_graph_generator(data_provider, resolved["diagram_options"])
        elif resolved_graph_generator is not None:
            self.logger.debug("♻️ Reutilizando generador de grafos compartido para diagramas HTML")

        tables_index: list[dict[str, str]] = self._process_tables(
            tables,
            detail_template,
            table_slug_map,
            resolved,
            data_provider,
            output_target,
            svg_navigation_links,
            generated_at,
            resolved_graph_generator,
        )

        views_index: list[dict[str, str]] = self._process_views(
            views, detail_template, view_slug_map, resolved, data_provider, output_target, generated_at
        )

        routines_index: list[dict[str, str]] = self._process_routines(
            selected_routines,
            detail_template,
            routine_slug_map,
            data_provider,
            output_target,
            generated_at,
        )

        storage_entries: list[dict[str, str]] = self._process_storage(
            storage_report, detail_template, output_target, generated_at
        )

        engine_conditions_entries: list[dict[str, str]] = (
            self._process_engine_conditions(data_provider, detail_template, output_target, generated_at)
            if resolved.get("include_engine_conditions", False)
            else []
        )

        collection_links: dict[str, str] = self._render_collection_pages(
            collection_template=collection_template,
            output_dir=output_target,
            generated_at=generated_at,
            tables_index=tables_index,
            views_index=views_index,
            routines_index=routines_index,
            storage_entries=storage_entries,
            storage_report=storage_report,
            data_provider=data_provider,
        )

        # Después de todo lo demás: «Qué no incluye este documento» recoge lo que no se haya podido leer
        schema_entries: list[dict[str, str]] = self._process_schema_sections(
            data_provider, detail_template, output_target, generated_at
        )

        self._render_index_page(
            index_template,
            generated_at,
            tables_index,
            views_index,
            routines_index,
            storage_entries,
            storage_report,
            resolved,
            output_target,
            database_info_entries,
            collection_links,
            engine_conditions_entries,
            schema_entries,
        )
        self.stale_files = self._find_stale_files(output_target)

    def _find_stale_files(self, output_dir: Path) -> tuple[Path, ...]:
        """Ficheros con nombre de página o de diagrama de la librería que no ha escrito esta generación.

        No se borran: el HTML no lleva un registro de lo que se generó, así que pueden ser del usuario.
        """
        written = self._written | self._diagrams.written
        found = [page for folder in self._PAGE_FOLDERS for page in (output_dir / folder).glob("*.html")]
        found += (output_dir / "graphs").glob("graphviz_ext_*.svg")
        return tuple(sorted(file for file in found if file not in written))

    def _resolve_print_config(
        self, print_config: dict[str, Any] | None, data_provider: DocumentationManagerPort, output_target: Path
    ) -> dict[str, Any]:
        """Resuelve la configuración de impresión normalizada."""
        normalized_config: dict[str, Any] = PrintConfigManager.normalize(print_config or data_provider.imprimir_config)
        return PrintConfigManager.resolve_for_html(
            config=normalized_config,
            output_dir=output_target,
            default_template_file=self.default_template_file,
        )

    def _prepare_output_directories(self, output_dir: Path, resolved: dict[str, Any]) -> None:
        """Prepara los directorios de salida necesarios."""
        output_dir.mkdir(parents=True, exist_ok=True)
        self._copy_offline_assets(output_dir)

        if resolved["include_tables"]:
            (output_dir / "tables").mkdir(parents=True, exist_ok=True)
        if resolved["include_views"]:
            (output_dir / "views").mkdir(parents=True, exist_ok=True)
        if resolved["include_procedures"] or resolved["include_functions"]:
            (output_dir / "routines").mkdir(parents=True, exist_ok=True)

    def _setup_templates(self, template_path: Path) -> tuple[Template, Template, Template]:
        """Configura el entorno de plantillas y devuelve las plantillas necesarias."""
        custom_detail_template: bool = template_path != self.default_template_file
        extra_search_paths: list[Path] = [template_path.parent] if custom_detail_template else []
        template_engine = TemplateEngine(
            templates_root=self.templates_root,
            extra_search_paths=extra_search_paths,
            translator=self._tr,
            header_aliases=self._header_aliases(),
        )

        detail_template_name: str = template_path.name if custom_detail_template else "pages/detail.html.j2"
        detail_template: Template = template_engine.get_template(detail_template_name)
        index_template: Template = template_engine.get_template("pages/index.html.j2")
        collection_template: Template = template_engine.get_template("pages/collection.html.j2")
        return detail_template, index_template, collection_template

    def _build_slug_maps_and_filters(
        self,
        tables: list[tuple[Any, ...]],
        views: list[tuple[Any, ...]],
        routines: list[tuple[Any, ...]],
        resolved: dict[str, Any],
    ) -> tuple[dict[str, str], dict[str, str], list[tuple[Any, ...]], dict[str, str], dict[str, str]]:
        """Construye mapas de slugs y filtra rutinas."""
        table_slug_map: dict[str, str] = (
            self._build_slug_map([row[0] for row in tables]) if resolved["include_tables"] else {}
        )
        view_slug_map: dict[str, str] = (
            self._build_slug_map([row[0] for row in views]) if resolved["include_views"] else {}
        )
        selected_routines: list[tuple[Any, ...]] = GeneratorRoutineRuntime.filter_by_flags(
            routines,
            include_procedures=resolved["include_procedures"],
            include_functions=resolved["include_functions"],
            include_non_procedure_as_function=True,
        )
        routine_slug_map: dict[str, str] = self._build_slug_map(
            [self._build_routine_key(routine) for routine in selected_routines]
        )
        svg_navigation_links: dict[str, str] = {
            table_name: f"../tables/{slug}.html" for table_name, slug in table_slug_map.items()
        }
        return (
            table_slug_map,
            view_slug_map,
            selected_routines,
            routine_slug_map,
            svg_navigation_links,
        )

    def _process_tables(
        self,
        tables: list[tuple[Any, ...]],
        detail_template: Template,
        table_slug_map: dict[str, str],
        resolved: dict[str, Any],
        data_provider: DocumentationManagerPort,
        output_dir: Path,
        svg_navigation_links: dict[str, str],
        generated_at: str,
        graph_generator: GraphvizRelationshipGraphExt | None = None,
    ) -> list[dict[str, str]]:
        """Procesa todas las tablas y genera sus páginas HTML."""
        tables_index: list[dict[str, str]] = []
        if not resolved["include_tables"]:
            return tables_index

        if resolved["include_diagrams"] and graph_generator is not None:
            level_kwargs: dict[str, Any] = self._diagrams.level_graph_kwargs(resolved["diagram_options"])
            graph_generator.prefetch(
                lambda table_name: graph_generator.pipe_level_graphs_ext(table_name=table_name, **level_kwargs),
                [row[0] for row in tables],
            )

        table_progress = TableProgress.of(data_provider, "html", len(tables))
        for row in tables:
            tabla, comentario, charset_collation = GeneratorTableRuntime.extract_table_row_data(row)
            table_progress.before(tabla)
            table_slug: str = table_slug_map[tabla]

            table_payload: dict[str, Any] = self._build_table_payload(
                table_name=tabla,
                file_stem=table_slug,
                comentario=comentario,
                charset_collation=charset_collation,
                data_provider=data_provider,
                section_flags=resolved["table_section_flags"],
                include_diagrams=resolved["include_diagrams"],
                graph_generator=graph_generator,
                diagram_options=resolved["diagram_options"],
                output_dir=output_dir,
                svg_navigation_links=svg_navigation_links,
                include_columns_charset=resolved.get("include_columns_charset", False),
            )
            table_rel_path: Path = Path("tables") / f"{table_slug}.html"
            table_output_file: Path = output_dir / table_rel_path

            self._render_detail_page(
                template=detail_template,
                output_file=table_output_file,
                entity_kind="tabla",
                entity=table_payload,
                generated_at=generated_at,
                storage_report=None,
            )

            tables_index.append(
                {
                    "name": tabla,
                    "comment": comentario or "",
                    "path": str(table_rel_path).replace("\\", "/"),
                }
            )
            table_progress.done(tabla)
        return tables_index

    def _process_views(
        self,
        views: list[tuple[Any, ...]],
        detail_template: Template,
        view_slug_map: dict[str, str],
        resolved: dict[str, Any],
        data_provider: DocumentationManagerPort,
        output_dir: Path,
        generated_at: str,
    ) -> list[dict[str, str]]:
        """Procesa todas las vistas y genera sus páginas HTML."""
        views_index: list[dict[str, str]] = []
        if not resolved["include_views"]:
            return views_index

        for vista, comentario in views:
            view_payload: dict[str, Any] = self._build_view_payload(
                view_name=vista,
                comentario=comentario,
                data_provider=data_provider,
                section_flags=resolved["view_section_flags"],
                include_diagrams=resolved.get("include_diagrams", False),
                diagram_options=resolved.get("diagram_options", {}),
                include_columns_charset=resolved.get("include_columns_charset", False),
            )
            view_slug: str = view_slug_map[vista]
            view_rel_path: Path = Path("views") / f"{view_slug}.html"
            view_output_file: Path = output_dir / view_rel_path

            self._render_detail_page(
                template=detail_template,
                output_file=view_output_file,
                entity_kind="vista",
                entity=view_payload,
                generated_at=generated_at,
                storage_report=None,
            )

            views_index.append(
                {
                    "name": vista,
                    "comment": comentario or "",
                    "path": str(view_rel_path).replace("\\", "/"),
                }
            )
        return views_index

    def _process_routines(
        self,
        routines: list[tuple[Any, ...]],
        detail_template: Template,
        routine_slug_map: dict[str, str],
        data_provider: DocumentationManagerPort,
        output_dir: Path,
        generated_at: str,
    ) -> list[dict[str, str]]:
        """Procesa todas las rutinas y genera sus páginas HTML."""
        routines_index: list[dict[str, str]] = []

        for routine in routines:
            routine_name, routine_type, routine_comment = GeneratorRoutineRuntime.normalize_entry(routine)
            routine_key: str = self._build_routine_key(routine)
            routine_payload: dict[str, Any] = self._payloads.build_routine_payload(
                routine_name=routine_name,
                routine_type=routine_type,
                comentario=routine_comment,
                data_provider=data_provider,
            )
            routine_slug: str = routine_slug_map[routine_key]
            routine_rel_path: Path = Path("routines") / f"{routine_slug}.html"
            routine_output_file: Path = output_dir / routine_rel_path

            self._render_detail_page(
                template=detail_template,
                output_file=routine_output_file,
                entity_kind="rutina",
                entity=routine_payload,
                generated_at=generated_at,
                storage_report=None,
            )

            routines_index.append(
                {
                    "name": routine_name,
                    "comment": routine_comment or "",
                    "path": str(routine_rel_path).replace("\\", "/"),
                    "routine_type": routine_type,
                }
            )
        return routines_index

    def _process_storage(
        self,
        storage_report: dict[str, Any],
        detail_template: Template,
        output_dir: Path,
        generated_at: str,
    ) -> list[dict[str, str]]:
        """Procesa secciones de almacenamiento y genera sus páginas HTML."""
        storage_entries: list[dict[str, str]] = []
        if not storage_report.get("sections"):
            return storage_entries

        storage_dir: Path = output_dir / "storage"
        storage_dir.mkdir(parents=True, exist_ok=True)
        storage_used_slugs: set[str] = set()

        for section in storage_report.get("sections", []):
            section_slug: str = self._build_unique_slug(str(section.get("query", "storage")), storage_used_slugs)
            storage_rel_path: Path = Path("storage") / f"{section_slug}.html"
            storage_output_file: Path = output_dir / storage_rel_path
            storage_payload: dict[str, Any] = {
                "name": str(section.get("title", self._t("storage.default_title"))),
                "ddl": str(section.get("sql", "") or ""),
            }
            single_section_report: dict[str, Any] = {
                "total_rows": len(section.get("rows", [])),
                "sections": [section],
            }
            self._render_detail_page(
                template=detail_template,
                output_file=storage_output_file,
                entity_kind="almacenamiento",
                entity=storage_payload,
                generated_at=generated_at,
                storage_report=single_section_report,
            )
            storage_entries.append(
                {
                    "name": str(section.get("title", self._t("storage.default_title"))),
                    "comment": str(section.get("message", "")),
                    "path": str(storage_rel_path).replace("\\", "/"),
                    "total_rows": str(len(section.get("rows", []))),
                }
            )
        return storage_entries

    def _process_schema_sections(
        self,
        data_provider: DocumentationManagerPort,
        detail_template: Template,
        output_dir: Path,
        generated_at: str,
    ) -> list[dict[str, str]]:
        """Páginas de triggers, secuencias y «Qué no incluye este documento» (9.9.0) y sus entradas del índice."""
        builder = schema_sections_of(data_provider)
        if builder is None:
            return []
        entries: list[dict[str, str]] = []
        for key in builder.keys():
            section = builder.build(key)
            rel_path: Path = Path("schema") / f"{key}.html"
            block: dict[str, Any] = {
                "title": "",
                "status": "",
                "headers": list(section.headers),
                "rows": [list(row) for row in section.rows],
            }
            self._render_detail_page(
                template=detail_template,
                output_file=output_dir / rel_path,
                entity_kind="esquema",
                entity={
                    "name": section.title,
                    "ddl": None,
                    "notices": list(section.notices),
                    "code_blocks": [{"title": title, "code": code} for title, code in section.code],
                },
                generated_at=generated_at,
                storage_report={"heading": section.title, "sections": [block] if section.rows else []},
            )
            comment: str = "" if section.rows else " ".join(section.notices)
            entries.append({"name": section.title, "comment": comment, "path": rel_path.as_posix()})
        return entries

    def _process_engine_conditions(
        self,
        data_provider: DocumentationManagerPort,
        detail_template: Template,
        output_dir: Path,
        generated_at: str,
    ) -> list[dict[str, str]]:
        """Genera la página «Condiciones del motor» (``EngineReadinessAdvisor``) y devuelve su entrada del índice."""
        section = EngineConditionsSectionBuilder.of(data_provider)
        rel_path: Path = Path("condiciones") / "condiciones-motor.html"
        worst_level: str = next((level for level, count in section.summary if count), "")
        blocks: list[dict[str, Any]] = [
            {
                "title": self._t("conditions.verification"),
                "status": "",
                "headers": [self._tr.t("audit.readiness.header.property"), self._tr.t("audit.readiness.header.value")],
                "rows": [list(item) for item in section.metadata],
            },
            {
                "title": self._t("conditions.summary"),
                "status": "",
                "headers": [self._tr.t("audit.readiness.header.level"), self._tr.t("audit.readiness.header.findings")],
                "rows": [[level, count] for level, count in section.summary],
                "numeric_columns": [1],
            },
            {
                "title": self._tr.t("audit.readiness.header.findings"),
                "status": worst_level,
                "headers": list(section.headers),
                "rows": [list(row) for row in section.rows],
            },
        ]
        self._render_detail_page(
            template=detail_template,
            output_file=output_dir / rel_path,
            entity_kind="condiciones del motor",
            entity={
                "name": dict(section.metadata).get(self._tr.t("audit.readiness.meta.engine"), self.database),
                "ddl": None,
                "notices": list(section.notices),
            },
            generated_at=generated_at,
            storage_report={
                "heading": self._t("conditions.heading"),
                "sections": [block for block in blocks if block["rows"]],
            },
        )
        counts: str = " · ".join(f"{count} {level}" for level, count in section.summary if count)
        return [
            {
                "name": self._tr.t("audit.readiness.title"),
                "comment": counts or (section.notices[0] if section.notices else ""),
                "path": str(rel_path).replace("\\", "/"),
            }
        ]

    def _process_database_info(
        self,
        data_provider: DocumentationManagerPort,
        database_info_flags: list[bool],
        output_dir: Path,
        generated_at: str,
        detail_template: Template | None,
    ) -> list[dict[str, str]]:
        """Procesa información de la base de datos (versión, charset, collation) y genera página HTML."""
        database_info_entries: list[dict[str, str]] = []

        self.logger.debug(
            f"🔍 _process_database_info() llamado con flags={database_info_flags}, template={'sí' if detail_template else 'no'}"
        )

        if not any(database_info_flags):
            self.logger.debug("⏭️  Sin flags activados, retornando vacío")
            return database_info_entries

        if detail_template is None:
            self.logger.debug("⏭️  Sin template de detalle, retornando vacío")
            return database_info_entries

        try:
            self.logger.info(f"📚 Procesando información de BD con flags: {database_info_flags}")
            info_dir: Path = output_dir / "info"
            info_dir.mkdir(parents=True, exist_ok=True)

            properties_list: list[list[str]] = GeneratorDatabaseInfoRuntime.collect_database_info_rows(
                data_provider=data_provider,
                database_info_flags=database_info_flags,
                logger=self.logger,
                include_error_rows=False,
                translator=self._tr,
            )
            self.logger.debug(f"📊 Propiedades recolectadas: {len(properties_list)} items")

            if properties_list:
                database_info_entries = self._render_database_info_page(
                    data_provider,
                    database_info_flags,
                    output_dir,
                    generated_at,
                    detail_template,
                    properties_list,
                )
            else:
                self.logger.warning("⚠️  No se recolectaron propiedades de BD")

        except DatabaseException as error:
            self.logger.error(f"❌ Error procesando información de BD: {error}", exc_info=True)

        return database_info_entries

    def _render_database_info_page(
        self,
        data_provider: DocumentationManagerPort,
        database_info_flags: list[bool],
        output_dir: Path,
        generated_at: str,
        detail_template: Template,
        properties_list: list[list[str]],
    ) -> list[dict[str, str]]:
        """Renderiza la página de información de BD."""
        info_rel_path: Path = Path("info") / "database-info.html"
        info_output_file: Path = output_dir / info_rel_path

        sql_queries: list[str] = GeneratorDatabaseInfoRuntime.collect_database_info_query_templates(
            data_provider=data_provider,
            database_info_flags=database_info_flags,
            logger=self.logger,
        )
        combined_sql: str = "\n\n".join(sql_queries) if sql_queries else ""
        self.logger.debug(f"📋 SQL combinado: {len(combined_sql)} caracteres")

        database_info_payload: dict[str, Any] = {
            "name": self._t("info.name"),
            "ddl": combined_sql,
        }

        database_info_section: dict[str, Any] = {
            "title": self._t("info.section_title"),
            "rows": properties_list,
            "sql": combined_sql,
        }

        database_info_report: dict[str, Any] = {
            "total_rows": len(properties_list),
            "sections": [database_info_section],
        }

        self.logger.debug(f"📄 Renderizando página de detalle: {info_output_file}")
        self._render_detail_page(
            template=detail_template,
            output_file=info_output_file,
            entity_kind="información",
            entity=database_info_payload,
            generated_at=generated_at,
            storage_report=database_info_report,
        )

        self.logger.info(f"✅ Información de BD generada: {info_output_file}")
        return [
            {
                "name": self._t("info.name"),
                "comment": self._t("info.count", count=len(properties_list)),
                "path": str(info_rel_path).replace("\\", "/"),
            }
        ]

    def _render_index_page(
        self,
        index_template: Template,
        generated_at: str,
        tables_index: list[dict[str, str]],
        views_index: list[dict[str, str]],
        routines_index: list[dict[str, str]],
        storage_entries: list[dict[str, str]],
        storage_report: dict[str, Any],
        resolved: dict[str, Any],
        output_dir: Path,
        database_info_entries: list[dict[str, str]] | None = None,
        collection_links: dict[str, str] | None = None,
        engine_conditions_entries: list[dict[str, str]] | None = None,
        schema_entries: list[dict[str, str]] | None = None,
    ) -> None:
        """Renderiza y escribe la página de índice."""
        if database_info_entries is None:
            database_info_entries = []
        if collection_links is None:
            collection_links = {}
        tables_index.sort(key=lambda item: str(item.get("name", "")).lower())
        views_index.sort(key=lambda item: str(item.get("name", "")).lower())
        routines_index.sort(
            key=lambda item: (
                str(item.get("routine_type", "")).lower(),
                str(item.get("name", "")).lower(),
            )
        )

        procedures_index: list[dict[str, str]] = [
            item for item in routines_index if str(item.get("routine_type", "")).upper() == "PROCEDURE"
        ]
        functions_index: list[dict[str, str]] = [
            item for item in routines_index if str(item.get("routine_type", "")).upper() == "FUNCTION"
        ]
        inventory_summary: list[dict[str, Any]] = self._build_inventory_summary(
            tables_index=tables_index,
            views_index=views_index,
            procedures_index=procedures_index,
            functions_index=functions_index,
            storage_report=storage_report,
        )

        default_content_path: str = self._get_default_content_path(
            tables_index,
            views_index,
            procedures_index,
            functions_index,
            routines_index,
            storage_entries,
        )

        rendered_index: str = index_template.render(
            database=self.database,
            generated_at=generated_at,
            tables=tables_index,
            views=views_index,
            procedures=procedures_index,
            functions=functions_index,
            storage=storage_entries,
            storage_total_rows=int(storage_report.get("total_rows", 0) or 0),
            database_info=database_info_entries,
            engine_conditions=engine_conditions_entries or [],
            schema_sections=schema_entries or [],
            routines=routines_index,
            inventory_summary=inventory_summary,
            collection_links=collection_links,
            default_content_path=default_content_path,
            page_size=resolved["html_items_per_page"],
        )

        index_file: Path = Path(output_dir) / "index.html"
        index_file.write_text(rendered_index, encoding="utf-8", errors="replace")
        self.logger.info(f"✅ Índice HTML generado: {index_file}")

    def _build_inventory_summary(
        self,
        *,
        tables_index: list[dict[str, str]],
        views_index: list[dict[str, str]],
        procedures_index: list[dict[str, str]],
        functions_index: list[dict[str, str]],
        storage_report: dict[str, int],
    ) -> list[dict[str, Any]]:
        """Construye el resumen visual de inventario para el índice HTML."""
        summary_rows: list[tuple[str, int]] = GeneratorInventoryRuntime.build_summary_rows(
            tables_count=len(tables_index),
            views_count=len(views_index),
            routines_count=0,
            procedures_count=len(procedures_index),
            functions_count=len(functions_index),
            storage_count=int(storage_report.get("total_rows", 0)),
            include_routines=False,
        )
        # Filas en orden estable (sin «Rutinas»): la clave de estilo va por posición, no por el texto de la etiqueta
        keys: tuple[str, ...] = ("tables", "views", "procedures", "functions", "storage")
        return [
            {
                "label": self._t(f"inventory.{key}"),
                "count": count,
                "accent": key,
                "collection_key": key,
            }
            for key, (_label, count) in zip(keys, summary_rows, strict=True)
        ]

    def _get_default_content_path(
        self,
        tables_index: list[dict[str, str]],
        views_index: list[dict[str, str]],
        procedures_index: list[dict[str, str]],
        functions_index: list[dict[str, str]],
        routines_index: list[dict[str, str]],
        storage_entries: list[dict[str, str]],
    ) -> str:
        """Determina la ruta de contenido por defecto para el índice."""
        candidates = [
            tables_index,
            views_index,
            procedures_index,
            functions_index,
            routines_index,
            storage_entries,
        ]
        for candidate_list in candidates:
            if candidate_list:
                return candidate_list[0]["path"]
        return ""

    def _build_unique_slug(self, raw_name: str, used_slugs: set[str]) -> str:
        """Construye un slug único para nombres de tablas/vistas."""
        normalized: str = "".join(char.lower() if char.isalnum() else "-" for char in raw_name)
        normalized = "-".join(part for part in normalized.split("-") if part)
        base_slug: str = normalized[: self._MAX_FILE_STEM].rstrip("-") or "item"

        candidate: str = base_slug
        suffix = 2
        while candidate in used_slugs:
            candidate = f"{base_slug}-{suffix}"
            suffix += 1

        used_slugs.add(candidate)
        return candidate

    def _build_slug_map(self, names: list[str]) -> dict[str, str]:
        """Genera un mapa nombre->slug único preservando orden de entrada."""
        used_slugs: set[str] = set()
        slug_map: dict[str, str] = {}
        for name in names:
            slug_map[name] = self._build_unique_slug(name, used_slugs)
        return slug_map

    def _build_routine_key(self, routine: tuple[Any, ...]) -> str:
        """Construye clave estable para slugs de rutina."""
        routine_name, routine_type, _ = GeneratorRoutineRuntime.normalize_entry(routine)
        return f"{routine_type}:{routine_name}"

    def _render_detail_page(
        self,
        template: Any,
        output_file: Path,
        entity_kind: str,
        entity: dict[str, Any],
        generated_at: str,
        storage_report: dict[str, Any] | None,
    ) -> None:
        """Renderiza una página de detalle (tabla o vista)."""
        rendered = template.render(
            database=self.database,
            generated_at=generated_at,
            entity_kind=entity_kind,
            entity_label=self._t(self._ENTITY_LABEL_KEYS.get(entity_kind, "kind.tabla")),
            entity=entity,
            headers=self.headers,
            storage=storage_report or {},
        )
        output_file.parent.mkdir(parents=True, exist_ok=True)
        output_file.write_text(rendered, encoding="utf-8", errors="replace")
        self._written.add(output_file)

    def _get_storage_report(self, data_provider: DocumentationManagerPort) -> dict[str, Any]:
        """Obtiene reporte de almacenamiento para incluirlo en páginas HTML."""
        try:
            report: dict[str, Any] = data_provider.get_storage_inventory_report()
        except DatabaseException as error:
            report = {
                "sections": [
                    {
                        "title": self._t("storage.default_title"),
                        "status": "error",
                        "message": self._t("storage.error", error=sanitize_error_message(error)),
                        "headers": [],
                        "rows": [],
                    }
                ],
                "total_rows": 0,
            }

        sections: list[dict[str, Any]] = list(report.get("sections", []))
        for section in sections:
            rows: list[list[Any]] = list(section.get("rows", []))
            headers: list[str] = [str(h) for h in section.get("headers", [])]
            numeric_columns: list[int] = [int(idx) for idx in section.get("numeric_columns", [])]
            if not headers and rows:
                max_cols: int = max(len(row) for row in rows)
                headers = [self._t("col.column_n", n=idx) for idx in range(1, max_cols + 1)]
            section["headers"] = headers
            section["numeric_columns"] = numeric_columns
            section["rows"] = [[str(value) if value is not None else "" for value in row] for row in rows]
        report["sections"] = sections
        return report

    def _copy_offline_assets(self, output_dir: Path) -> None:
        """Copia assets estáticos (incluyendo subcarpetas) para funcionamiento offline del HTML."""
        source_assets_dir: Path = self._doc_root / "data" / "html_assets"
        target_assets_dir: Path = output_dir / "assets"

        if not source_assets_dir.exists() or not source_assets_dir.is_dir():
            self.logger.warning(f"⚠️ No se encontraron assets HTML offline en {source_assets_dir}")
            return

        target_assets_dir.mkdir(parents=True, exist_ok=True)
        for source_item in source_assets_dir.iterdir():
            target_item: Path = target_assets_dir / source_item.name
            if source_item.is_file():
                shutil.copy2(source_item, target_item)
            elif source_item.is_dir():
                # Copiar carpeta recursivamente (ej. icons/)
                if target_item.exists():
                    shutil.rmtree(target_item)
                shutil.copytree(source_item, target_item)

    def _build_graph_generator(self, data_provider: Any, options: dict[str, Any]) -> GraphvizRelationshipGraphExt:
        """Crea el generador de grafos cuando el orquestador no ha pasado uno."""
        return build_graph_generator_from_options(data_provider.db_manager, options, self._tr)
