# Metadatos

`util_bbdd.metadata` lee el catálogo por lotes (ADR-003): `manager.get_schema_metadata()` devuelve un `SchemaSnapshot`
con los tipos de objeto (`Kind`) pedidos. Referencia curada: [Lectura de Metadatos](metadata_manager.md).

---

## SchemaSnapshot

::: util_bbdd.metadata.model.SchemaSnapshot
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

---

## Kind

::: util_bbdd.metadata.model.Kind
    options:
      show_source: false
      heading_level: 3

---

## estimate_row_counts

Filas estimadas por tabla desde las estadísticas del catálogo, sin `COUNT(*)` (9.1.0). Lo usa
`DumpConfig(row_count_mode="estimate")` y sirve para mostrar «≈ N filas» en una vista previa; no para verificar una
carga.

::: util_bbdd.metadata.row_estimates.estimate_row_counts
    options:
      show_source: false
      heading_level: 3

---

## TableFilter

Filtro de tablas y vistas por patrones *glob* (5.9.0 en `util_bbdd.metadata`). Lo usan la documentación
(`imprimir["filtro"]`), `MigrationPlanner.plan(table_filter=...)` y `DumpConfig.table_filter`.

::: util_bbdd.metadata.table_filter.TableFilter
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

---

## Tipos del modelo

::: util_bbdd.metadata.model
    options:
      show_source: false
      heading_level: 3
      members:
        - TableMeta
        - ViewMeta
        - ColumnMeta
        - PrimaryKeyMeta
        - UniqueMeta
        - CheckMeta
        - ForeignKeyMeta
        - IndexMeta
        - IdentityMeta
        - RoutineKey
        - RoutineMeta
        - RoutineParameterMeta
        - DatabaseMeta
        - KindNotLoadedError

---

## Contratos

::: util_bbdd.metadata.contracts
    options:
      show_source: false
      heading_level: 3
      members:
        - MetadataSource
        - AsyncMetadataSource
        - SyncMetadataProvider
        - AsyncMetadataProvider
        - CatalogDialect
        - CatalogExecutor
        - AsyncCatalogExecutor

---

## Registro de dialectos de catálogo y diagnóstico de charset

Extensión del catálogo con dialectos propios y diagnóstico del charset de la conexión (MySQL/MariaDB). Se importan desde `util_bbdd.metadata`.

::: util_bbdd.metadata.catalog_registry.register_catalog_dialect
    options:
      show_source: false
      heading_level: 3

::: util_bbdd.metadata.catalog_registry.supported_catalog_engines
    options:
      show_source: false
      heading_level: 3

::: util_bbdd.metadata.catalog_registry.CatalogDialectNotFoundError
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.metadata.contracts.CatalogQuery
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.metadata._adaptive_executor.AdaptiveCatalogExecutor
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.metadata._charset_detection.CharsetStateDetector
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.metadata._charset_detection.CharsetDiagnosis
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.metadata._charset_detection.CharsetState
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"
