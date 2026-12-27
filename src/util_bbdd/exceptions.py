"""Jerarquía pública de excepciones de util_bbdd.

Punto de importación estable de todas las excepciones de la librería (API 1.0). La implementación vive en
``util_bbdd._core.exceptions``; este módulo solo la reexporta. Todas heredan de :class:`DatabaseException`, la única
que se exporta también desde la raíz ``util_bbdd``.

Examples:
    >>> from util_bbdd.exceptions import DatabaseException, QueryNotFoundError
    >>> issubclass(QueryNotFoundError, DatabaseException)
    True
"""

from ._core.exceptions import (
    AuditConfigError,
    AuditDataError,
    AuditError,
    AuditExportError,
    AuditFileError,
    AuditValidationError,
    ComparerError,
    ConnectionError,
    DatabaseConfigurationError,
    DatabaseException,
    DatabaseOperationError,
    DDLBuildError,
    DocumentationConfigError,
    DocumentationError,
    DocumentationRenderError,
    DriverConfigurationError,
    DriverError,
    DriverNotFoundError,
    DumpConstraintError,
    DumpError,
    DumpPlanChangedError,
    DumpReportError,
    ErrorCategory as ErrorCategory,  # alias de tipo (7.1.0): fuera de __all__
    GraphvizRenderError,
    IndexRebuildError,
    InvalidArgumentError,
    InvalidArgumentTypeError,
    InvalidConnectionConfig,
    InvalidDatabaseType,
    InvalidQueryParameters,
    MetadataError,
    MetadataFetchError,
    MetadataIntrospectionError,
    MetadataNormalizationError,
    MigrationPlanValidationError,
    MigrationStatementError,
    OperationCancelledError,
    ParallelLoadError,
    PoolConnectionError,
    PoolOpeningError,
    PoolTimeoutError,
    QueryError,
    QueryExecutionError,
    QueryNotFoundError,
    QueryParameterError,
    QueryTimeoutError,
    QueryValidationError,
    SchemaDiffValidationError,
    ValidationError,
)
from ._core.sanitize import sanitize_error_message as sanitize_error_message  # función (7.1.0): fuera de __all__

__all__: list[str] = [
    # Base
    "DatabaseException",
    # Conexión
    "ConnectionError",
    "PoolConnectionError",
    "PoolOpeningError",
    "PoolTimeoutError",
    # Query
    "QueryError",
    "QueryTimeoutError",
    "QueryExecutionError",
    "QueryNotFoundError",
    "QueryValidationError",
    "QueryParameterError",
    # Metadatos
    "MetadataError",
    "MetadataFetchError",
    "MetadataNormalizationError",
    "DDLBuildError",
    # Validación
    "ValidationError",
    "InvalidDatabaseType",
    "InvalidConnectionConfig",
    "InvalidArgumentError",
    "InvalidArgumentTypeError",
    "InvalidQueryParameters",
    "MigrationPlanValidationError",
    "MigrationStatementError",
    # Drivers
    "DriverError",
    "DriverNotFoundError",
    "DriverConfigurationError",
    # Genéricos
    "DatabaseOperationError",
    "DatabaseConfigurationError",
    # Comparación de esquemas
    "ComparerError",
    "SchemaDiffValidationError",
    "MetadataIntrospectionError",
    # Documentación
    "DocumentationError",
    "DocumentationConfigError",
    "DocumentationRenderError",
    "GraphvizRenderError",
    # Volcado de datos
    "DumpError",
    "DumpConstraintError",
    "DumpPlanChangedError",
    "DumpReportError",
    # Auditoría
    "AuditError",
    "AuditConfigError",
    "AuditFileError",
    "AuditDataError",
    "AuditExportError",
    "AuditValidationError",
    # Carga masiva paralela
    "ParallelLoadError",
    "IndexRebuildError",
    # Cancelación
    "OperationCancelledError",
]
