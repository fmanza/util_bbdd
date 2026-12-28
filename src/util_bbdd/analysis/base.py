"""Núcleo de análisis de grafos de relaciones entre tablas."""

from __future__ import annotations

import logging
import math

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from itertools import groupby
from logging import Logger
from pathlib import Path
from typing import Any

from util_bbdd._core.exceptions import InvalidArgumentError

from .._core.exceptions import DatabaseException
from .._core.filenames import safe_file_stem, unique_file_stems
from .._core.i18n import Translator
from .._core.names import by_any_case
from .._core.sanitize import sanitize_error_message
from ..metadata.model import ForeignKeyMeta, Kind, SchemaSnapshot
from ..metadata.table_filter import TableFilter
from ..progress import ProgressReporter
from .contracts import RelationshipGraphSource


class LevelDirection(StrEnum):
    """Dirección de recorrido del grafo."""

    INCOMING = "incoming"
    OUTGOING = "outgoing"
    BOTH = "both"


class ColumnVisualizationMode(StrEnum):
    """Política de columnas visibles en nodos."""

    COMPACT = "compact"
    RELATIONS = "relations"
    ALL = "all"


class TableVisualType(StrEnum):
    """Tipología visual aproximada de una tabla para renderers."""

    ENTITY = "entity"
    ASSOCIATION = "association"
    HIERARCHY = "hierarchy"


@dataclass(frozen=True)
class TableRelation:
    """Representa una relación entre tablas."""

    source_table: str
    target_table: str
    constraint_name: str
    source_column: str
    target_column: str
    relation_type: str = "FK"


@dataclass(frozen=True)
class ColumnDisplayConfig:
    """Configuración de visualización de columnas."""

    mode: ColumnVisualizationMode = ColumnVisualizationMode.RELATIONS
    max_items: int = 8
    show_data_types: bool = False


@dataclass(frozen=True)
class CardinalityEndMarker:
    """Marcadores de cardinalidad por extremo."""

    source_marker: str
    target_marker: str
    label: str


@dataclass
class GraphNode:
    """Nodo enriquecido del grafo."""

    table_name: str
    is_root: bool = False
    outgoing_depth: int | None = None
    incoming_depth: int | None = None
    visual_type: TableVisualType = TableVisualType.ENTITY


@dataclass(frozen=True)
class GraphEdge:
    """Arista enriquecida del grafo."""

    relation: TableRelation
    depth: int
    direction: LevelDirection


@dataclass
class GraphLevel:
    """Agrupación de aristas por nivel y dirección."""

    depth: int
    direction: LevelDirection
    edges: list[GraphEdge] = field(default_factory=list)
    tables: set[str] = field(default_factory=set)


@dataclass(frozen=True)
class HiddenLevelsSummary:
    """Niveles ocultos por superar la profundidad visible."""

    incoming_hidden_levels: int = 0
    outgoing_hidden_levels: int = 0


@dataclass
class GraphDocument:
    """Modelo agnóstico de formato para renderers."""

    root_table: str
    nodes: dict[str, GraphNode]
    levels: list[GraphLevel]
    edges: list[GraphEdge]
    relations: list[TableRelation]
    tables: set[str]
    max_depth: int
    direction: LevelDirection
    hidden_levels: HiddenLevelsSummary
    total_incoming_levels: int
    total_outgoing_levels: int


