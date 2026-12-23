# API — Migración Oracle como Origen

Orquesta la migración DDL desde Oracle hacia MariaDB, MySQL, SQL Server o PostgreSQL en tres capas desacopladas: extracción de metadatos Oracle, transformación al modelo canónico IR y emisión del script DDL con ordenación topológica por dependencias FK.

## 1. Arquitectura y Diseño

```mermaid
flowchart TD
    PL["MigrationPlanner\n(source='oracle')"]
    EX["OracleSchemaExtractor\n(snapshot de metadata/:\nALL_TAB_COLS, ALL_CONSTRAINTS,\nALL_INDEXES, ALL_VIEWS, ALL_SOURCE)"]
    TR_MB["OracleToMariaDBTransformer"]
    TR_SS["OracleToSQLServerTransformer"]
    TR_PG["OracleToPostgreSQLTransformer"]
    EM["Generadores DDL\n(por motor destino)"]
    OUT["MigrationPlan\n.emit_ddl() → .sql\n.execute(target)"]

    PL --> EX
    EX --> TR_MB & TR_SS & TR_PG
    TR_MB & TR_SS & TR_PG --> EM
    EM --> OUT
```

## 2. Modelo de Datos / Contratos

### API pública

| Clase / Función | Firma simplificada | Descripción | Retorna |
|---|---|---|---|
| `MigrationPlanner` | `(source_engine, target_engine, ...)` | Orquestador principal; valida configuración en `__init__` | instancia |
| `MigrationPlanner.supported_sources` / `supported_targets` | `()` (estáticos) | Motores que admiten `source_engine` y `target_engine`, en orden alfabético (4.3.0) | `tuple[str, ...]` |
| `MigrationPlanner.type_choices` | `(source_engine, target_engine)` (estático) | Tipos origen del par con alternativas de tipo destino para `type_overrides` (6.0.0) | `tuple[TypeChoice, ...]` |
| `MigrationPlanner.plan` | `(connection, schema: str, *, table_filter=None)` | Extrae, transforma y consolida en plan ejecutable; con `table_filter` (`TableFilter.from_patterns` de `util_bbdd.metadata`, 5.9.0) solo las tablas y vistas que casan con los patrones | `MigrationPlan` |
| `MigrationPlan.emit_ddl` | `()` | Script DDL completo listo para guardar en `.sql` | `str` |
| `MigrationPlan.execute` | `(target_connection, *, audit_sink=None, dry_run=False, stop_on_error=True, skip_missing_references=False, on_progress=None, cancel_token=None)` | Ejecuta cada sentencia DDL contra el motor destino; con `audit_sink`, un evento por sentencia ([auditoría](audit.md)); `dry_run`, `stop_on_error`, `on_progress` y `cancel_token` desde 4.3.0 | `ExecutionResult` (4.3.0; antes `None`) |
| `MigrationPlan.check_target` | `(target_connection, *, schema=None, validate_views=False, validate_objects=False)` | Tablas y vistas del plan que ya existen en el destino (y, si se pide, vistas que el destino rechaza), sin cambiar nada (4.3.0) | `TargetCheck` |
| `MigrationPlan.undo` | `(target_connection, positions, *, dry_run=False, audit_sink=None, on_progress=None, cancel_token=None)` | Borra lo que creó una ejecución (`positions` = `ExecutionResult.applied_positions`), salvo tablas con filas, cambiadas o referenciadas (10.0.0) | `UndoResult` |
| `database_creation_options` | `(target)` | Charsets y collations del servidor, los de por defecto y si el usuario puede crear bases (10.0.0) | `DatabaseCreationOptions` |
| `create_database` | `(target, name, *, charset=None, collation=None, audit_sink=None)` | Crea una base vacía; no en Oracle (10.0.0) | `CreatedDatabase` |
| `MigrationPlan.to_dict` | `()` | Plan serializable a JSON (`format="util_bbdd.migration_plan"`, `format_version=1`, `statements_sha256`) para revisarlo y ejecutarlo después sin replanificar (4.3.0) | `dict` |
| `MigrationPlan.from_dict` | `(data)` (de clase) | Reconstruye el plan; vuelve a emitir y exige el mismo `statements_sha256` (4.3.0) | `MigrationPlan` |
| `MigrationPlan.statements_sha256` | `()` | SHA-256 de `emit_statements()` (sentencias separadas por NUL) (4.3.0) | `str` |
| `MigrationPlan.fingerprint` | `()` | Huella del plan, igual a `statements_sha256()`; estable entre versiones menores (7.1.0) | `str` |
| `MigrationPlan.validate_views` | `(target_connection=None, *, include_tables=True, audit_sink=None)` | Valida las vistas en el destino sin dejar cambios ([Vistas](migrate_views.md)) | `list[ViewValidationResult]` |
| `MigrationPlan.suggested_filename` | `(suffix="", ext="sql")` | Nombre `<schema>_<origen>_to_<destino>[_suffix].<ext>` | `str` |
| `MigrationPlan.error_count` | propiedad | Número de warnings con severidad `ERROR` | `int` |
| `format_plan_text` | `(plan: MigrationPlan)` | Reporte de texto plano con avisos agrupados por severidad | `str` |
| `format_plan_markdown` | `(plan: MigrationPlan)` | Reporte Markdown con tabla de avisos | `str` |
| `write_plan_excel` | `(plan: MigrationPlan, output: str \| Path, *, locale="es")` | Libro de Excel con tablas, columnas, avisos, vistas y rutinas (10.0.0) | `Path` |
| `write_target_excel` | `(output: str \| Path, *, check=None, result=None, undo=None, locale="es")` | Libro de Excel con lo que devuelven `check_target()`, `execute()` y `undo()` (10.0.0) | `Path` |

