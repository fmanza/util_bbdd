# Análisis de Relaciones

`util_bbdd.analysis` construye el grafo de relaciones de una tabla (`GraphDocument`) y lo dibuja con Mermaid (texto
`erDiagram`, sin dependencias), Graphviz (extra `analysis`) o Matplotlib (extra `analysis-matplotlib`). Referencia
curada: [Grafos de Relaciones](analysis.md).

---

## DatabaseRelationshipGraphBase

::: util_bbdd.analysis.base.DatabaseRelationshipGraphBase
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

---

## GraphvizRelationshipGraphExt

::: util_bbdd.analysis.graphviz_ext.GraphvizRelationshipGraphExt
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

---

## MatplotlibRelationshipGraph

::: util_bbdd.analysis.matplotlib_graph.MatplotlibRelationshipGraph
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

---

## MermaidRelationshipGraph

::: util_bbdd.analysis.mermaid_er.MermaidRelationshipGraph
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.analysis.mermaid_er.MermaidErResult
    options:
      show_source: false
      heading_level: 3

---

## Modelo del grafo

::: util_bbdd.analysis.base.GraphDocument
    options:
      show_source: false
      heading_level: 3

::: util_bbdd.analysis.base.LevelDirection
    options:
      show_source: false
      heading_level: 3

::: util_bbdd.analysis.base.TableRelation
    options:
      show_source: false
      heading_level: 3

---

## Modelo del grafo y opciones de visualización

Tipos de `util_bbdd.analysis` que describen nodos, aristas y niveles del grafo y cómo se muestran las columnas.

::: util_bbdd.analysis.base.GraphNode
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.analysis.base.GraphEdge
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.analysis.base.GraphLevel
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.analysis.base.HiddenLevelsSummary
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.analysis.base.ColumnVisualizationMode
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.analysis.base.ColumnDisplayConfig
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.analysis.base.CardinalityEndMarker
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"
