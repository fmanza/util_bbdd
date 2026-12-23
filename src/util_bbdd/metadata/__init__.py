"""Metadatos de base de datos: único punto de lectura del catálogo (ADR-003).

- ``source`` / ``model``: ``CatalogSource`` lee cada tipo de objeto con una consulta por schema y devuelve un
  ``SchemaSnapshot`` inmutable de modelos neutros.
- ``catalog_registry`` y ``<motor>/catalog.py``: SQL de catálogo por motor (``CatalogDialect``).
- ``reflection``: tipos y objetos de SQLAlchemy por lotes (``comparar``, ``dump``, ``bulk``).
- ``facts``, ``ddl``, ``storage``: consultas puntuales, DDL e inventario de almacenamiento.
"""

# Lectura por lotes (ADR-003)
from ._adaptive_executor import AdaptiveCatalogExecutor
from ._charset_detection import (
    CharsetDiagnosis,
    CharsetState,
    CharsetStateDetector,
)
from .catalog_registry import (
    CatalogDialectNotFoundError,
    get_catalog_dialect,
    register_catalog_dialect,
    supported_catalog_engines,
)

# Imports desde contracts
from .contracts import (
    AsyncCatalogExecutor,
    AsyncMetadataProvider,
    AsyncMetadataSource,
    CatalogDialect,
    CatalogExecutor,
    CatalogQuery,
    MetadataSource,
    Row,
    Rows,
    SyncMetadataProvider,
)
from .databases import DatabaseCollation, DatabaseCreationOptions, ServerDatabase
from .model import (
    ALL_KINDS,
    EXTRA_KINDS,
    CheckMeta,
    ColumnMeta,
    DatabaseMeta,
    ForeignKeyMeta,
    IdentityMeta,
    IndexMeta,
    Kind,
    KindNotLoadedError,
    ObjectCountMeta,
    PrimaryKeyMeta,
    RoutineKey,
    RoutineMeta,
    RoutineParameterMeta,
    SchemaSnapshot,
    SequenceMeta,
    TableDdlMeta,
    TableMeta,
    TriggerMeta,
    TriggerSourceMeta,
    UniqueMeta,
    ViewMeta,
)

# Filas estimadas desde las estadísticas del catálogo (9.1.0; vista previa del volcado sin COUNT(*))
from .row_estimates import estimate_row_counts
from .snapshot_cache import SnapshotCache
from .source import AsyncCatalogSource, CatalogSource, SqlAlchemyCatalogExecutor

# Filtro de tablas y vistas por patrones (5.9.0; lo comparten doc, migrate y dump)
from .table_filter import TableFilter

__all__: list[str] = [
    # Contracts
    "Row",
    "Rows",
    "SyncMetadataProvider",
    "AsyncMetadataProvider",
    # Lectura por lotes (ADR-003)
    "ALL_KINDS",
    "AdaptiveCatalogExecutor",
    "AsyncCatalogExecutor",
    "AsyncCatalogSource",
    "AsyncMetadataSource",
    "CatalogDialect",
    "CatalogDialectNotFoundError",
    "CatalogExecutor",
    "CatalogQuery",
    "CatalogSource",
    "CharsetDiagnosis",
    "CharsetState",
    "CharsetStateDetector",
    "CheckMeta",
    "ColumnMeta",
    "DatabaseCollation",
    "DatabaseCreationOptions",
    "DatabaseMeta",
    "EXTRA_KINDS",
    "ForeignKeyMeta",
    "IdentityMeta",
    "IndexMeta",
    "Kind",
    "KindNotLoadedError",
    "MetadataSource",
    "ObjectCountMeta",
    "PrimaryKeyMeta",
    "RoutineKey",
    "RoutineMeta",
    "RoutineParameterMeta",
    "SchemaSnapshot",
    "SequenceMeta",
    "ServerDatabase",
    "SnapshotCache",
    "SqlAlchemyCatalogExecutor",
    "TableFilter",
    "estimate_row_counts",
    "TableDdlMeta",
    "TableMeta",
    "TriggerMeta",
    "TriggerSourceMeta",
    "UniqueMeta",
    "ViewMeta",
    "get_catalog_dialect",
    "register_catalog_dialect",
    "supported_catalog_engines",
]
