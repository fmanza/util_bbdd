"""Helpers compartidos para generadores de documentacion (Word/Excel/HTML)."""

from __future__ import annotations

import logging

from typing import TYPE_CHECKING, Any

from ....._core.exceptions import DatabaseException
from ....._core.i18n import Translator
from ....._core.sanitize import sanitize_error_message
from .....metadata.catalog_registry import get_catalog_dialect
from .....metadata.model import Kind

if TYPE_CHECKING:
    from .....analysis.graphviz_ext import GraphvizRelationshipGraphExt
    from ....application.ports import DocumentationManagerPort

# Fila de datos devuelta por driver de BD (posicional, puede variar por motor).
DbRow = tuple[Any, ...]


class GeneratorTableRuntime:
    """Utilidades compartidas para parseo de filas de tablas."""

    @staticmethod
    def extract_table_row_data(row: tuple[Any, ...]) -> tuple[str, str, str | None]:
        """Extrae tabla, comentario y charset/collation desde una fila de inventario."""
        table_name: str = str(row[0]) if len(row) > 0 and row[0] is not None else ""
        comment: str = str(row[1]) if len(row) > 1 and row[1] is not None else ""

        # MariaDB: [tabla, comentario, charset, collation]
        if len(row) > 3:
            charset = row[2]
            collation = row[3]
            charset_collation = f"{charset} {collation}".strip() if charset or collation else None
            return table_name, comment, charset_collation

        # Resto: [tabla, comentario, charset_collation?]
        charset_collation = row[2] if len(row) > 2 else None
        return table_name, comment, charset_collation

    @staticmethod
    def get_storage_total_rows(data_provider: DocumentationManagerPort) -> int:
        """Obtiene el total agregado de filas del inventario de almacenamiento."""
        try:
            report: dict[str, Any] = data_provider.get_storage_inventory_report()
        except DatabaseException:
            return 0

        total: int = 0
        for section in report.get("sections", []):
            total += len(section.get("rows", []))
        return total


class GeneratorRoutineRuntime:
    """Utilidades compartidas para normalizacion y filtrado de rutinas."""

    @staticmethod
    def normalize_entry(routine: tuple[Any, ...], *, uppercase_type: bool = True) -> tuple[str, str, str]:
        """Normaliza una fila de rutina al formato (nombre, tipo, comentario)."""
        routine_name: str = str(routine[0]) if len(routine) > 0 and routine[0] is not None else ""
        routine_type: str = str(routine[1]) if len(routine) > 1 and routine[1] is not None else "FUNCTION"
        routine_comment: str = str(routine[2]) if len(routine) > 2 and routine[2] is not None else ""
        return routine_name, routine_type.upper() if uppercase_type else routine_type, routine_comment

    @staticmethod
    def parameter_rows(parameters: list[DbRow]) -> list[list[str]]:
        """Filas de parámetros ``[modo, nombre, tipo, por defecto, posición]`` como texto (las de ``catalog_rows``)."""
        return [
            ["" if index >= len(row) or row[index] is None else str(row[index]) for index in range(5)]
            for row in parameters
        ]

    @staticmethod
    def split_by_type(routines: list[tuple[Any, ...]]) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
        """Separa routines en procedures y functions."""
        procedures: list[tuple[Any, ...]] = []
        functions: list[tuple[Any, ...]] = []
        for routine in routines:
            _, routine_type, _ = GeneratorRoutineRuntime.normalize_entry(routine, uppercase_type=True)
            if routine_type == "PROCEDURE":
                procedures.append(routine)
            elif routine_type == "FUNCTION":
                functions.append(routine)
        return procedures, functions

    @staticmethod
    def filter_by_flags(
        routines: list[tuple[Any, ...]],
        *,
        include_procedures: bool,
        include_functions: bool,
        include_non_procedure_as_function: bool = True,
    ) -> list[tuple[Any, ...]]:
        """Filtra rutinas segun flags de impresion."""
        if include_procedures and include_functions:
            return routines

        filtered: list[tuple[Any, ...]] = []
        for routine in routines:
            _, routine_type, _ = GeneratorRoutineRuntime.normalize_entry(routine, uppercase_type=True)
            if routine_type == "PROCEDURE" and include_procedures:
                filtered.append(routine)
            elif routine_type == "FUNCTION" and include_functions:
                filtered.append(routine)
            elif routine_type not in {"PROCEDURE", "FUNCTION"} and include_non_procedure_as_function:
                if include_functions:
                    filtered.append(routine)
        return filtered

    @staticmethod
    def get_unclassified(
        *,
        routines: list[tuple[Any, ...]],
        procedures: list[tuple[Any, ...]],
        functions: list[tuple[Any, ...]],
    ) -> list[tuple[Any, ...]]:
        """Devuelve rutinas no clasificadas como procedure/function."""
        classified_set = set(procedures) | set(functions)
        return [routine for routine in routines if routine not in classified_set]