class DatabaseRelationshipGraphBase:
    """Clase base para generar grafos de relaciones de bases de datos."""

    #: Schema que se dibuja; ``None`` = el contexto de metadatos de la fuente (4.1.0, util_bbdd_web G22)
    schema: str | None = None
    #: Idioma de los textos (5.10.0): español por defecto; ``__init__`` lo fija por instancia
    _tr: Translator = Translator()

    def __init__(
        self,
        db_manager: RelationshipGraphSource,
        schema: str | None = None,
        *,
        translator: Translator | None = None,
    ):
        """Configura la fuente de metadatos.

        Args:
            db_manager: Fuente de metadatos por lotes (``RelationshipGraphSource``).
            schema: Schema que se dibuja; por defecto, el contexto de metadatos de ``db_manager``.
            translator: Idioma de los textos de los diagramas (pies, títulos, leyendas, avisos); por defecto, español
                (5.10.0). Los nombres de tablas y columnas no se traducen.
        """
        self.db_manager: RelationshipGraphSource = db_manager
        self._tr: Translator = translator or Translator()
        self.schema = schema.strip() if schema and schema.strip() else None
        self.relations: list[TableRelation] = []
        self.tables: set[str] = set()
        self.logger: Logger = logging.getLogger(__name__)
        self._parent_relations_index_by_context: dict[str, dict[str, list[TableRelation]]] = {}
        self._graph_document_cache_by_context: dict[tuple[str, str, int, str], GraphDocument] = {}
        self._table_visual_type_cache_by_context: dict[tuple[str, str], TableVisualType] = {}
        self._fk_table_names_by_context: dict[str, dict[str, str]] = {}
        self._neighbours_by_context: dict[tuple[str, LevelDirection, str], tuple[str, ...]] = {}
        self._file_stems_by_context: dict[str, dict[str, str]] = {}

    def _t(self, key: str, /, **params: object) -> str:
        """Texto ``analysis.<key>`` en el idioma de salida."""
        return self._tr.t(f"analysis.{key}", **params)

    def clear_cache(self) -> None:
        """Invalida las cachés internas del grafo (índice de padres, documentos y tipos visuales).

        MGR-04 (AUDIT_CODE 2026-09-22): estas cachés son propias de la instancia del
        grafo y no se enteran de ``manager.clear_cache()`` porque el manager no
        conserva ninguna referencia a los grafos construidos sobre él. Cuando la
        metadata subyacente cambia, quien posea la instancia del grafo debe llamar
        también a este método explícitamente.
        """
        self._parent_relations_index_by_context.clear()
        self._graph_document_cache_by_context.clear()
        self._table_visual_type_cache_by_context.clear()
        self._fk_table_names_by_context.clear()
        self._neighbours_by_context.clear()
        self._file_stems_by_context.clear()

    def analyze_table_relations(self, table_name: str) -> list[TableRelation]:
        """Devuelve relaciones visibles del primer nivel.

        Args:
            table_name: Tabla central; se incluyen sus tablas padre e hijas directas.
        """
        document = self.build_graph_document(table_name=table_name, max_depth=1, direction=LevelDirection.BOTH)
        return list(document.relations)

    def build_graph_document(
        self,
        table_name: str,
        max_depth: int = 1,
        direction: LevelDirection | str = LevelDirection.BOTH,
    ) -> GraphDocument:
        """Construye un documento de grafo multinivel agnóstico al formato.

        Args:
            table_name: Tabla central del grafo. Si no hay ninguna con ese nombre exacto, vale la que solo se diferencia en
                las mayúsculas (10.8.0); ``root_table`` lleva el nombre real.
            max_depth: Niveles a incluir en cada sentido (mínimo 1); los que quedan fuera se cuentan como ocultos.
            direction: ``outgoing`` (las tablas a las que referencia: padre), ``incoming`` (las que la referencian: hijas)
                o ``both``.

        Returns:
            El documento con niveles, nodos y relaciones; se cachea por contexto, tabla, profundidad y sentido.

        Raises:
            ValueError: Si ``direction`` no es un sentido válido.
        """
        normalized_depth = max(1, int(max_depth))
        normalized_direction = self._normalize_direction(direction)
        context = self._get_relationship_context()
        table_name = self._catalog_name(table_name)
        cache_key = (context, table_name, normalized_depth, normalized_direction.value)
        cached = self._graph_document_cache_by_context.get(cache_key)
        if cached is not None:
            self.relations = list(cached.relations)
            self.tables = set(cached.tables)
            return cached

        nodes: dict[str, GraphNode] = {table_name: GraphNode(table_name=table_name, is_root=True)}
        levels: list[GraphLevel] = []

        if normalized_direction in {LevelDirection.OUTGOING, LevelDirection.BOTH}:
            levels.extend(
                self._traverse_levels(
                    root_table=table_name,
                    max_depth=normalized_depth,
                    direction=LevelDirection.OUTGOING,
                    nodes=nodes,
                    seen_relations=set(),
                )
            )

        if normalized_direction in {LevelDirection.INCOMING, LevelDirection.BOTH}:
            levels.extend(
                self._traverse_levels(
                    root_table=table_name,
                    max_depth=normalized_depth,
                    direction=LevelDirection.INCOMING,
                    nodes=nodes,
                    seen_relations=set(),
                )
            )

        unique_edges_by_relation: dict[tuple[str, str, str, str, str], GraphEdge] = {}
        for level in levels:
            for edge in level.edges:
                unique_edges_by_relation.setdefault(self._build_relation_key(edge.relation), edge)

        edges: list[GraphEdge] = list(unique_edges_by_relation.values())
        relations: list[TableRelation] = [edge.relation for edge in edges]
        tables: set[str] = {table_name}
        for relation in relations:
            tables.add(relation.source_table)
            tables.add(relation.target_table)

        total_outgoing_levels = (
            self._compute_total_levels(table_name, LevelDirection.OUTGOING)
            if normalized_direction in {LevelDirection.OUTGOING, LevelDirection.BOTH}
            else 0
        )
        total_incoming_levels = (
            self._compute_total_levels(table_name, LevelDirection.INCOMING)
            if normalized_direction in {LevelDirection.INCOMING, LevelDirection.BOTH}
            else 0
        )
        visible_outgoing_levels = max(
            (level.depth for level in levels if level.direction == LevelDirection.OUTGOING),
            default=0,
        )
        visible_incoming_levels = max(
            (level.depth for level in levels if level.direction == LevelDirection.INCOMING),
            default=0,
        )
        self._assign_node_visual_types(context=context, nodes=nodes)

        document = GraphDocument(
            root_table=table_name,
            nodes=nodes,
            levels=levels,
            edges=edges,
            relations=relations,
            tables=tables,
            max_depth=normalized_depth,
            direction=normalized_direction,
            hidden_levels=HiddenLevelsSummary(
                incoming_hidden_levels=max(0, total_incoming_levels - visible_incoming_levels),
                outgoing_hidden_levels=max(0, total_outgoing_levels - visible_outgoing_levels),
            ),
            total_incoming_levels=total_incoming_levels,
            total_outgoing_levels=total_outgoing_levels,
        )

        self.relations = relations
        self.tables = tables
        self._graph_document_cache_by_context[cache_key] = document
        self.logger.info(
            "Análisis multinivel completado para %s: %s relaciones, %s tablas, profundidad visible=%s",
            table_name,
            len(relations),
            len(tables),
            normalized_depth,
        )
        return document

    def _catalog_name(self, table_name: str) -> str:
        """``table_name`` como está en el catálogo: con otras mayúsculas se perdían las relaciones entrantes (10.8.0).

        Los nombres salen de las FKs, ya leídas; la lista de tablas solo hace falta si el exacto no está en ellas.
        """
        context = self._get_relationship_context()
        names = self._fk_table_names_by_context.get(context)
        if names is None:
            snapshot = self._snapshot({Kind.FOREIGN_KEYS})
            found = {name for fk in snapshot.all_foreign_keys() for name in (fk.table, snapshot.referred_table(fk))}
            names = self._fk_table_names_by_context[context] = by_any_case(sorted(found), str)
        if table_name in names and names[table_name] == table_name:
            return table_name
        tables = self._get_all_table_names()
        if table_name in tables:
            return table_name
        same = {name for name in (*names.values(), *tables) if name.lower() == table_name.lower()}
        return same.pop() if len(same) == 1 else table_name

    def _traverse_levels(
        self,
        root_table: str,
        max_depth: int,
        direction: LevelDirection,
        nodes: dict[str, GraphNode],
        seen_relations: set[tuple[str, str, str, str, str]],
    ) -> list[GraphLevel]:
        """Recorre el grafo por niveles para una dirección concreta."""
        levels: list[GraphLevel] = []
        frontier: set[str] = {root_table}
        visited_tables: set[str] = {root_table}

        for depth in range(1, max_depth + 1):
            if not frontier:
                break

            next_frontier, level_edges, level_tables = self._build_level_data(
                frontier=frontier,
                visited_tables=visited_tables,
                seen_relations=seen_relations,
                nodes=nodes,
                depth=depth,
                direction=direction,
            )

            if not level_edges:
                break

            levels.append(GraphLevel(depth=depth, direction=direction, edges=level_edges, tables=level_tables))
            frontier = next_frontier

        return levels

    def _build_level_data(
        self,
        frontier: set[str],
        visited_tables: set[str],
        seen_relations: set[tuple[str, str, str, str, str]],
        nodes: dict[str, GraphNode],
        depth: int,
        direction: LevelDirection,
    ) -> tuple[set[str], list[GraphEdge], set[str]]:
        """Construye la información de un nivel concreto del recorrido."""
        next_frontier: set[str] = set()
        level_edges: list[GraphEdge] = []
        level_tables: set[str] = set()

        # Ordenado: recorrer el set directamente daba aristas en un orden que dependía de PYTHONHASHSEED (5.3.0, C1)
        for current_table in sorted(frontier):
            for relation in self._get_direct_relations(current_table, direction):
                relation_key = self._build_relation_key(relation)
                if relation_key in seen_relations:
                    continue

                seen_relations.add(relation_key)
                edge = GraphEdge(relation=relation, depth=depth, direction=direction)
                level_edges.append(edge)
                level_tables.update({relation.source_table, relation.target_table})

                next_table = self._get_next_table_for_direction(relation, direction)
                self._register_node_depth(nodes, next_table, depth, direction)
                if next_table not in visited_tables:
                    visited_tables.add(next_table)
                    next_frontier.add(next_table)

        return next_frontier, level_edges, level_tables

    def _register_node_depth(
        self,
        nodes: dict[str, GraphNode],
        table_name: str,
        depth: int,
        direction: LevelDirection,
    ) -> None:
        """Registra la profundidad mínima visible de un nodo."""
        node = nodes.get(table_name)
        if node is None:
            node = GraphNode(table_name=table_name)
            nodes[table_name] = node

        if direction == LevelDirection.OUTGOING:
            if node.outgoing_depth is None or depth < node.outgoing_depth:
                node.outgoing_depth = depth
            return

        if node.incoming_depth is None or depth < node.incoming_depth:
            node.incoming_depth = depth

    def _assign_node_visual_types(self, context: str, nodes: dict[str, GraphNode]) -> None:
        """Calcula y asigna la tipología visual de cada nodo del documento."""
        for node in nodes.values():
            node.visual_type = self._classify_table_visual_type(context=context, table_name=node.table_name)

    def _classify_table_visual_type(self, context: str, table_name: str) -> TableVisualType:
        """Clasifica una tabla para representación visual usando heurísticas mínimas y cacheadas."""
        cache_key: tuple[str, str] = (context, table_name)
        cached: TableVisualType | None = self._table_visual_type_cache_by_context.get(cache_key)
        if cached is not None:
            return cached

        snapshot = self._snapshot({Kind.COLUMNS, Kind.PRIMARY_KEYS, Kind.FOREIGN_KEYS})
        foreign_keys = snapshot.foreign_keys(table_name)
        if any(snapshot.referred_table(fk).casefold() == table_name.casefold() for fk in foreign_keys):
            self._table_visual_type_cache_by_context[cache_key] = TableVisualType.HIERARCHY
            return TableVisualType.HIERARCHY

        foreign_key_columns: set[str] = {column.lower() for fk in foreign_keys for column in fk.columns}
        primary_key = snapshot.primary_key(table_name)
        primary_key_columns: set[str] = {column.lower() for column in primary_key.columns} if primary_key else set()
        business_columns_count: int = max(0, len(snapshot.columns(table_name)) - len(foreign_key_columns))
        has_composite_fk_primary_key: bool = bool(primary_key_columns) and primary_key_columns.issubset(
            foreign_key_columns
        )

        if len(foreign_keys) >= 2 and (business_columns_count <= 1 or has_composite_fk_primary_key):
            self._table_visual_type_cache_by_context[cache_key] = TableVisualType.ASSOCIATION
            return TableVisualType.ASSOCIATION

        self._table_visual_type_cache_by_context[cache_key] = TableVisualType.ENTITY
        return TableVisualType.ENTITY

    def _compute_total_levels(self, table_name: str, direction: LevelDirection) -> int:
        """Calcula los niveles totales alcanzables en una dirección.

        Recorre solo nombres, con las vecinas de cada tabla ya calculadas: antes rehacía todas las relaciones del schema en
        cada tabla (10.8.0).
        """
        context = self._get_relationship_context()
        frontier: set[str] = {table_name}
        visited: set[str] = {table_name}
        total_levels = 0
        while frontier:
            found = [near for table in frontier for near in self._neighbours(context, table, direction)]
            if not found:
                break
            total_levels += 1
            frontier = set(found) - visited
            visited |= frontier
        return total_levels

    def _neighbours(self, context: str, table_name: str, direction: LevelDirection) -> tuple[str, ...]:
        """Tablas a un paso de ``table_name`` en ``direction``."""
        key = (context, direction, table_name)
        near = self._neighbours_by_context.get(key)
        if near is None:
            relations = self._get_direct_relations(table_name, direction)
            near = tuple(dict.fromkeys(self._get_next_table_for_direction(r, direction) for r in relations))
            self._neighbours_by_context[key] = near
        return near

    def _get_next_table_for_direction(self, relation: TableRelation, direction: LevelDirection) -> str:
        """Devuelve la tabla vecina a explorar según la dirección del recorrido."""
        if direction == LevelDirection.OUTGOING:
            return relation.target_table
        return relation.source_table

    def _get_direct_relations(self, table_name: str, direction: LevelDirection) -> list[TableRelation]:
        """Obtiene relaciones directas según la dirección."""
        if direction == LevelDirection.OUTGOING:
            return self._outgoing_relations(table_name)
        if direction == LevelDirection.INCOMING:
            return self._incoming_relations(table_name)
        return self._outgoing_relations(table_name) + self._incoming_relations(table_name)

    def _outgoing_relations(self, table_name: str) -> list[TableRelation]:
        """FK salientes de ``table_name``: relaciones hacia sus tablas padre (FK del schema leídas por lotes, ADR-003)."""
        snapshot = self._snapshot({Kind.FOREIGN_KEYS})
        return self._relations_from_fks(snapshot, snapshot.foreign_keys(table_name))

    def _incoming_relations(self, table_name: str) -> list[TableRelation]:
        """FK entrantes de ``table_name``: relaciones desde sus tablas hijas (la tabla es el target).

        Usa un índice de todas las FK del contexto, construido una vez y cacheado por contexto.
        """
        self.logger.debug(f"Buscando relaciones entrantes (padres) para: {table_name}")
        context: str = self._get_relationship_context()
        index: dict[str, list[TableRelation]] | None = self._parent_relations_index_by_context.get(context)
        if index is None:
            index = self._build_parent_relations_index(context)
            self._parent_relations_index_by_context[context] = index

        return list(index.get(table_name, []))

    def _get_relationship_context(self) -> str:
        """Obtiene una clave de contexto estable para cachear relaciones entrantes."""
        if self.schema is not None:
            return f"schema:{self.schema}"
        get_context = getattr(self.db_manager, "get_query_context_database", None)
        if callable(get_context):
            result = get_context()
            if isinstance(result, str) and result.strip():
                return result

        for attr_name in ("database", "schema", "owner"):
            value = getattr(self.db_manager, attr_name, None)
            if isinstance(value, str) and value.strip():
                return value

        return f"{self.db_manager.db_type}:default"

    def _snapshot(self, kinds: set[Kind]) -> SchemaSnapshot:
        """Metadatos del schema por lotes (una consulta por tipo; la fuente los cachea, ADR-003)."""
        snapshot: SchemaSnapshot = self.db_manager.get_schema_metadata(self.schema, kinds=frozenset(kinds))
        return snapshot

    # Cardinalidad de las relaciones: común a los renderers (Graphviz, Mermaid); antes en graphviz_ext.py (5.3.0)

    def _get_primary_keys(self, table_name: str) -> list[str]:
        """Columnas de la clave primaria de la tabla, en minúsculas."""
        primary_key = self._snapshot({Kind.PRIMARY_KEYS}).primary_key(table_name)
        return [column.lower() for column in primary_key.columns] if primary_key else []

    def _get_unique_columns(self, table_name: str) -> list[str]:
        """Columnas con restricción ``UNIQUE`` de un solo campo, en minúsculas.

        Antes se leía la primera posición de cada fila de ``get_unique_constraints`` (el nombre de la restricción en la
        mayoría de motores), así que ninguna columna salía como única y no se detectaban relaciones 1:1.
        """
        uniques = self._snapshot({Kind.UNIQUES}).uniques(table_name)
        return [u.columns[0].lower() for u in uniques if len(u.columns) == 1]

    def _is_primary_key(self, table_name: str, column_name: str) -> bool:
        """Si la columna es (parte de) la clave primaria."""
        return column_name.lower() in self._get_primary_keys(table_name)

    def _is_unique_column(self, table_name: str, column_name: str) -> bool:
        """Si la columna tiene una restricción ``UNIQUE`` propia."""
        return column_name.lower() in self._get_unique_columns(table_name)

    def _determine_cardinality(self, source_col: str, target_col: str, source_table: str, target_table: str) -> str:
        """Cardinalidad de la FK de ``source_table`` (hija) a ``target_table`` (padre) que contiene ``source_col``.

        Una FK apunta siempre a una clave del padre (PK o ``UNIQUE``), así que el lado padre es siempre «1». El lado hijo
        es «1» si las columnas de la FK, **todas** (también en las compuestas), son exactamente la PK de la hija o una
        restricción ``UNIQUE`` suya; si no, «N».

        5.3.0 (A-2 de la sesión ``2026-11-05-doc-markdown``): antes se miraba una sola columna. Toda FK identificante
        (la columna de la FK dentro de la PK hija, el patrón cabecera-detalle) salía ``M:N``, y una FK a una clave única
        que no es la PK, ``N:1``, con la «N» en el lado padre.

        Returns:
            ``"1:1"`` o ``"1:N"`` (``"1:N"`` también si falla la lectura de metadatos).
        """
        try:
            fk_columns: frozenset[str] = self._fk_columns(source_table, source_col, target_table)
            primary_key: frozenset[str] = frozenset(self._get_primary_keys(source_table))
            unique_keys: list[frozenset[str]] = [
                frozenset(column.lower() for column in unique.columns)
                for unique in self._snapshot({Kind.UNIQUES}).uniques(source_table)
            ]
        except DatabaseException as e:
            self.logger.warning(f"⚠️ Error determinando cardinalidad: {e}, usando 1:N por defecto")
            return "1:N"
        result = "1:1" if fk_columns == primary_key or fk_columns in unique_keys else "1:N"
        self.logger.debug(f"📊 Cardinalidad {source_table}.{source_col} → {target_table}.{target_col}: {result}")
        return result

    def _fk_columns(self, source_table: str, source_col: str, target_table: str) -> frozenset[str]:
        """Columnas (en minúsculas) de la FK de ``source_table`` a ``target_table`` que contiene ``source_col``.

        Si no se encuentra (p. ej. la relación no viene del catálogo), solo ``source_col``.
        """
        column = source_col.lower()
        snapshot = self._snapshot({Kind.FOREIGN_KEYS})
        for fk in snapshot.foreign_keys(source_table):
            columns = frozenset(c.lower() for c in fk.columns)
            if snapshot.referred_table(fk).lower() == target_table.lower() and column in columns:
                return columns
        return frozenset({column})

    def _build_cardinality_markers(self, cardinality: str) -> CardinalityEndMarker:
        """Convierte la cardinalidad textual a marcadores por extremo."""
        raw_parts = [part.strip() for part in cardinality.split(":", maxsplit=1)]
        if len(raw_parts) != 2:
            return CardinalityEndMarker(source_marker="N", target_marker="1", label=cardinality)

        target_marker, source_marker = raw_parts
        return CardinalityEndMarker(source_marker=source_marker, target_marker=target_marker, label=cardinality)

    @staticmethod
    def _relations_from_fks(snapshot: SchemaSnapshot, foreign_keys: Iterable[ForeignKeyMeta]) -> list[TableRelation]:
        """Una ``TableRelation`` por par de columnas de cada FK, emparejadas por posición.

        La tabla de otro schema lleva el suyo (``archivo.clientes``): no es la local del mismo nombre (10.8.0).
        """
        return [
            TableRelation(
                source_table=fk.table,
                target_table=snapshot.referred_table(fk),
                constraint_name=fk.name,
                source_column=source_column,
                target_column=target_column,
                relation_type="FK",
            )
            for fk in foreign_keys
            for source_column, target_column in zip(fk.columns, fk.ref_columns, strict=False)
        ]

    def _build_parent_relations_index(self, context: str) -> dict[str, list[TableRelation]]:
        """Construye un índice target_table -> relaciones entrantes para el contexto actual."""
        self.logger.info(f"🧭 Construyendo índice de relaciones entrantes para contexto: {context}")
        parent_relations_by_target: dict[str, list[TableRelation]] = {}
        # ADR-003: las FK de todo el schema en una consulta, no una por tabla
        snapshot = self._snapshot({Kind.FOREIGN_KEYS})
        for relation in self._relations_from_fks(snapshot, snapshot.all_foreign_keys()):
            parent_relations_by_target.setdefault(relation.target_table, []).append(relation)
        self.logger.debug(
            f"🧭 Índice de relaciones entrantes construido para {context}: "
            f"{len(parent_relations_by_target)} tablas destino"
        )
        return parent_relations_by_target

    def _build_relation_key(self, relation: TableRelation) -> tuple[str, str, str, str, str]:
        """Clave estable para deduplicar relaciones."""
        return (
            relation.source_table,
            relation.target_table,
            relation.constraint_name,
            relation.source_column,
            relation.target_column,
        )

    def _normalize_direction(self, direction: LevelDirection | str) -> LevelDirection:
        """Normaliza la dirección de recorrido."""
        if isinstance(direction, LevelDirection):
            return direction

        try:
            return LevelDirection(str(direction).strip().lower())
        except ValueError as exc:
            raise InvalidArgumentError(
                f"Dirección de grafo no soportada: {direction}",
                code="GRAPH_DIRECTION_INVALID",
                params={"direction": str(direction), "supported": [d.value for d in LevelDirection]},
            ) from exc

    def _split_relations_for_visualization[R](self, relations: list[R], max_subnodes: int = 10) -> list[list[R]]:
        """
        Divide las relaciones en múltiples grupos para visualización pagada

        Algoritmo:
        - 1-10 nodos: 1 imagen
        - 11-20 nodos: 2 imágenes (mayor en primera)
        - 21-30 nodos: 3 imágenes (mayores en primeras)
        - 31-40 nodos: 4 imágenes (mayores en primeras)

        Args:
            relations: Lista de relaciones a dividir
            max_subnodes: Máximo de sub-nodos por imagen (default 10); por debajo de 1 cuenta como 1

        Returns:
            Lista de listas de relaciones, una por cada imagen. Las columnas de una FK compuesta van siempre en la misma,
            aunque esa imagen pase del máximo; sin nombre de FK (SQLite) no se pueden reconocer y se reparten.
        """
        max_subnodes = max(1, int(max_subnodes))
        total_relations: int = len(relations)
        self.logger.debug(f"Dividiendo {total_relations} relaciones para visualización (máx {max_subnodes} por página)")

        num_images: int = math.ceil(total_relations / max_subnodes)

        if num_images <= 1:
            self.logger.debug("Relaciones caben en una sola imagen")
            return [relations]

        size_per_image: int = math.ceil(total_relations / num_images)
        self.logger.debug(f"Se crearán {num_images} imágenes con {size_per_image} relaciones por imagen")

        split_relations: list[list[R]] = [[]]
        for _, foreign_key in groupby(enumerate(relations), key=lambda item: self._foreign_key_of(*item)):
            columns: list[R] = [relation for _, relation in foreign_key]
            if split_relations[-1] and len(split_relations[-1]) + len(columns) > size_per_image:
                split_relations.append([])
            split_relations[-1].extend(columns)

        return split_relations

    @staticmethod
    def _foreign_key_of(position: int, relation: object) -> tuple[object, ...]:
        """Lo que comparten las relaciones de una misma FK; ``position`` si no se puede saber."""
        if isinstance(relation, TableRelation) and relation.constraint_name:
            return (relation.source_table, relation.target_table, relation.constraint_name)
        return (position,)

    def _build_subset_document(self, document: GraphDocument, relations: list[TableRelation]) -> GraphDocument:
        """Construye un subdocumento con solo las relaciones indicadas."""
        selected_relations: set[TableRelation] = set(relations)
        edges: list[GraphEdge] = [edge for edge in document.edges if edge.relation in selected_relations]
        tables: set[str] = {document.root_table}
        for relation in relations:
            tables.add(relation.source_table)
            tables.add(relation.target_table)

        levels: list[GraphLevel] = []
        for level in document.levels:
            level_edges: list[GraphEdge] = [edge for edge in level.edges if edge.relation in selected_relations]
            if not level_edges:
                continue
            level_tables: set[str] = {edge.relation.source_table for edge in level_edges}
            level_tables.update(edge.relation.target_table for edge in level_edges)
            levels.append(
                GraphLevel(depth=level.depth, direction=level.direction, edges=level_edges, tables=level_tables)
            )

        nodes: dict[str, GraphNode] = {
            table_name: node for table_name, node in document.nodes.items() if table_name in tables
        }
        return GraphDocument(
            root_table=document.root_table,
            nodes=nodes,
            levels=levels,
            edges=edges,
            relations=list(relations),
            tables=tables,
            max_depth=document.max_depth,
            direction=document.direction,
            hidden_levels=document.hidden_levels,
            total_incoming_levels=document.total_incoming_levels,
            total_outgoing_levels=document.total_outgoing_levels,
        )

    def _resolve_output_dir(self, output_dir: Path | None, default_dir: str) -> Path:
        """Resuelve y crea el directorio de salida para generación batch."""
        resolved_output_dir: Path = Path(default_dir) if output_dir is None else Path(output_dir)
        resolved_output_dir = resolved_output_dir.resolve()
        resolved_output_dir.mkdir(parents=True, exist_ok=True)
        return resolved_output_dir

    def _get_all_table_names(self) -> list[str]:
        """Obtiene la lista de nombres de tabla del schema."""
        return [table.name for table in self._snapshot({Kind.TABLES}).tables()]

    def _file_stem(self, table_name: str) -> str:
        """Nombre de fichero de la tabla; con un sufijo si otra del schema daría el mismo (``users`` y ``_users``) (10.8.0)."""
        context = self._get_relationship_context()
        stems = self._file_stems_by_context.get(context)
        if stems is None:
            stems = self._file_stems_by_context[context] = unique_file_stems(self._get_all_table_names())
        return stems.get(table_name) or safe_file_stem(table_name)

    def _select_tables_to_process(
        self,
        table_names: list[str],
        skip_tables_without_relations: bool,
        max_depth: int | None,
        direction: LevelDirection | str | None,
    ) -> list[str]:
        """Devuelve las tablas que deben procesarse según el filtro de relaciones."""
        if not skip_tables_without_relations:
            return table_names

        tables_with_relations: list[str] = [
            table_name
            for table_name in table_names
            if self._table_has_relations(table_name=table_name, max_depth=max_depth, direction=direction)
        ]
        self.logger.info(f"Tablas a procesar tras filtrado: {len(tables_with_relations)}/{len(table_names)}")
        return tables_with_relations

    def _table_has_relations(
        self,
        table_name: str,
        max_depth: int | None,
        direction: LevelDirection | str | None,
    ) -> bool:
        """Determina si una tabla tiene relaciones visibles para la configuración indicada."""
        effective_depth: int = int(getattr(self, "max_depth", 1)) if max_depth is None else max_depth
        effective_direction: LevelDirection | str = (
            getattr(self, "direction", LevelDirection.BOTH) if direction is None else direction
        )
        try:
            document: GraphDocument = self.build_graph_document(
                table_name=table_name,
                max_depth=effective_depth,
                direction=effective_direction,
            )
        except DatabaseException as error:
            # Se conserva: la generación repite el error y lo deja en el resultado de la tabla, en vez de omitirla
            self.logger.warning(f"No se pudieron leer las relaciones de {table_name}: {sanitize_error_message(error)}")
            return True

        if document.relations:
            return True

        self.logger.debug(f"Omitiendo tabla sin relaciones: {table_name}")
        return False

    def _store_generation_success(
        self,
        results: dict[str, dict[str, Any]],
        table_name: str,
        generated_files: list[Path],
    ) -> None:
        """Registra un resultado exitoso de generación."""
        results[table_name] = {
            "status": "success",
            "files": [str(file_path) for file_path in generated_files],
            "count": len(generated_files),
        }

    def _store_generation_error(
        self,
        results: dict[str, dict[str, Any]],
        table_name: str,
        error: Exception,
        *,
        error_prefix: str,
    ) -> None:
        """Registra un resultado fallido de generación."""
        error_msg: str = str(error)
        self.logger.error(f"{error_prefix} {table_name}: {error_msg}", exc_info=True)
        results[table_name] = {"status": "error", "error": error_msg, "files": []}

    def _generate_all_tables_batch(
        self,
        *,
        table_names: list[str],
        skip_tables_without_relations: bool,
        max_depth: int | None,
        direction: LevelDirection | str | None,
        generate_for_table: Callable[[str], list[Path]],
        error_prefix: str,
        progress: ProgressReporter | None = None,
        table_filter: TableFilter | None = None,
        prepare_chunk: Callable[[list[str]], object] | None = None,
        chunk_size: int | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Ejecuta la generación batch compartida de artefactos por tabla.

        Con ``progress`` (4.1.0), un evento ``"tables"`` al empezar y otro por tabla, y la cancelación se comprueba
        antes de cada tabla (fuera del ``try``: ``OperationCancelledError`` no se guarda como error de la tabla).

        Con ``table_filter`` (6.0.0) solo se procesan las tablas que casan con sus patrones. Con ``prepare_chunk``
        (6.0.0) las tablas se recorren en tandas de ``chunk_size``: antes de cada tanda se llama a
        ``prepare_chunk(tanda)`` (p. ej. la precarga en paralelo de Graphviz) y la cancelación se comprueba también
        antes de cada tanda.

        Raises:
            ValueError: Ninguna tabla del schema casa con ``table_filter``.
        """
        reporter: ProgressReporter = progress or ProgressReporter("graph")
        results: dict[str, dict[str, Any]] = {}
        reporter.check("tables")
        tables_to_process: list[str] = self._select_tables_to_process(
            table_names=self._filter_table_names(table_names, table_filter, raise_if_empty=True),
            skip_tables_without_relations=skip_tables_without_relations,
            max_depth=max_depth,
            direction=direction,
        )

        total: int = len(tables_to_process)
        step: int = max(1, chunk_size or total or 1) if prepare_chunk is not None else max(total, 1)
        reporter.emit("tables", 0, total, "")
        for start in range(0, total, step):
            chunk: list[str] = tables_to_process[start : start + step]
            reporter.check("tables")
            if prepare_chunk is not None:
                prepare_chunk(chunk)
            for idx, table_name in enumerate(chunk, start + 1):
                reporter.check("tables")
                try:
                    self.logger.info(f"Progress {idx}/{total}: {table_name}")
                    generated_files: list[Path] = generate_for_table(table_name)
                    self._store_generation_success(results, table_name, generated_files)
                    self.logger.debug(f"Success: {table_name} - {len(generated_files)} files generated")
                except (DatabaseException, OSError, RuntimeError, TypeError, ValueError) as error:
                    self._store_generation_error(results, table_name, error, error_prefix=error_prefix)
                reporter.emit("tables", idx, total, table_name)

        successful: int = sum(1 for result in results.values() if result["status"] == "success")
        self.logger.info(f"Completed: {successful}/{total} successful")
        return results

    def _filter_table_names(
        self, table_names: list[str], table_filter: TableFilter | None, *, raise_if_empty: bool
    ) -> list[str]:
        """Las tablas de ``table_names`` que casan con ``table_filter`` (todas si es ``None``).

        Raises:
            ValueError: Con ``raise_if_empty``, si el schema tiene tablas y ninguna casa con el filtro.
        """
        if table_filter is None:
            return table_names
        selected: list[str] = [name for name in table_names if table_filter.matches(name)]
        if raise_if_empty and table_names and not selected:
            raise InvalidArgumentError(
                "Ninguna tabla del schema casa con el filtro de tablas "
                f"(incluir={list(table_filter.include)}, excluir={list(table_filter.exclude)})",
                code="TABLE_FILTER_NO_MATCH",
                params={"schema": "", "include": list(table_filter.include), "exclude": list(table_filter.exclude)},
            )
        self.logger.info(f"Tablas que casan con el filtro: {len(selected)}/{len(table_names)}")
        return selected

    def count_graph_tables(
        self,
        table_filter: TableFilter | None = None,
        skip_tables_without_relations: bool = True,
        max_depth: int | None = None,
        direction: LevelDirection | str | None = None,
    ) -> int:
        """Número de tablas que tendrían grafo en la generación de todas las tablas, sin renderizar nada (6.0.0).

        Aplica el mismo filtro y la misma omisión de tablas sin relaciones que ``generate_all_tables_graphs_ext``
        (Graphviz) y ``generate_all_tables_graphs`` (Matplotlib), para estimar la operación antes de lanzarla.

        Args:
            table_filter: Patrones de las tablas (``TableFilter.from_patterns``); ``None`` = todas.
            skip_tables_without_relations: Si True, no cuenta las tablas sin relaciones.
            max_depth: Profundidad del recorrido (por defecto, la de la instancia).
            direction: Dirección del recorrido (por defecto, la de la instancia).

        Returns:
            Tablas que se procesarían; 0 si ninguna casa con el filtro.

        Example:
            >>> gen.count_graph_tables(TableFilter.from_patterns(include="MVG_*"))  # doctest: +SKIP
            42
        """
        selected: list[str] = self._filter_table_names(self._get_all_table_names(), table_filter, raise_if_empty=False)
        return len(self._select_tables_to_process(selected, skip_tables_without_relations, max_depth, direction))

    def generate_relationship_report(self, table_name: str) -> dict[str, Any]:
        """
        Genera un reporte detallado de las relaciones de una tabla

        Args:
            table_name: Tabla a analizar

        Returns:
            Diccionario con información detallada de relaciones
        """
        self.logger.info(f"Generando reporte de relaciones para tabla: {table_name}")
        document = self.build_graph_document(table_name=table_name, max_depth=1, direction=LevelDirection.BOTH)
        relations: list[TableRelation] = list(document.relations)
        table_name = document.root_table

        outgoing_relations: list[TableRelation] = [r for r in relations if r.source_table == table_name]
        incoming_relations: list[TableRelation] = [r for r in relations if r.target_table == table_name]

        self.logger.debug(
            f"Relaciones salientes: {len(outgoing_relations)}, Relaciones entrantes: {len(incoming_relations)}"
        )

        report: dict[str, Any] = {
            "table_name": table_name,
            "total_relations": len(relations),
            "outgoing_relations": {
                "count": len(outgoing_relations),
                "details": [
                    {
                        "target_table": r.target_table,
                        "constraint_name": r.constraint_name,
                        "source_column": r.source_column,
                        "target_column": r.target_column,
                    }
                    for r in outgoing_relations
                ],
            },
            "incoming_relations": {
                "count": len(incoming_relations),
                "details": [
                    {
                        "source_table": r.source_table,
                        "constraint_name": r.constraint_name,
                        "source_column": r.source_column,
                        "target_column": r.target_column,
                    }
                    for r in incoming_relations
                ],
            },
            "related_tables": list(document.tables - {table_name}),
            "database_type": self.db_manager.db_type,
            "graph_depth": 1,
            "total_outgoing_levels": document.total_outgoing_levels,
            "total_incoming_levels": document.total_incoming_levels,
        }

        self.logger.info(f"Reporte completado para {table_name}: {len(relations)} relaciones totales")
        return report


__all__: list[str] = [
    "CardinalityEndMarker",
    "ColumnDisplayConfig",
    "ColumnVisualizationMode",
    "DatabaseRelationshipGraphBase",
    "GraphDocument",
    "GraphEdge",
    "GraphLevel",
    "GraphNode",
    "HiddenLevelsSummary",
    "LevelDirection",
    "TableRelation",
]
