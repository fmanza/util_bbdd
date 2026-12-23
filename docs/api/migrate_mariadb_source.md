# API — Migración MariaDB como Origen

Orquesta la migración DDL desde MariaDB hacia Oracle, MySQL, SQL Server o PostgreSQL en tres capas desacopladas: extracción vía `INFORMATION_SCHEMA`, transformación al modelo canónico IR y emisión del script DDL.

## 1. Arquitectura y Diseño

```mermaid
flowchart TD
    PL["MigrationPlanner\n(source='mariadb')"]
    EX["MariaDBSchemaExtractor\n(snapshot de metadata/)"]
    TR_OR["MariaDBToOracleTransformer"]
    TR_SS["MariaDBToSQLServerTransformer"]
    TR_PG["MariaDBToPostgreSQLTransformer"]
    EM["Generadores DDL\n(por motor destino)"]
    OUT["MigrationPlan\n.emit_ddl() → .sql\n.execute(target)"]

    PL --> EX
    EX --> TR_OR & TR_SS & TR_PG
    TR_OR & TR_SS & TR_PG --> EM
    EM --> OUT
```

## 2. Modelo de Datos / Contratos

### API pública

| Clase / Función | Firma simplificada | Descripción | Retorna |
|---|---|---|---|
| `MigrationPlanner` | `(source_engine, target_engine, ...)` | Orquestador principal | instancia |
| `MigrationPlanner.plan` | `(connection, schema: str, *, table_filter=None)` | Extrae, transforma y consolida en plan ejecutable; con `table_filter` (`TableFilter.from_patterns` de `util_bbdd.metadata`, 5.9.0) solo las tablas y vistas que casan con los patrones | `MigrationPlan` |
| `MigrationPlan.emit_ddl` | `()` | Script DDL completo listo para guardar en `.sql` | `str` |
| `MigrationPlan.execute` | `(target_connection, *, audit_sink=None, dry_run=False, stop_on_error=True, skip_missing_references=False, on_progress=None, cancel_token=None)` | Ejecuta cada sentencia DDL contra el motor destino; con `audit_sink`, un evento por sentencia ([auditoría](audit.md)). `dry_run`, `stop_on_error`, progreso, cancelación y `check_target()` previo (4.3.0): ver [Oracle como origen](migrate_oracle_source.md) | `ExecutionResult` (4.3.0; antes `None`) |
| `MigrationPlan.error_count` | propiedad | Número de warnings con severidad `ERROR` | `int` |
| `format_plan_text` | `(plan: MigrationPlan)` | Reporte de texto plano con avisos | `str` |
| `format_plan_markdown` | `(plan: MigrationPlan)` | Reporte Markdown con tabla de avisos | `str` |
| `write_plan_excel` | `(plan: MigrationPlan, output: str \| Path, *, locale="es")` | Libro de Excel con tablas, columnas, avisos, vistas y rutinas (10.0.0) | `Path` |
| `write_target_excel` | `(output: str \| Path, *, check=None, result=None, undo=None, locale="es")` | Libro de Excel con lo que devuelven `check_target()`, `execute()` y `undo()` (10.0.0) | `Path` |

### Contrato de entrada

| Parámetro | Tipo | Descripción | Restricciones |
|---|---|---|---|
| `source_engine` | `str` | Motor origen | `"mariadb"` para este flujo |
| `target_engine` | `str` | Motor destino | `"oracle"`, `"mysql"`, `"sqlserver"` o `"postgresql"` |
| `sql_server_collation` | `str \| None` | COLLATE para SQL Server | Solo si `target_engine="sqlserver"` |
| `pg_schema` | `str \| None` | Schema PostgreSQL | Solo si `target_engine="postgresql"` |
| `charset` / `collation` | `str \| None` | CHARACTER SET / COLLATE MySQL | Solo si `target_engine="mysql"`; sin indicarlos, los de la base de datos (10.0.0) |
| `oracle_identity_mode` | `Literal["sequence_trigger","identity_by_default_on_null"]` | Modo columnas AUTO_INCREMENT en Oracle destino | Solo si `target_engine="oracle"` |
| `connection` | `SyncDatabaseManager` o `MetadataSource` | Manager MariaDB activo | Lee el catálogo con `metadata_source` (snapshot de `metadata/`, una consulta por tipo de objeto; ADR-003) |
| `schema` | `str` | Nombre del schema MariaDB (`TABLE_SCHEMA`) | Sensible a mayúsculas |
| `table_filter` | `TableFilter \| None` | Tablas y vistas a migrar por patrones *glob* sin distinguir mayúsculas (5.9.0) | Las rutinas no se filtran; si no casa nada, `ValueError`. Una FK hacia una tabla de fuera va como `ALTER TABLE` al final, con el aviso `FK_OUTSIDE_FILTER` |

### Contrato de salida

- **`MigrationPlan.emit_ddl()`** — `str` con el script DDL completo, ordenado por dependencias FK.
- **`MigrationPlan.warnings`** — `list[MigrationWarning]` con `severity`, `message`, `table`, `column`.
- **`MigrationPlan.table_filter`** / **`MigrationPlan.frontier`** (5.9.0) — el filtro aplicado y las tablas de fuera unidas por FK a las del plan (con `TableFilter.frontier`, `True` por defecto); viajan en `to_dict()`/`from_dict()` como claves opcionales (`format_version` no cambia). Las FK hacia tablas de fuera llevan `CanonicalFK.outside_filter=True`. Una vista del plan que lea una tabla de fuera falla en el destino si esa tabla no existe: compruébalo con `validate_views` (modo seco).

### Errores y casos especiales

| Error | Cuándo ocurre |
|---|---|
| `ValueError` | Motor origen/destino no soportado; ninguna tabla ni vista casa con `table_filter` (5.9.0) |
| `MigrationStatementError` | Una sentencia de `execute()` falla (`stop_on_error=True`): `position`, `total`, `statement` y `result`; subclase de `DatabaseOperationError` (4.3.0) |
| `MetadataError` | Error al leer el catálogo del origen (envuelve el error del driver) |
| `TypeError` | `connection` no es un manager de `util_bbdd` ni una `MetadataSource` |

## 3. Componentes y Clases

| Clase | Responsabilidad |
|---|---|
| `MigrationPlanner` | Orquestación del flujo completo |
| `MariaDBSchemaExtractor` | Snapshot de `metadata/` → IR con las convenciones de `INFORMATION_SCHEMA` |
| `MariaDBToOracleTransformer` / `MariaDBToSQLServerTransformer` / `MariaDBToPostgreSQLTransformer` | Mapeo de tipos al dialecto destino |
| `MariaDBFullTypeSchemaExtractor` + `MariaDBToMySQLTransformer` + `MySQLDDLEmitter` | Destino MySQL: conserva el tipo completo (`COLUMN_TYPE`); ver [MySQL](migrate_mysql.md) |

## 4. Dependencias y Requisitos

| Dependencia | Propósito | Requerida | Comportamiento sin ella |
|---|---|---|---|
| `SyncDatabaseManager` con engine MariaDB | Acceso a `INFORMATION_SCHEMA` | Sí | Extracción imposible |
| `mariadb` (MariaDB Connector/Python, extra `util_bbdd[mariadb]`) | Driver del manager sync de MariaDB | Sí | `DriverError` al crear el manager |

## 5. Ejemplos Relacionados

- [Ejemplo: Migración DDL MariaDB → Oracle / SQL Server / PostgreSQL](../examples/migrate_mariadb_source.md) — Script completo de migración con `MigrationPlanner`