class GeneratorInventoryRuntime:
    """Utilidades compartidas para construir resúmenes de inventario."""

    @staticmethod
    def build_summary_rows(
        *,
        tables_count: int,
        views_count: int,
        routines_count: int,
        procedures_count: int,
        functions_count: int,
        storage_count: int,
        include_routines: bool = True,
        translator: Translator | None = None,
    ) -> list[tuple[str, int]]:
        """Construye filas de resumen en orden estable para renderers documentales (etiquetas en el idioma)."""
        tr = translator or Translator()
        rows: list[tuple[str, int]] = [
            (tr.t("doc.inventory.tables"), int(tables_count)),
            (tr.t("doc.inventory.views"), int(views_count)),
        ]
        if include_routines:
            rows.append((tr.t("doc.inventory.routines"), int(routines_count)))
        rows.extend(
            [
                (tr.t("doc.inventory.procedures"), int(procedures_count)),
                (tr.t("doc.inventory.functions"), int(functions_count)),
                (tr.t("doc.inventory.storage"), int(storage_count)),
            ]
        )
        return rows

    @staticmethod
    def build_summary_rows_from_entities(
        *,
        tables: list[tuple[Any, ...]],
        views: list[tuple[Any, ...]],
        routines: list[tuple[Any, ...]],
        include_storage: bool,
        data_provider: DocumentationManagerPort,
        include_routines: bool = True,
        translator: Translator | None = None,
    ) -> list[tuple[str, int]]:
        """Construye filas de resumen desde colecciones de entidades ya filtradas."""
        procedures, functions = GeneratorRoutineRuntime.split_by_type(routines)
        storage_count: int = GeneratorTableRuntime.get_storage_total_rows(data_provider) if include_storage else 0
        return GeneratorInventoryRuntime.build_summary_rows(
            tables_count=len(tables),
            views_count=len(views),
            routines_count=len(routines),
            procedures_count=len(procedures),
            functions_count=len(functions),
            storage_count=storage_count,
            include_routines=include_routines,
            translator=translator,
        )