### Contrato de entrada

| Parámetro | Tipo | Descripción | Restricciones |
|---|---|---|---|
| `source_engine` | `str` | Motor origen | `"oracle"` para este flujo |
| `target_engine` | `str` | Motor destino | `"mariadb"`, `"mysql"`, `"sqlserver"` o `"postgresql"` |
| `charset` | `str \| None` | CHARACTER SET MariaDB/MySQL | Solo si `target_engine` es `"mariadb"` o `"mysql"`; sin indicarlo, el de la base (10.0.0) |
| `collation` | `str \| None` | COLLATE MariaDB/MySQL | Solo si `target_engine` es `"mariadb"` o `"mysql"`; sin indicarla, la de la base o la del servidor para `charset` (10.0.0) |
| `engine` / `int_display_width` | `str` / `int` | Motor de almacenamiento (`"InnoDB"`) y ancho de `INT` (`11`; `0` = sin paréntesis) | Solo destino MariaDB/MySQL (con `"mysql"` el ancho de los enteros se quita, salvo `TINYINT(1)`) |
| `number_fallback` | `Literal["DOUBLE","DECIMAL(38,10)","DECIMAL(18,4)","NUMERIC"]` | Tipo para `NUMBER` Oracle sin precisión | Mapeado al equivalente del motor destino (`MigrationPlanner.number_fallback_choices`); `NUMERIC` (9.1.0) es el exacto más amplio |
| `sql_server_collation` | `str \| None` | COLLATE para SQL Server | Solo si `target_engine="sqlserver"` |
| `pg_schema` | `str \| None` | Schema PostgreSQL | Solo si `target_engine="postgresql"`; emite `SET search_path` |
| `view_strategy` | `"auto" \| "transpile" \| "passthrough"` | Reescritura del SQL de las vistas con sqlglot | Ver [Vistas](migrate_views.md) |
| `type_overrides` | `Mapping[str, str] \| None` | Tipo destino elegido por tipo origen, p. ej. `{"DATE": "DATE"}` (6.0.0) | Solo tipos y alternativas de `MigrationPlanner.type_choices(origen, destino)`; si no, `ValueError`. Tabla en la [guía de migración DDL](../guides/ddl_migration_guide.md) §3.2 |
| `connection` | `SyncDatabaseManager` o `MetadataSource` | Manager Oracle activo | Lee el catálogo con `metadata_source` (snapshot de `metadata/`, una consulta por tipo de objeto; ADR-003) |
| `schema` | `str` | Schema/owner Oracle | Sensible a mayúsculas en Oracle |
| `table_filter` | `TableFilter \| None` | Tablas y vistas a migrar por patrones *glob* sin distinguir mayúsculas (5.9.0) | Las rutinas no se filtran; si no casa nada, `ValueError`. Una FK hacia una tabla de fuera va como `ALTER TABLE` al final, con el aviso `FK_OUTSIDE_FILTER` |

### Contrato de salida

- **`MigrationPlan.emit_ddl()`** — `str` con el script DDL completo, ordenado por dependencias FK.
- **`MigrationPlan.warnings`** — `list[MigrationWarning]` con `table`, `column`, `severity` (`INFO`/`WARNING`/`ERROR`), `message` y `proposals`.
- **`MigrationPlan.table_filter`** / **`MigrationPlan.frontier`** (5.9.0) — el filtro aplicado y las tablas de fuera unidas por FK a las del plan (con `TableFilter.frontier`, `True` por defecto); viajan en `to_dict()`/`from_dict()` como claves opcionales (`format_version` no cambia). Las FK hacia tablas de fuera llevan `CanonicalFK.outside_filter=True`. Una vista del plan que lea una tabla de fuera falla en el destino si esa tabla no existe: compruébalo con `validate_views` (modo seco).
- **`MigrationPlan.error_count`** — `int`; verificar antes de `execute()`.
- **`MigrationPlan.to_dict()` / `from_dict()`** (4.3.0) — `MigrationPlan.from_dict(json.loads(json.dumps(plan.to_dict())))`
  emite las mismas sentencias y se ejecuta igual. `from_dict` lanza `MigrationPlanValidationError` (también
  `ValueError`) con un `format` o `format_version` desconocidos, un campo ausente o de otro tipo (con su ruta) o si el
  plan reconstruido no emite las sentencias de `statements_sha256` (p. ej., guardado con otra versión de util_bbdd que
  emite otro DDL: hay que volver a planificar). El hash viaja con los datos y no protege de una manipulación: si el
  fichero no es de confianza, guarda el hash aparte y compáralo con `statements_sha256()` antes de `execute()`.

