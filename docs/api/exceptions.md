# Excepciones

Jerarquía unificada de excepciones de `util_bbdd`. Todas heredan de `DatabaseException`.

Se importan desde el módulo público `util_bbdd.exceptions` (v0.43.0); la raíz `util_bbdd` exporta solo
`DatabaseException`. Ver [Migración a la API 1.0](../guides/api_1_0_migration.md).

```python
from util_bbdd.exceptions import DatabaseException, QueryNotFoundError
```

```
DatabaseException
├── ConnectionError
│   ├── PoolConnectionError
│   ├── PoolOpeningError            (v10.8.0; hasta 11.0.0, también DatabaseConfigurationError)
│   └── PoolTimeoutError
├── QueryError
│   ├── QueryTimeoutError
│   ├── QueryExecutionError
│   ├── QueryNotFoundError
│   ├── QueryValidationError
│   └── QueryParameterError
├── MetadataError
│   ├── MetadataFetchError
│   ├── MetadataNormalizationError
│   └── DDLBuildError
├── ValidationError
│   ├── InvalidDatabaseType
│   ├── InvalidConnectionConfig
│   ├── InvalidQueryParameters
│   ├── InvalidArgumentError        (v6.0.0; también ValueError)
│   ├── InvalidArgumentTypeError    (v6.0.0; también TypeError)
│   └── MigrationPlanValidationError  (v4.3.0; también ValueError; MigrationPlan.from_dict)
├── DriverError
│   ├── DriverNotFoundError
│   └── DriverConfigurationError
├── DatabaseOperationError
│   ├── ParallelLoadError           (v3.0.0; .result = ParallelLoadResult)
│   ├── MigrationStatementError     (v4.3.0; .position, .total, .statement, .result = ExecutionResult)
│   └── IndexRebuildError           (v3.3.0; .results, .duplicates, .recovery_ddl desde 4.0.0)
├── DatabaseConfigurationError
├── ComparerError
│   ├── SchemaDiffValidationError
│   └── MetadataIntrospectionError
├── DocumentationError
│   ├── DocumentationConfigError    (también ValueError)
│   └── DocumentationRenderError
│       └── GraphvizRenderError     (también RuntimeError)
├── DumpError
│   ├── DumpConstraintError
│   └── DumpReportError
├── AuditError                      (desde v0.18.0; antes heredaba de Exception)
│   ├── AuditConfigError            (también ValueError)
│   ├── AuditFileError
│   ├── AuditDataError
│   │   └── AuditExportError        (también OSError)
│   └── AuditValidationError
└── OperationCancelledError         (v4.1.0; .cancelled_operation, .phase; util_bbdd.progress)
```

Toda excepción lleva `code` (identificador estable en mayúsculas; por defecto, el nombre de la clase:
`DumpConstraintError` → `DUMP_CONSTRAINT_ERROR`) y `params` (datos del error) desde 6.0.0, y la familia `category`
(`driver`, `timeout`, `config`, `connection` u `other`) desde 7.1.0. La familia es la de la clase salvo que el error lleve
otra (`category=` en el constructor, 11.3.0): un `ConnectionError` porque falta el driver es `driver`. Catálogo: [Códigos de error](error_codes.md).

!!! note "Auditoría de bulk (v0.18.0)"
    `AuditError` y sus subclases se importan de `util_bbdd.exceptions` (también `AuditError` de `util_bbdd.bulk`); desde
    1.0.0 ya no de la raíz `util_bbdd`. Como heredan de `DatabaseException`, un `except DatabaseException` alrededor de operaciones bulk
    captura también los errores de auditoría (solo se lanzan al configurar o leer el CSV y, con `AuditOptions(strict=True)`, al
    no poder escribirlo).

    Desde v0.29.0 los lanza el módulo común [`util_bbdd.audit`](audit.md); la jerarquía y los imports no
    cambian. Con `AuditOptions(strict=True)`, un fallo de un `AuditOptions.sink` llega como `OSError` o `AuditError`; cualquier otra excepción del destino se envuelve en `AuditError`.

!!! note "Carga paralela desde BulkCrud (v3.0.0)"
    `ParallelLoadError` la lanza `BulkCrud.bulk_*_from_df` con `parallel=ParallelOptions(...)` cuando falla alguna
    partición. Las demás particiones **quedan confirmadas**: `exc.result` (un `ParallelLoadResult`) dice cuántas filas
    se cargaron y qué particiones fallaron. `ParallelBulkLoader` devuelve esos errores en
    `partition_errors`; solo la lanza si no puede reactivar alguna constraint (10.8.0).

!!! note "Reconstrucción de índices únicos (v3.3.0)"
    `IndexRebuildError` la lanzan `BulkCrud.maintenance_scope(disable_indexes="all")` y
    `ParallelBulkLoader.load()` con `ParallelOptions(disable_indexes="all")` cuando un índice único o una PK no se
    puede reconstruir al terminar la carga, casi siempre por claves duplicadas. Se lanza después de restaurar todo lo
    demás: `exc.results` tiene un `IndexActionResult` por índice y `exc.duplicates`, hasta 5 claves repetidas por índice
    (vacío en SQL Server dentro de `bulk_session`, donde el propio servidor deshace la transacción al fallar).
    `exc.recovery_ddl` (desde 4.0.0) tiene, por índice (único o no) o FK que se borró para la carga y no se pudo
    recrear (PostgreSQL, MariaDB/MySQL InnoDB e índices únicos sin constraint de Oracle), el DDL para recrearlo a mano.
    Los índices únicos de expresión de PostgreSQL (`lower(email)`) cuentan igual que el resto.

!!! tip "Capturar errores genéricamente"
    Para capturar cualquier error de `util_bbdd`, usa `except DatabaseException`.
    Para errores específicos, captura la subclase correspondiente antes.

---

::: util_bbdd.exceptions
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"
        - "!^test"