class GeneratorTabularRuntime:
    """Utilidades compartidas para normalizacion de columnas e indices."""

    @staticmethod
    def process_indices_data(indices: list[DbRow]) -> list[list[Any]]:
        """Filas de índices ``[índice, columna, Sí/No, método]`` (formato neutro de ``catalog_rows``)."""
        return [[GeneratorTabularRuntime._to_text(value) for value in index] for index in indices]

    @staticmethod
    def process_unique_constraints_data(unique_constraints: list[DbRow]) -> list[list[str]]:
        """Filas de restricciones únicas ``[restricción, columna]`` (formato neutro de ``catalog_rows``)."""
        return [[GeneratorTabularRuntime._to_text(value) for value in row[:2]] for row in unique_constraints]

    @staticmethod
    def _to_text(value: Any) -> str:
        """Convierte valor arbitrario a texto seguro para render tabular."""
        return "" if value is None else str(value)

    @staticmethod
    def process_columns_data(columnas: list[DbRow]) -> list[list[Any]]:
        """Filas de columnas ``[campo, tipo, nulo, por defecto, generación, comentario]``, iguales en todos los motores."""
        return [[GeneratorTabularRuntime._to_text(value) for value in column] for column in columnas]

    @staticmethod
    def build_flat_base_data(column: Any) -> list[str]:
        """Fila base plana de una columna (la de ``process_columns_data``; el comentario va al final)."""
        return [GeneratorTabularRuntime._to_text(value) for value in column]

    @staticmethod
    def map_foreign_keys_by_column(*, foreign_keys: list[DbRow], arrow: str, actions: bool = False) -> dict[str, str]:
        """``{columna: "restricción -> tabla(columna)"}`` desde filas ``(restricción, columna, tabla ref., col. ref., …)``.

        Con ``actions`` (9.9.0, Excel) añade ``ON DELETE``/``ON UPDATE`` si la fila los trae y no son ``NO ACTION``.
        """
        mapped: dict[str, str] = {}
        for foreign_key in foreign_keys:
            constraint_name, source_column, target_table, target_column = (
                GeneratorTabularRuntime._to_text(value) for value in foreign_key[:4]
            )
            text: str = f"{constraint_name} {arrow} {target_table}({target_column})"
            for clause, rule in zip(("ON DELETE", "ON UPDATE"), foreign_key[4:6] if actions else (), strict=False):
                if rule and str(rule).upper() != "NO ACTION":
                    text += f" {clause} {rule}"
            # Una columna puede estar en varias FKs (10.8.0; antes solo salía la última)
            mapped[source_column] = f"{mapped[source_column]}; {text}" if source_column in mapped else text
        return mapped

    @staticmethod
    def map_indices_by_column(*, indices: list[DbRow]) -> dict[str, list[str]]:
        """``{columna: [índices]}`` desde filas ``(índice, columna, …)``."""
        mapped: dict[str, list[str]] = {}
        for index_data in indices:
            mapped.setdefault(GeneratorTabularRuntime._to_text(index_data[1]), []).append(
                GeneratorTabularRuntime._to_text(index_data[0])
            )
        return mapped

    @staticmethod
    def build_enriched_flat_rows(
        *,
        table_name: str,
        table_comment: str,
        columns: list[DbRow],
        db_type: str,
        primary_keys: set[str],
        foreign_keys_by_column: dict[str, str],
        indices_by_column: dict[str, list[str]],
        detail_path: str | None,
        translator: Translator | None = None,
    ) -> list[list[str]]:
        """Construye filas enriquecidas con PK/FK/índices y detalle opcional (``Sí``/``No`` en el idioma)."""
        tr = translator or Translator()
        yes: str = tr.t("doc.common.yes")
        no: str = tr.t("doc.common.no")
        rows: list[list[str]] = []
        for column in columns:
            column_name: str = GeneratorTabularRuntime._to_text(column[0]) if len(column) > 0 else ""
            base_data: list[str] = GeneratorTabularRuntime.build_flat_base_data(column)
            base_without_comment: list[str] = base_data[:-1]
            column_comment: str = base_data[-1] if base_data else ""
            enriched_attributes: list[str] = [
                yes if column_name in primary_keys else no,
                foreign_keys_by_column.get(column_name, no),
                ", ".join(indices_by_column.get(column_name, [])),
            ]
            row: list[str] = [table_name, table_comment] + base_without_comment + enriched_attributes + [column_comment]
            if detail_path is not None:
                row.append(detail_path)
            rows.append(row)
        return rows

    @staticmethod
    def build_enriched_flat_rows_for_table(
        *,
        table_name: str,
        table_comment: str,
        columns: list[DbRow],
        data_provider: DocumentationManagerPort,
        detail_path: str | None,
        fk_arrow: str,
        translator: Translator | None = None,
        fk_actions: bool = False,
    ) -> list[list[str]]:
        """Construye filas enriquecidas de una tabla usando metadata del proveedor."""
        db_type: str = str(getattr(data_provider, "db_type", "") or "").lower()
        primary_keys: set[str] = {
            GeneratorTabularRuntime._to_text(primary_key[0])
            for primary_key in data_provider.get_primary_keys(table_name)
            if len(primary_key) > 0
        }
        foreign_keys_by_column: dict[str, str] = GeneratorTabularRuntime.map_foreign_keys_by_column(
            foreign_keys=list(data_provider.get_foreign_keys(table_name)),
            arrow=fk_arrow,
            actions=fk_actions,
        )
        indices_by_column: dict[str, list[str]] = GeneratorTabularRuntime.map_indices_by_column(
            indices=list(data_provider.get_indices(table_name)),
        )
        return GeneratorTabularRuntime.build_enriched_flat_rows(
            table_name=table_name,
            table_comment=table_comment,
            columns=columns,
            db_type=db_type,
            primary_keys=primary_keys,
            foreign_keys_by_column=foreign_keys_by_column,
            indices_by_column=indices_by_column,
            detail_path=detail_path,
            translator=translator,
        )