- **`MigrationPlan.check_target(target)`** (4.3.0) — `TargetCheck` con `conflicts` (`TargetConflict`: `name`, `kind`,
  `existing_name`, `existing_kind`), `views`/`invalid_views` (con `validate_views=True`) y `ok`. Lee el catálogo del
  destino con su `MetadataSource` (manager, `MetadataSource` o `Engine`), sin caché, en `schema` o, por defecto, el
  `pg_schema` del plan (PostgreSQL) o el schema de la conexión. Compara sin distinguir mayúsculas.
- **`MigrationPlan.execute(...)`** (4.3.0) — devuelve `ExecutionResult` (`statements`, `applied`, `failures`,
  `dry_run`, `total`, `ok`). `dry_run=True` comprueba el plan y emite las sentencias sin conectar con el destino.
  `stop_on_error=False` sigue tras una sentencia que falla y la deja en `failures` (`StatementFailure`: `position`,
  `statement`, `error_type`, `message`).
- **Novedades de 10.0.0** — `TargetCheck.missing_references` y, con `validate_objects=True`, `database`, `text`
  (`TextSettings`) y `long_keys` (`LongKey`); `ExecutionResult.applied_positions`, `skipped` y `pending_sql`;
  `StatementFailure.detail` y `caused_by`. Uso:
  [claves a tablas que el plan no crea](../guides/ddl_migration_guide.md#claves-a-tablas-que-el-plan-no-crea-1000).
- **Progreso y cancelación** (4.3.0) — `execute(on_progress=, cancel_token=)` con el contrato de
  [`util_bbdd.progress`](progress_autodoc.md): operación `"migrate"`, fase `"statements"`, un evento `0` de N al empezar
  y uno por sentencia enviada (aplicada o fallida) con su primera línea; con `dry_run`, solo el `0` de N. La cancelación
  se comprueba antes de cada sentencia y lanza `OperationCancelledError`; las sentencias anteriores quedan aplicadas y
  están en su `result` (10.0.0). `undo` usa la fase `"undo"`.
- **Atomicidad**: `execute()` **no es atómico**. MySQL, MariaDB y Oracle confirman cada sentencia DDL por sí mismas y no
  se pueden deshacer; PostgreSQL y SQL Server confirman tras cada una para comportarse igual. Si una sentencia falla,
  las anteriores quedan aplicadas: comprueba antes con `check_target()` y `dry_run=True`.

### Errores y casos especiales

| Error | Cuándo ocurre |
|---|---|
| `ValueError` | Motor origen/destino no soportado o el mismo en los dos lados, charset/collation inválidos, `type_overrides` o `view_strategy` no válidos; ninguna tabla ni vista casa con `table_filter` (5.9.0) |
| `MigrationStatementError` | Una sentencia de `execute()` falla (`stop_on_error=True`): `position`, `total`, `statement` y `result`; subclase de `DatabaseOperationError` (4.3.0) |
| `MetadataError` | Error al leer el catálogo del origen (envuelve el error del driver) |
| `TypeError` | `connection` no es un manager de `util_bbdd` ni una `MetadataSource` |

## 3. Componentes y Clases

| Clase | Responsabilidad |
|---|---|
| `MigrationPlanner` | Orquestación del flujo extracción → transformación → emisión |
| `OracleSchemaExtractor` | Snapshot de `metadata/` (catálogos `ALL_*`) → IR |
| `OracleToMariaDBTransformer` / `OracleToSQLServerTransformer` / `OracleToPostgreSQLTransformer` | Mapeo de tipos Oracle al dialecto destino |
| `MariaDBDDLEmitter` / `SQLServerDDLEmitter` / `PostgreSQLDDLEmitter` | Generación del DDL final por motor |

## 4. Dependencias y Requisitos

| Dependencia | Propósito | Requerida | Comportamiento sin ella |
|---|---|---|---|
| `SyncDatabaseManager` con engine Oracle | Acceso a catálogos `ALL_*` | Sí | Extracción imposible |
| `oracledb` (extra `util_bbdd[oracle]`) | Driver del manager sync de Oracle | Sí | `DriverError` al crear el manager |

## 5. Ejemplos Relacionados

- [Ejemplo: Migración DDL Oracle → MariaDB / SQL Server / PostgreSQL](../examples/migrate_oracle_mariadb.md) — Script completo de migración con `MigrationPlanner`
