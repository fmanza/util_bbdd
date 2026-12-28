"""Orquestación interna del flujo documental."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from ....analysis.graphviz_ext import GraphvizRelationshipGraphExt

from ...._core.exceptions import DatabaseException, DocumentationConfigError, DocumentationRenderError, carried
from ...._core.i18n import Translator
from ...._core.sanitize import sanitize_error_message
from ....metadata.model import TableDdlMeta
from ....progress import ProgressReporter
from ...domain.models import (
    DocumentationBootstrapState,
    DocumentationFormatPlan,
    DocumentationSettings,
    EngineConditionsSection,
)
from ...domain.services import DocumentationGraphDomainService
from ...domain.table_filter import FILTER_KEY, TableFilter
from .._internal_ports import (
    HeadersRuntimePort,
    MetadataRuntimeFactoryPort,
    MetadataRuntimePort,
    PrintConfigPolicyPort,
    RendererRegistryPort,
    StorageReportServicePort,
)
from ..ports import (
    DocumentationBackendPort,
    EngineReadinessSourcePort,
    LoggerProtocol,
    OutputCache,
    OutputPolicyPort,
)
from .catalog_rows import CatalogRows
from .engine_conditions import EngineConditionsSectionBuilder
from .schema_sections import SchemaInventory, SchemaSectionsBuilder

_UNSET_DATABASE_CHARSET_COLLATION: object = object()


class DocumentationBootstrap:
    """Resuelve la configuración de una documentación y, al generar, su estado inicial.

    :meth:`settings` no consulta la base de datos (valida ``imprimir``, formatos, cabeceras y plantilla Word);
    :meth:`build` resuelve el nombre de salida y lee el inventario del catálogo.
    """

    def __init__(
        self,
        *,
        db_manager: DocumentationBackendPort,
        directorio_salida: Path,
        fichero_salida: Path | None,
        imprimir: dict[str, Any] | None,
        formatos: list[str] | None,
        headers_file: Path,
        output_cache: OutputCache,
        batch_window_seconds: int,
        print_config_policy: PrintConfigPolicyPort,
        headers_runtime: HeadersRuntimePort,
        output_policy: OutputPolicyPort,
        output_lock: AbstractContextManager[Any] | None = None,
        word_template_check: Callable[[Path], None] | None = None,
        excel_template_check: Callable[[Path], None] | None = None,
        translator: Translator | None = None,
    ) -> None:
        self._translator = translator
        self._db_manager = db_manager
        self._directorio_salida = directorio_salida
        self._fichero_salida = fichero_salida
        self._imprimir = imprimir
        self._formatos = formatos
        self._headers_file = headers_file
        self._output_cache = output_cache
        self._batch_window_seconds = batch_window_seconds
        self._print_config_policy = print_config_policy
        self._headers_runtime = headers_runtime
        self._output_policy = output_policy
        self._output_lock: AbstractContextManager[Any] = output_lock or nullcontext()
        self._word_template_check = word_template_check
        self._excel_template_check = excel_template_check

    def settings(self) -> DocumentationSettings:
        """Valida y normaliza la configuración.

        Raises:
            DocumentationConfigError: ``imprimir`` no es un diccionario, un formato no está soportado, el fichero de
                cabeceras no existe o está mal formado, o la plantilla Word indicada no es un fichero (o, con
                ``word_template_check``, no se puede abrir o le faltan estilos), la plantilla Excel no existe o no se
                puede usar (``excel_template_check``), ``markdown.mermaid_js`` no es un fichero (5.3.0) o
                ``markdown.mermaid_js_ref`` no es una ruta relativa ni una URL ``https://`` válidas, o viene junto con
                ``mermaid_js`` (5.4.0).
        """
        try:
            print_config = self._print_config_policy.normalize(self._imprimir)
            formatos = self._output_policy.normalize_output_formats(self._formatos)
            headers_config = self._headers_runtime.load_headers_config(self._headers_file)
            headers = self._headers_runtime.build_headers(headers_config)
        except (TypeError, ValueError, KeyError, OSError) as error:
            raise DocumentationConfigError(str(error), operation="DOCUMENTATION", **carried(error)) from error
        template: Any = print_config.get("plantilla_word")
        if "word" in formatos and template is not None:
            template_path = Path(template).expanduser()
            if not template_path.is_file():
                raise DocumentationConfigError(
                    f"Plantilla Word no encontrada: {template}",
                    operation="DOCUMENTATION",
                    code="DOC_WORD_TEMPLATE_NOT_FOUND",
                    params={"file": template_path.name},
                )
            if self._word_template_check is not None:
                self._word_template_check(template_path)
        excel_template: Any = print_config.get("plantilla_excel")
        if "excel" in formatos and excel_template is not None:
            excel_path = Path(excel_template).expanduser()
            if not excel_path.is_file():
                raise DocumentationConfigError(
                    f"Plantilla Excel no encontrada: {excel_template}",
                    operation="DOCUMENTATION",
                    code="DOC_EXCEL_TEMPLATE_NOT_FOUND",
                    params={"file": excel_path.name},
                )
            if self._excel_template_check is not None:
                self._excel_template_check(excel_path)
        self._check_markdown_files(print_config, formatos)
        return DocumentationSettings(
            print_config=print_config,
            formatos=formatos,
            headers_config=headers_config,
            headers=headers,
            table_style=str(print_config.get("table_style", "Table Grid")),
        )

    @staticmethod
    def _check_markdown_files(print_config: dict[str, Any], formatos: list[str]) -> None:
        """Ficheros que usa el Markdown y que da el usuario (5.3.0): deben existir antes de generar nada."""
        if "markdown" not in formatos:
            return
        markdown_cfg: dict[str, Any] = dict(print_config.get("markdown") or {})
        mermaid_js: Any = markdown_cfg.get("mermaid_js")
        if mermaid_js is not None and not Path(mermaid_js).expanduser().is_file():
            raise DocumentationConfigError(
                f"markdown.mermaid_js no es un fichero: {mermaid_js}",
                operation="DOCUMENTATION",
                code="DOC_MERMAID_JS_NOT_FOUND",
                params={"file": Path(mermaid_js).name},
            )
        mermaid_ref: Any = markdown_cfg.get("mermaid_js_ref")
        if mermaid_ref is not None:
            if mermaid_js is not None:
                raise DocumentationConfigError(
                    "markdown.mermaid_js y markdown.mermaid_js_ref son excluyentes: copia un fichero o referencia uno "
                    "ya publicado",
                    operation="DOCUMENTATION",
                    code="DOC_MERMAID_JS_EXCLUSIVE",
                )
            reason = DocumentationBootstrap._mermaid_ref_error(str(mermaid_ref))
            if reason is not None:
                raise DocumentationConfigError(
                    f"markdown.mermaid_js_ref no válido ({reason}): {mermaid_ref!r}",
                    operation="DOCUMENTATION",
                    code="DOC_MERMAID_JS_REF_INVALID",
                    params={"value": str(mermaid_ref), "reason": reason},
                )

    @staticmethod
    def _mermaid_ref_error(ref: str) -> str | None:
        """Motivo por el que ``markdown.mermaid_js_ref`` (5.4.0) no vale, o None.

        Vale una URL ``https://`` con host o una ruta POSIX relativa a ``docs/`` que no salga de ella (sin ``\\``, sin
        ``/`` inicial, sin ``:`` —letras de unidad y esquemas como ``javascript:``— y sin segmentos vacíos, ``.`` ni
        ``..``). Sin espacios ni caracteres de control en ningún caso.
        """
        if not ref or any(char.isspace() or not char.isprintable() for char in ref):
            return "vacío, con espacios o con caracteres de control"
        if "://" in ref or ref.startswith("//"):
            parts = urlsplit(ref)
            if parts.scheme != "https" or not parts.netloc or "\\" in ref:
                return "solo se admiten URL https:// con host"
            return None
        if "\\" in ref or ":" in ref or ref.startswith("/"):
            return "debe ser una ruta relativa a docs/ en formato POSIX o una URL https://"
        if any(segment in {"", ".", ".."} for segment in ref.split("/")):
            return "la ruta no puede tener segmentos vacíos, '.' ni '..'"
        return None

    def build(self, settings: DocumentationSettings) -> DocumentationBootstrapState:
        """Nombre de salida (reutilizado entre generaciones seguidas) e inventario del catálogo (lee la BD)."""
        with self._output_lock:
            resolved_output = self._output_policy.resolve_document_output_filename(
                fichero_salida=self._fichero_salida,
                db_manager=self._db_manager,
                output_dir=self._directorio_salida,
                output_cache=self._output_cache,
                batch_window_seconds=self._batch_window_seconds,
            )
        # D1 (ADR-003): el catálogo se lee por lotes, una consulta por tipo de objeto y no por tabla
        catalog = CatalogRows(lambda kinds: self._db_manager.get_schema_metadata(kinds=kinds))
        tablas = catalog.tables()
        vistas = catalog.views(self._translator)
        filtradas = (0, 0)
        # 5.5.0: un único punto de filtrado para todos los formatos (los renderers ven solo lo que se documenta)
        table_filter = TableFilter.from_config(settings.print_config.get(FILTER_KEY))
        frontera: list[str] = []
        if table_filter is not None:
            antes = (len(tablas), len(vistas))
            tablas = [row for row in tablas if table_filter.matches(str(row[0]))]
            vistas = [row for row in vistas if table_filter.matches(str(row[0]))]
            filtradas = (antes[0] - len(tablas), antes[1] - len(vistas))
            if table_filter.frontier:
                frontera = table_filter.frontier_of((str(row[0]) for row in tablas), catalog.foreign_key_edges())
        return DocumentationBootstrapState(
            settings=settings,
            directorio_salida=self._directorio_salida,
            fichero_salida=resolved_output,
            tablas=tablas,
            vistas=vistas,
            rutinas=catalog.routines(),
            catalog=catalog,
            table_filter=table_filter,
            frontera=frontera,
            filtradas=filtradas,
        )


@dataclass(slots=True)
class DocumentationSession:
    """Estado efímero de una generación: lo que ven los renderers como ``data_provider``."""

    logger: LoggerProtocol
    db_manager: DocumentationBackendPort
    database: str
    imprimir_config: dict[str, Any]
    formatos: list[str]
    directorio_salida: Path
    fichero_salida: Path
    headers: dict[str, list[str]]
    table_style: str
    tablas: list[Any]
    vistas: list[Any]
    rutinas: list[Any]
    output_policy: OutputPolicyPort
    metadata_runtime: MetadataRuntimePort
    storage_report_service: StorageReportServicePort
    catalog: CatalogRows | None = None
    #: 5.5.0: filtro aplicado (None = todas) y tablas de su frontera; los renderers los leen para marcar y listar
    table_filter: TableFilter | None = None
    frontera: list[str] = field(default_factory=list)
    #: 9.9.0: tablas y vistas que quita el filtro, y lo que no se pudo leer (``{(tipo, objeto): motivo}``)
    filtradas: tuple[int, int] = (0, 0)
    unread: dict[tuple[str, str], str] = field(default_factory=dict)
    _ddl_by_schema: bool = True
    _ddl_cache: dict[tuple[str, str, str], str] | None = None
    _database_version_cache: str | None = ""
    _database_charset_collation_cache: dict[str, Any] | None | object = _UNSET_DATABASE_CHARSET_COLLATION
    _columns_charset_collation_cache: dict[str, list[tuple[str, str | None, str | None]] | None] | None = None
    _storage_inventory_report_cache: dict[str, Any] | None = None
    _engine_conditions_cache: EngineConditionsSection | None = None
    #: Progreso y cancelación de la generación (4.1.0): lo usan el orquestador y los renderers (``TableProgress``)
    progress: ProgressReporter = field(default_factory=lambda: ProgressReporter("documentation"))
    #: Idioma de salida (5.10.0): lo usan los renderers y las secciones comunes (condiciones del motor).
    translator: Translator = field(default_factory=Translator)

    @classmethod
    def from_state(
        cls,
        state: DocumentationBootstrapState,
        *,
        db_manager: DocumentationBackendPort,
        logger: LoggerProtocol,
        output_policy: OutputPolicyPort,
        metadata_runtime_factory: MetadataRuntimeFactoryPort,
        storage_report_service: StorageReportServicePort,
    ) -> DocumentationSession:
        """Construye la sesión de una generación a partir de su estado inicial."""
        query_context_database = db_manager.get_query_context_database()
        resolved_database = output_policy.resolve_generator_database_context(
            db_type=db_manager.db_type,
            database=db_manager.database,
            conn_params=db_manager.conn_params or {},
            query_context_database=str(query_context_database or "").strip(),
        )
        settings: DocumentationSettings = state.settings
        return cls(
            logger=logger,
            db_manager=db_manager,
            database=resolved_database,
            imprimir_config=settings.print_config,
            formatos=list(settings.formatos),
            directorio_salida=state.directorio_salida,
            fichero_salida=state.fichero_salida,
            headers=settings.headers,
            table_style=settings.table_style,
            tablas=state.tablas,
            vistas=state.vistas,
            rutinas=state.rutinas,
            output_policy=output_policy,
            metadata_runtime=metadata_runtime_factory.create(logger=logger),
            storage_report_service=storage_report_service,
            catalog=state.catalog,
            table_filter=state.table_filter,
            frontera=list(state.frontera),
            filtradas=state.filtradas,
            _ddl_cache={},
            _columns_charset_collation_cache={},
        )

    @property
    def db_type(self) -> str:
        """Expone el tipo de motor resuelto para los generadores."""
        return self.db_manager.db_type

    @property
    def conn_params(self) -> dict[str, Any]:
        """Expone parámetros de conexión requeridos por puertos de naming."""
        return self.db_manager.conn_params

    def get_query_context_database(self) -> str:
        """Delega la resolución del contexto de consulta al manager real."""
        return self.db_manager.get_query_context_database()

    def get_tables(self) -> list[tuple[Any, ...]]:
        """Devuelve tablas cargadas en la sesión actual."""
        return list(self.tablas)

    def get_views(self) -> list[tuple[Any, ...]]:
        """Devuelve vistas cargadas en la sesión actual."""
        return list(self.vistas)

    def get_routines(self) -> list[tuple[Any, ...]]:
        """Devuelve rutinas cargadas en la sesión actual."""
        return list(self.rutinas)

    def get_ddl(self, tabla: str) -> str:
        """DDL de una tabla, con un comentario delante si es una reconstrucción y no el texto del motor (9.9.0).

        Raises:
            DatabaseException: No se pudo leer; queda anotado para «Qué no incluye este documento».
        """
        return self._get_cached_scalar(("ddl", "table", tabla), lambda: self._load_table_ddl(tabla))

    def _load_table_ddl(self, tabla: str) -> str:
        try:
            ddl = self._schema_table_ddl(tabla) or self._single_table_ddl(tabla)
        except DatabaseException as error:
            self.unread[("DDL", tabla)] = sanitize_error_message(error)
            raise
        if ddl.origin == "engine" or not ddl.text:
            return ddl.text
        return f"-- {self.translator.t(f'doc.ddl.{ddl.origin}')}\n{ddl.text}"

    def _single_table_ddl(self, tabla: str) -> TableDdlMeta:
        getter: Callable[[str], TableDdlMeta] | None = getattr(self.db_manager, "get_table_ddl", None)
        return getter(tabla) if getter else TableDdlMeta(tabla, self.db_manager.get_ddl(tabla), "engine")

    def _schema_table_ddl(self, tabla: str) -> TableDdlMeta | None:
        """DDL leído con el schema entero (una consulta); si esa consulta falla, se lee tabla a tabla."""
        if not self._ddl_by_schema:
            return None
        try:
            return self._catalog().table_ddl(tabla)
        except Exception as error:  # noqa: BLE001 - optimización: cualquier fallo deja el camino por tabla
            self._ddl_by_schema = False
            self.logger.warning(f"DDL del schema no disponible, se lee tabla a tabla: {type(error).__name__}")
            return None

    def schema_sections(self) -> SchemaSectionsBuilder:
        """Triggers, secuencias, ``CHECK`` y «Qué no incluye este documento» (9.9.0)."""
        return SchemaSectionsBuilder(
            catalog=self._catalog(),
            db_type=self.db_type,
            config=self.imprimir_config,
            inventory=SchemaInventory(
                tables=tuple(str(row[0]) for row in self.tablas),
                views=tuple(str(row[0]) for row in self.vistas),
                routines=tuple(self.rutinas),
                filtered_tables=self.filtradas[0],
                filtered_views=self.filtradas[1],
                filtered=self.table_filter is not None,
            ),
            unread=self.unread,
            translator=self.translator,
        )

    def _catalog(self) -> CatalogRows:
        if self.catalog is None:
            self.catalog = CatalogRows(lambda kinds: self.db_manager.get_schema_metadata(kinds=kinds))
        return self.catalog

    def get_schema_metadata(self, schema: str | None = None, **kwargs: Any) -> Any:
        """Lectura por lotes del origen (la usa también ``analysis`` para el índice de relaciones)."""
        return self.db_manager.get_schema_metadata(schema, **kwargs)

    def get_view_ddl(self, vista: str) -> str:
        """DDL de una vista (``CREATE VIEW … AS`` + la definición que guarda el motor)."""
        return self._catalog().view_ddl(vista)

    def get_columns(self, tabla: str) -> list[Any]:
        """Columnas neutras de una tabla o vista (ver ``catalog_rows``)."""
        return self._catalog().columns(tabla, self.translator)

    def get_routine_ddl(self, rutina: str, tipo_rutina: str) -> str:
        """Definición completa de una rutina."""
        return self._catalog().routine_ddl(rutina, tipo_rutina)

    def get_routine_parameters(self, rutina: str, tipo_rutina: str) -> list[Any]:
        """Parámetros ``(modo, nombre, tipo, por defecto, posición)`` de una rutina."""
        return self._catalog().routine_parameters(rutina, tipo_rutina)

    def get_primary_keys(self, tabla: str) -> list[Any]:
        """Columnas de la clave primaria ``[(columna,), …]``."""
        return self._catalog().primary_keys(tabla)

    def get_foreign_keys(self, tabla: str) -> list[Any]:
        """Claves foráneas por par de columnas."""
        return self._catalog().foreign_keys(tabla)

    def get_unique_constraints(self, tabla: str) -> list[Any]:
        """Restricciones únicas ``(restricción, columna)``."""
        return self._catalog().unique_constraints(tabla)

    def get_indices(self, tabla: str) -> list[Any]:
        """Índices ``(índice, columna, Sí/No, método)``."""
        return self._catalog().indices(tabla, self.translator)

    def get_database_version(self) -> str | None:
        """Obtiene y cachea la versión de la base de datos."""
        if self._database_version_cache == "":
            self._database_version_cache = self.metadata_runtime.get_database_version_metadata(
                db_manager=self.db_manager
            )
        return self._database_version_cache or None

    def get_database_charset_collation(self) -> dict[str, Any] | None:
        """Obtiene y cachea charset/collation de base de datos."""
        if self._database_charset_collation_cache is _UNSET_DATABASE_CHARSET_COLLATION:
            self._database_charset_collation_cache = self.metadata_runtime.get_database_charset_collation_metadata(
                db_manager=self.db_manager,
            )
        return (
            self._database_charset_collation_cache if isinstance(self._database_charset_collation_cache, dict) else None
        )

    def get_columns_charset_collation(self, tabla: str) -> list[tuple[str, str | None, str | None]] | None:
        """Obtiene y cachea charset/collation por columna."""
        if self._columns_charset_collation_cache is None:
            self._columns_charset_collation_cache = {}
        if tabla not in self._columns_charset_collation_cache:
            self._columns_charset_collation_cache[tabla] = self.metadata_runtime.get_columns_charset_collation_metadata(
                db_manager=self.db_manager,
                table_name=tabla,
            )
        return self._columns_charset_collation_cache[tabla]

    def get_storage_inventory_report(self) -> dict[str, Any]:
        """Obtiene y cachea el inventario de almacenamiento."""
        if self._storage_inventory_report_cache is None:
            self._storage_inventory_report_cache = self.storage_report_service.get_storage_inventory_report(
                db_manager=self.db_manager,
                logger=self.logger,
                print_config=self.imprimir_config,
            )
        return self._storage_inventory_report_cache

    def get_engine_conditions(self) -> EngineConditionsSection:
        """Sección «Condiciones del motor», verificada una sola vez por generación (la comparten los formatos).

        Un origen que no cumple ``EngineReadinessSourcePort`` o que falla al verificar no interrumpe la generación:
        la sección lleva el aviso correspondiente.
        """
        if self._engine_conditions_cache is None:
            builder = EngineConditionsSectionBuilder(self.headers.get("CONDICIONES_MOTOR"), self.translator)
            source = self.db_manager
            if not isinstance(source, EngineReadinessSourcePort):
                section = builder.build(None)
            else:
                try:
                    section = builder.build(source.get_engine_readiness())
                except Exception as exc:
                    self.logger.warning(
                        f"No se pudieron verificar las condiciones del motor: {type(exc).__name__}", exc_info=True
                    )
                    section = builder.unavailable(
                        self.translator.t("doc.engine_conditions.notice.failed", error=type(exc).__name__)
                    )
            self._engine_conditions_cache = section
        return self._engine_conditions_cache

    def _get_cached_scalar(self, cache_key: tuple[str, str, str], loader: Callable[[], str]) -> str:
        """Resuelve un valor escalar con cache local por sesión."""
        if self._ddl_cache is None:
            self._ddl_cache = {}
        if cache_key not in self._ddl_cache:
            self._ddl_cache[cache_key] = loader()
        return self._ddl_cache[cache_key]

    def resolve_output_path(self, output_format: str, extension: str | None = None) -> Path:
        """Resuelve el directorio o fichero de salida para un formato."""
        output_dir: Path = self.output_policy.get_format_output_dir(
            self.directorio_salida,
            self.fichero_salida,
            output_format,
        )
        if extension is None:
            return output_dir

        # Se añade, no se sustituye: with_suffix cortaría «informe v1.2» en «informe v1»
        return output_dir / f"{self.output_policy.get_output_base_filename(self.fichero_salida)}{extension}"


class DocumentationOutputPlanner:
    """Convierte una sesión documental en planes de salida ejecutables."""

    def __init__(self, session: DocumentationSession, renderer_registry: RendererRegistryPort) -> None:
        self._session = session
        self._renderer_registry = renderer_registry

    def build_plans(self) -> list[DocumentationFormatPlan]:
        """Construye los planes de salida respetando el orden solicitado."""
        plans: list[DocumentationFormatPlan] = []
        for output_format in self._session.formatos:
            registration = self._renderer_registry.get(output_format)
            if registration is None:
                raise DocumentationConfigError(
                    f"Formato no soportado para documentación: {output_format}",
                    code="DOC_FORMAT_UNSUPPORTED",
                    params={"format": output_format},
                )
            plans.append(
                DocumentationFormatPlan(
                    output_format=output_format,
                    output_path=self._session.resolve_output_path(output_format, registration.output_extension),
                    include_graph_generator=registration.include_graph_generator,
                )
            )
        return plans

    def needs_graph_generator(self) -> bool:
        """Si algún formato pedido dibuja diagramas y ``grafo.enabled`` está activo."""
        return DocumentationGraphDomainService.needs_graph_generator(
            formatos=self._session.formatos,
            print_config=self._session.imprimir_config,
        )


#: Construye el generador de grafos de la sesión a partir de la fuente y del bloque ``grafo`` (lo inyecta la fachada).
GraphGeneratorFactory = Callable[[DocumentationBackendPort, dict[str, Any]], Any]


class DocumentationOrchestrator:
    """Coordina planificación, estado de sesión y generación por formato."""

    def __init__(
        self,
        *,
        session: DocumentationSession,
        planner: DocumentationOutputPlanner,
        renderer_registry: RendererRegistryPort,
        graph_generator_factory: GraphGeneratorFactory,
    ) -> None:
        self._session = session
        self._planner = planner
        self._renderer_registry = renderer_registry
        self._graph_generator_factory = graph_generator_factory
        #: Ficheros de otra generación que siguen en la carpeta (ver ``DocumentationResult.stale_files``)
        self.stale_files: list[Path] = []

    def generate_documents(self) -> dict[str, Path]:
        """Ejecuta la generación documental completa para la sesión activa y devuelve la salida de cada formato.

        Un único generador de grafos para todos los formatos: comparte el índice de relaciones y los renders
        precargados, y cada formato produce lo mismo pida o no los demás (B-02).
        """
        graph_generator: GraphvizRelationshipGraphExt | None = None
        if self._planner.needs_graph_generator():
            self._session.logger.debug("🟢 Inicializando generador de grafos de la documentación")
            graph_generator = self._graph_generator_factory(
                self._session.db_manager, dict(self._session.imprimir_config.get("grafo", {}))
            )
        try:
            plans: list[DocumentationFormatPlan] = self._planner.build_plans()
        except OSError as error:
            # Hotfix 2026-10-11: crear las carpetas de salida (mkdir) podía escapar como OSError crudo; el contrato de
            # generate() es DocumentationRenderError, como en los fallos de los renderers.
            raise DocumentationRenderError(
                f"Error preparando la salida de la documentación: {error}", operation="DOCUMENTATION"
            ) from error
        outputs: dict[str, Path] = {}
        progress = self._session.progress
        total_tables: int = len(self._session.tablas)
        for plan in plans:
            progress.check(plan.output_format)
            progress.emit(plan.output_format, 0, total_tables, "")
            self._dispatch_plan(plan, graph_generator)
            outputs[plan.output_format] = plan.output_path
        return outputs

    def _dispatch_plan(
        self, plan: DocumentationFormatPlan, shared_graph_generator: GraphvizRelationshipGraphExt | None
    ) -> None:
        """Despacha la ejecución del plan de salida correspondiente."""
        registration = self._renderer_registry.get(plan.output_format)
        if registration is None:
            raise DocumentationConfigError(
                f"Formato no soportado para documentación: {plan.output_format}",
                code="DOC_FORMAT_UNSUPPORTED",
                params={"format": plan.output_format},
            )

        renderer = registration.factory(
            database=self._session.database,
            headers=self._session.headers,
            table_style=self._session.table_style,
        )
        renderer_kwargs: dict[str, Any] = {
            "print_config": self._session.imprimir_config,
        }
        if registration.accepts_graph_generator:
            renderer_kwargs["graph_generator"] = shared_graph_generator if plan.include_graph_generator else None

        try:
            renderer.generate_document(
                self._session.tablas,
                self._session.vistas,
                self._session.rutinas,
                self._session,
                plan.output_path,
                **renderer_kwargs,
            )
            self._note_stale_files(plan.output_format, tuple(getattr(renderer, "stale_files", ())))
        except DatabaseException:
            raise  # errores de la base de datos (o ya documentales): con su propia clase
        except Exception as error:  # noqa: BLE001 - frontera del renderer: se traduce a la jerarquía de la librería
            self._session.logger.error(f"❌ Error generando la documentación {plan.output_format}", exc_info=True)
            raise DocumentationRenderError(
                f"Error generando la documentación {plan.output_format} en {plan.output_path}: {error}",
                operation="DOCUMENTATION",
            ) from error

    def _note_stale_files(self, output_format: str, files: tuple[Path, ...]) -> None:
        if not files:
            return
        self.stale_files.extend(files)
        shown = ", ".join(file.name for file in files[:5]) + (", …" if len(files) > 5 else "")
        self._session.logger.warning(
            f"⚠️ En la carpeta {output_format} hay {len(files)} ficheros que esta generación no ha escrito ({shown}). "
            "Si son de una anterior, bórralos: no se borran solos"
        )


__all__: list[str] = [
    "DocumentationBootstrap",
    "DocumentationBootstrapState",
    "DocumentationFormatPlan",
    "DocumentationOrchestrator",
    "DocumentationOutputPlanner",
    "DocumentationSession",
]