class GeneratorDatabaseInfoRuntime:
    """Utilidades compartidas para informacion de base de datos."""

    @staticmethod
    def collect_database_info_rows(
        *,
        data_provider: DocumentationManagerPort,
        database_info_flags: list[bool],
        logger: logging.Logger,
        include_error_rows: bool,
        debug_context: str = "",
        translator: Translator | None = None,
    ) -> list[list[str]]:
        """Recolecta filas [propiedad, valor] para version y charset/collation (etiquetas en el idioma)."""
        include_version: bool = bool(database_info_flags[0]) if len(database_info_flags) > 0 else False
        include_charset: bool = bool(database_info_flags[1]) if len(database_info_flags) > 1 else False

        info_data: list[list[str]] = []

        if include_version:
            GeneratorDatabaseInfoRuntime._append_version_info(
                data_provider=data_provider,
                info_data=info_data,
                logger=logger,
                include_error_rows=include_error_rows,
                debug_context=debug_context,
                version_label=(translator or Translator()).t("doc.db_info.version"),
            )
        if include_charset:
            GeneratorDatabaseInfoRuntime._append_charset_info(
                data_provider=data_provider,
                info_data=info_data,
                logger=logger,
                include_error_rows=include_error_rows,
                debug_context=debug_context,
            )
        return info_data

    @staticmethod
    def _append_version_info(
        *,
        data_provider: DocumentationManagerPort,
        info_data: list[list[str]],
        logger: logging.Logger,
        include_error_rows: bool,
        debug_context: str,
        version_label: str | None = None,
    ) -> None:
        version_label = version_label or Translator().t("doc.db_info.version")
        context_suffix = f" {debug_context}" if debug_context else ""
        try:
            version = data_provider.get_database_version()
            if version and str(version).strip() != "Unknown":
                info_data.append([version_label, str(version)])
                logger.debug(f"Version de BD obtenida{context_suffix}: {version}")
            else:
                logger.debug("No hay informacion de version disponible")
        except DatabaseException as error:
            logger.warning(f"Error obteniendo version: {error}")
            if include_error_rows:
                info_data.append([version_label, f"Error: {sanitize_error_message(error)}"])

    @staticmethod
    def _append_charset_info(
        *,
        data_provider: DocumentationManagerPort,
        info_data: list[list[str]],
        logger: logging.Logger,
        include_error_rows: bool,
        debug_context: str,
    ) -> None:
        context_suffix = f" {debug_context}" if debug_context else ""
        try:
            charset_info = data_provider.get_database_charset_collation()
            if charset_info and isinstance(charset_info, dict):
                for key, value in charset_info.items():
                    if value and str(value).strip():
                        info_data.append([key.replace("_", " ").title(), str(value)])
                logger.debug(f"Charset/Collation obtenido{context_suffix}: {charset_info}")
            else:
                logger.debug("No hay informacion de charset/collation disponible")
        except DatabaseException as error:
            logger.warning(f"Error obteniendo charset/collation: {error}")
            if include_error_rows:
                info_data.append(["Charset/Collation", f"Error: {sanitize_error_message(error)}"])

    @staticmethod
    def collect_database_info_query_templates(
        *,
        data_provider: Any,
        database_info_flags: list[bool],
        logger: logging.Logger,
    ) -> list[str]:
        """SQL con el que se leen versión y charset/collation de la base de datos (``Kind.DATABASE`` del catálogo)."""
        include_version: bool = bool(database_info_flags[0]) if len(database_info_flags) > 0 else False
        include_charset: bool = bool(database_info_flags[1]) if len(database_info_flags) > 1 else False
        if not (include_version or include_charset):
            return []
        try:
            query = get_catalog_dialect(str(data_provider.db_manager.db_type)).query(Kind.DATABASE)
        except DatabaseException as error:
            logger.warning(f"Error obteniendo la consulta de base de datos: {error}")
            return []
        return [query.sql] if query is not None else []


def build_graph_generator_from_options(
    source: Any, options: dict[str, Any], translator: Translator | None = None
) -> GraphvizRelationshipGraphExt:
    """Crea el ``GraphvizRelationshipGraphExt`` de la documentación a partir del bloque ``grafo`` de ``imprimir``.

    Único punto de construcción (lo usan el orquestador y, si no reciben uno, Word y HTML), para que todos los
    formatos dibujen con las mismas opciones (A-02: antes el generador compartido ignoraba ``show_columns``).

    Args:
        source: Fuente de metadatos (``RelationshipGraphSource``), p. ej. el manager adaptado de la sesión.
        options: Sub-diccionario ``grafo`` de ``print_config`` normalizado.
        translator: Idioma de los textos de los diagramas (5.10.0); por defecto, español.

    Examples:
        >>> gen = build_graph_generator_from_options(session.db_manager, {"max_depth": 2, "workers": 4})
    """
    from .....analysis.graphviz_ext import GraphvizRelationshipGraphExt as _Ext

    columns_options: dict[str, Any] = options.get("columns", {})
    cardinality_options: dict[str, Any] = options.get("cardinality", {})
    workers: Any = options.get("workers")
    return _Ext(
        db_manager=source,
        show_columns=bool(options.get("show_columns", True)),
        column_mode=str(columns_options.get("mode", "relations")),
        max_columns=int(columns_options.get("max_items", 8)),
        show_data_types=bool(columns_options.get("show_data_types", False)),
        max_depth=int(options.get("max_depth", 1)),
        direction=str(options.get("direction", "both")),
        show_constraint_name=bool(cardinality_options.get("show_constraint_name", False)),
        render_dpi=int(options.get("dpi", 150)),
        render_workers=None if workers is None else int(workers),
        orthogonal_edges=bool(options.get("orthogonal_edges", True)),
        translator=translator,
    )
