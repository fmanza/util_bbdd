# CRUD Masivo (BulkCrud)

Proporciona operaciones de INSERT, UPDATE y DELETE masivo sobre tablas existentes usando DataFrames de pandas como fuente, con normalización de identificadores por motor, procesamiento por lotes y auditoría opcional.

## 1. Arquitectura y Diseño

```mermaid
flowchart TD
    A[BulkCrud] --> B[validate_engine]
    B -->|OK| C{Operación}
    C -->|insert| D["bulk_insert_from_df()"]
    C -->|update| E["bulk_update_from_df()"]
    C -->|delete| F["bulk_delete_from_df()"]
    D & E & F --> G{generar_sql?}
    G -->|Sí| H[Generar fichero .sql]
    G -->|No| I[BatchStatementExecutor]
    H --> I
    I --> J[SQLAlchemy → BD por lotes]
    J --> K["AuditManager.registrar\n(tabla, motor, filas, tiempo_seg)"]
```

## 2. Modelo de Datos / Contratos

### API pública

| Método | Firma simplificada | Descripción | Retorna |
|---|---|---|---|
| `BulkCrud` | `(engine, *, batch?, audit?, rejects?, execution?, parallel?)` | Crea instancia con engine SQLAlchemy y [paquetes de opciones](#paquetes-de-opciones-v300) (v3.0.0; hasta v2.x, 16 parámetros sueltos: [guía de migración](../guides/api_3_0_migration.md)) | `BulkCrud` |
| `bulk_insert_from_df` | `(df, tabla_destino, generar_sql?, path_sql?, override_identity?, exclude_autoincrement_pk?, *, dry_run?, on_progress?, cancel_token?)` | INSERT masivo desde DataFrame | `None` |
| `bulk_insert_from_chunks` | `(chunks, tabla_destino, *, override_identity?, exclude_autoincrement_pk?, on_progress?, cancel_token?, disable_indexes?, parallel?)` | INSERT streaming de iterable de DataFrames; resuelve columnas/identidad una sola vez. `disable_indexes=True` o `"secondary"` (7.2.0): índices secundarios no únicos desactivados durante toda la secuencia y reconstruidos al final, también tras un error o una cancelación, con la estrategia por motor de `maintenance_scope` y sin tocar constraints; `"all"` → `InvalidArgumentError` (`BULK_CHUNKS_DISABLE_INDEXES_ALL`). Resultado en `last_maintenance_result` | `int` (filas insertadas) |
| `bulk_update_from_df` | `(df, tabla_destino, generar_sql?, path_sql?, *, dry_run?, on_progress?, cancel_token?)` | UPDATE masivo desde DataFrame | `None` |
| `bulk_delete_from_df` | `(df, tabla_destino, generar_sql?, path_sql?, *, dry_run?, on_progress?, cancel_token?)` | DELETE masivo desde DataFrame | `None` |
| `bulk_update_from_chunks` | `(chunks, tabla_destino, *, on_progress?, cancel_token?, parallel?)` | UPDATE en streaming: `bulk_update_from_df` por chunk dentro de una sola sesión; lee el iterable de forma perezosa y lo cierra al terminar. Con `parallel=ParallelOptions(...)` (9.1.0, también en INSERT y DELETE), cada chunk va en su hilo y su transacción y deja de ser atómica (ver [carga paralela](../functional/bulk_parallel_loading.md)) | `int` (filas enviadas) |
| `bulk_delete_from_chunks` | `(chunks, tabla_destino, *, on_progress?, cancel_token?, parallel?)` | DELETE en streaming, como `bulk_update_from_chunks` | `int` (filas enviadas) |
| `last_operation_rows_committed` | propiedad | Filas de la última operación (o de la que falló) ya confirmadas en la BD, es decir, su prefijo confirmado. Con `commit_every_n_chunks`, las de los commits periódicos: para reanudar, `df.iloc[n:]`, o saltar `n` filas de la secuencia en `*_from_chunks` (cuentan como una operación). En modo atómico, todas las de la operación cuando su transacción (o la de `bulk_session`) se confirma y 0 si falla (desde 4.5.0; antes, siempre 0). Son filas enviadas, no las que la BD dice haber modificado: un UPDATE o DELETE de una clave inexistente cuenta. En una carga paralela, las de las particiones confirmadas | `int` |
| `rows_committed` | propiedad | Acumulado de la instancia de las filas confirmadas, con las mismas reglas que `last_operation_rows_committed` (incluidas las cargas paralelas desde 4.5.0) | `int` |
| `rows_rejected` | propiedad | Con `on_error="isolate"`: filas rechazadas por la instancia (acumulado), escritas en `rejects.csv_path`. No están en la BD ni en la auditoría, pero sí cuentan en `rows_committed` y `last_operation_rows_committed`, que son posiciones de la entrada para reanudar | `int` |
| `bulk_session` | `(*, atomic=True)` | Context manager para loop de inserts con 1 transacción | `Generator[None, None, None]` |
| `rejects_scope` | `(*, partition=None, row_offset=0)` | Con `on_error="isolate"`: las operaciones del bloque forman una sola secuencia para los rechazos — un presupuesto de `max_rejects` y la columna `fila` continua desde `row_offset` (p. ej. chunks con `bulk_insert_from_df` dentro de `bulk_session`, o reanudar tras `last_operation_rows_committed`); `partition` va a la columna `particion`. Sin `isolate` no hace nada; anidado → `RuntimeError` | `Generator[None, None, None]` |
| `maintenance_scope` | `(tabla_destino, disable_constraints=True, disable_indexes=False, require_optimization=False, validate_fks_after=True)` | Context manager que deshabilita FKs/triggers e índices para cargas >1 M filas; restaura siempre al salir. Requiere `bulk_session` activo. Con `require_optimization=True`, `RuntimeError` si no puede desactivar nada (p. ej. PostgreSQL sin ser superusuario, en una tabla ajena o con claves foráneas). En Oracle, `DISABLE`/`ENABLE CONSTRAINT` confirman la transacción de la sesión; si el bloque falla, las constraints se reactivan tras el rollback de la sesión. `disable_indexes=True` (o `"secondary"`, v3.2.0) desactiva los índices secundarios no únicos y los reconstruye al salir, con la misma estrategia que `DumpConfig.manage_indexes`: SQL Server `DISABLE`→`REBUILD`, Oracle `UNUSABLE`→`REBUILD`, PostgreSQL `DROP`→recreación (en la transacción de la sesión), MyISAM/Aria `DISABLE KEYS`; en InnoDB solo con `commit_every_n_chunks` (en la sesión atómica se omite: su DDL confirmaría lo pendiente). Nunca PK, UNIQUE ni el clustered. `"all"` (v3.3.0): también índices únicos y PK/UNIQUE con sus FK entrantes, sin control de duplicados durante la carga (solo datos validados); exige `disable_constraints=True`, no admite `on_error="isolate"` y, si un único no se reconstruye, lanza `IndexRebuildError` con las claves repetidas (en PostgreSQL y SQL Server la sesión deshace también la carga). `validate_fks_after` (v3.3.0, MariaDB/MySQL; activado por defecto desde v3.4.0): comprueba huérfanos por FK al reactivar `FOREIGN_KEY_CHECKS` (~1 % de la carga); `False` devuelve la fila única `"unverified"` de antes. Qué hace por motor: [guía de constraints](../guides/performance_audit_constraints_guide.md#referencia-rapida-por-motor) | `MaintenanceScopeResult` (`optimization_applied`; `constraint_results` e `index_results` al salir del bloque) |
| `preview` | `(df, tabla_destino, *, operation, mapping?, override_identity?, exclude_autoincrement_pk?, count_matches?)` | Vista previa sin escribir (7.1.0): mapeo, problemas y filas coincidentes; ver [Vista previa](#vista-previa-sin-escribir-710) | `BulkPreview` |
| `reflect_table` | `(tabla_destino)` | Refleja tabla SQLAlchemy (con caché interno) | `Table` |
| `sync_pk_sequences` | `(tables=None, *, allow_rewind=False)` | Pone los contadores PK por delante del `MAX` actual. Desde 9.5.0 **solo avanzan**: si ya van por delante (se borraron las últimas filas) o la tabla está vacía, no se tocan, para no volver a dar ids usados. `allow_rewind=True` los iguala al máximo; `dump` lo usa con `truncate_target=True`. Llámalo fuera de `bulk_session()`: usa otra conexión y no ve lo que la sesión no ha confirmado; dentro de una avisa en el log (11.2.0) | `list[PKSyncResult]` |
| `audit_failures` | propiedad | Registros de auditoría que no se pudieron escribir en el CSV (con `audit.strict=False`). Este y el resto de contadores de auditoría, y `rows_rejected`, incluyen los de las cargas paralelas de la instancia | `int` |
| `audited_rows` | propiedad | Filas de los registros escritos en el CSV de auditoría (incluye `generar_sql=True`) | `int` |
| `unaudited_committed_rows` | propiedad | Con `commit_every_n_chunks`: filas confirmadas por commits periódicos que no constan en el CSV porque la sesión falló antes de confirmar entera su operación | `int` |
| `audit_uncommitted_records` | propiedad | Con `audit.strict=True`: registros escritos en el CSV antes de un commit que falló; sus filas pueden no estar en la BD | `int` |
| `options` | propiedad | Paquetes de opciones de la instancia (v3.0.0) | `BulkOptions` |
| `batch_sizes` | propiedad | Filas por lote resueltas de cada operación (`insert`, `update`, `delete`) | `dict[str, int]` |
| `audit_run_id` | propiedad | `run_id` de los eventos de `audit.sink` (el recibido o uno nuevo por instancia); `None` sin destino | `str \| None` |
| `parallel_plan` | `(operation, rows)` | Plan de ejecución de un `bulk_*_from_df` con las `ParallelOptions` de la instancia: hilos, motivos (`reasons`) y `atomic` (desde 4.5.0: `True` si la operación irá en una sola transacción; `False` con más de un hilo o con `commit_every_n_chunks`). Sin `parallel`, en serie | `ParallelPlan` |
| `last_maintenance_result` | propiedad | 7.2.0: índices del último `bulk_insert_from_chunks(disable_indexes=...)` (`index_results` por índice; `constraint_results` vacío), también si falló o se canceló; `None` si no desactivó índices | `MaintenanceScopeResult \| None` |
| `last_parallel_result` | propiedad | Resultado de la última carga paralela (también tras `ParallelLoadError` y, desde 10.8.0, si falló la lectura del origen o la reactivación de constraints o índices); `None` si no hubo. Desde 4.5.0 sus `total_rows` cuentan en `rows_committed` y `last_operation_rows_committed`. Si falló alguna partición, las confirmadas no forman un prefijo: para reanudar, `partition_results` dice qué particiones fallaron | `ParallelLoadResult \| None` |

### Contrato de entrada

| Parámetro | Tipo | Descripción | Restricciones |
|---|---|---|---|
| `engine` | `Engine` | Engine síncrono de SQLAlchemy | No puede ser `None`; lanza `ValueError` si es `None` |
| `batch.chunk_size` | `int \| None` | Filas por lote. `None` elige el lote por motor y operación: 20 000 en el INSERT y el DELETE de PostgreSQL y en el DELETE de SQL Server, 5000 en el resto; con `commit_every_n_chunks`, 5000 en todas. Un entero se usa en todas las operaciones. `batch_sizes` devuelve los lotes resueltos | Default `None` (hasta v0.24.x, `5000`) |
| `audit.csv_path` | `str \| Path \| None` | Ruta del CSV de auditoría (desde v1.1.0 también `str`) | `None` desactiva la auditoría |
| `execution.fast_executemany` | `bool` | Si `True` (default) y el engine es `mssql+pyodbc`, activa `fast_executemany` en el dialecto, igual que `create_engine(..., fast_executemany=True)` (INSERT ~12× más rápido). Sin efecto en otros motores | Default `True` |
| `execution.insert_resolver` | `InsertStrategyResolver \| None` | Estrategia INSERT personalizada | Default `None` (resolución automática por motor) |
| `batch.commit_every_n_chunks` | `int \| None` | Commit cada N lotes en lugar de una sola transacción. La carga deja de ser atómica | Default `None` (una sola transacción) |
| `execution.pg_copy_format` | `"text"` \| `"auto"` | PostgreSQL con psycopg (9.1.0): con `"auto"`, el COPY de cada lote va en formato binario si todas sus columnas son de tipos con conversión exacta (enteros, `float`, `numeric`, texto, `bytea`, `date`, `time`, `timestamp`/`timestamptz`, `bool`, `uuid`) y sus valores del tipo Python que les corresponde (`bool` no vale como entero, `float` no vale como `numeric`, fechas con zona solo en `timestamptz`); si no, en texto, como antes. Mismas filas en la tabla (1M filas: −18 %). `"text"`: siempre texto. Ignorado con otro driver o con `insert_resolver` | Default `"auto"` |
| `execution.insert_via_openjson` | `bool` | SQL Server con `pymssql` (9.1.0) o `mssql_python` (9.3.0): cada lote de INSERT se envía como un único `INSERT … SELECT FROM OPENJSON(?)` con las filas serializadas en JSON, en lugar de `executemany` (200K filas: 58,9 s → 5,1 s). Respeta `IDENTITY_INSERT` y lo desactiva aunque el lote falle; `DATETIME2` conserva los microsegundos (con `executemany` también, desde 9.5.0: antes pymssql los truncaba a milisegundos). Un lote con binarios, `datetime` con zona o columnas heterogéneas, o una base con nivel de compatibilidad < 130, sigue por `executemany`, en trozos de 16 MB como mucho (pymssql escribe los binarios como literales en la sentencia; un lote de 130 MB cortaba la conexión). Con `False`, el `executemany` va sin trocear. Con `mssql_python`, el `executemany` envía en milisegundos los `datetime` de columnas `DATETIME`/`SMALLDATETIME`, como pymssql. Ignorado con pyodbc (usa `fast_executemany`) y en otros motores | Default `True` |
| `execution.insert_via_tuples_oracle` | `bool` | Oracle con `oracledb` (9.3.0): cada lote de INSERT va como tuplas al `executemany` del driver (`INSERT … VALUES (:1, …)`), con las mismas conversiones de tipo (`bind_processor`) y `setinputsizes` que SQLAlchemy, en lugar de un `dict` por fila. Mismas filas en la tabla (1M filas, Oracle 23: 15,52 s → 11,97 s, −23 %). Las tablas con LOB (`CLOB`, `BLOB`…), `JSON` o intervalos siguen por el `executemany` de SQLAlchemy. Con `rejects.on_error="isolate"` sigue aislando con `batcherrors`. Ignorado con `cx_Oracle`, en otros motores y con `insert_resolver` | Default `True` |
| `execution.update_via_staging` | `bool` | MySQL/MariaDB y PostgreSQL: `bulk_update_from_df` carga cada lote en una tabla temporal y aplica un único `UPDATE` con join en lugar de un UPDATE por fila (1M filas: MySQL/MariaDB ~12,5×, PostgreSQL 2,35×). Mismo resultado final; requiere el privilegio `CREATE TEMPORARY TABLES` (MySQL/MariaDB) o `TEMP` (PostgreSQL, se comprueba antes de intentarlo); sin él, vuelve al UPDATE fila a fila y registra un WARNING (una vez por instancia). SQL Server (7.2.0): un `UPDATE … JOIN OPENJSON` por lote, sin tabla temporal; un lote con valores que OPENJSON no convertiría exactos (binarios, `datetime` con zona…) va fila a fila. Una PK `DATETIME`/`SMALLDATETIME` se compara, por las dos vías, con el valor en milisegundos y convertido al tipo de la columna (`CAST(… AS DATETIME)`), como se guardó al insertarlo (9.3.0; antes, con pyodbc y mssql-python, el UPDATE y el DELETE no encontraban las filas cuyos milisegundos no acaban en 0). Ignorado en otros motores | Default `True` |
| `batch.prefetch_blocks` | `bool` | Prepara el lote siguiente de INSERT y UPDATE en un hilo (cola de 2) mientras se envía el actual. Mismo resultado. 1M filas: SQL Server INSERT −10,6 % / UPDATE −6,2 %, MySQL y MariaDB −2 % a −6 %, Oracle/PostgreSQL/SQLite sin cambio medible | Default `False` |
| `rejects.on_error` | `"raise" \| "isolate"` | `"raise"`: un error en un lote hace fallar la operación. `"isolate"`: cada lote va en un SAVEPOINT; si falla con `IntegrityError` o `DataError` (PK duplicada, FK, valor demasiado largo...), se reenvía por mitades hasta aislar las filas que fallan, que se omiten y se escriben en `rejects.csv_path`; el resto se aplica. Otros errores se propagan. Solo INSERT, UPDATE y DELETE ejecutados (no `generar_sql`); también en `ParallelBulkLoader` (por partición) y `dump`. Coste: sin filas malas, un SAVEPOINT por lote; cada fila mala reenvía unas 2 veces su lote (ver [benchmarks](../guides/benchmarks.md#tuning-de-carga-masiva-bulk)) | Default `"raise"` |
| `rejects.csv_path` | `str \| Path \| None` | CSV de filas rechazadas (desde v1.1.0 también `str`) (UTF-8, tabuladores; se crea con cabecera o se añade): `timestamp`, `tabla`, `operacion`, `particion` (la de `ParallelBulkLoader`; vacía con `BulkCrud`), `fila` (posición base 0 en la entrada; en `*_from_chunks`, en la secuencia), `error` (clase y primera línea del error del driver) y `valores` (JSON con las columnas de la tabla). **Contiene datos de las filas**; las celdas que empiezan como una fórmula (`=`, `+`, `-`, `@`) llevan un `'` delante | Obligatorio con `on_error="isolate"`; `ValueError` sin él o si se pasa con `"raise"` |
| `rejects.max_rejects` | `int \| None` | Filas que una operación (un `*_from_chunks` es una; dentro de `rejects_scope`, todas las del bloque juntas) puede rechazar; la siguiente hace fallar la operación con su error y una nota, como sin aislamiento (lo ya escrito en el CSV se queda) | Default `None` (sin límite); entero ≥ 0; solo con `on_error="isolate"` |
| `audit.strict` | `bool` | Qué hacer si falla la escritura del CSV de auditoría (fichero abierto en Excel, disco lleno, permisos). `False`: la operación sigue, porque sus datos ya están en la BD; se registra un ERROR con los registros perdidos y se cuentan en `audit_failures`. `True`: se propaga `AuditError`/`OSError`; dentro de `bulk_session` la auditoría se escribe antes del commit y el fallo deshace la sesión. Si lo que falla es el commit, lo ya escrito se cuenta en `audit_uncommitted_records` | Default `False` |
| `audit.warn_if_disabled` | `bool` | Sin `audit.csv_path` ni `audit.sink`, avisar una vez con un WARNING de que la auditoría está deshabilitada. `ParallelBulkLoader` y `dump` pasan `False` a sus instancias y avisan una sola vez por carga | Default `True` |
| `execution.strip_strings` | `bool` | Si `True`, quita los espacios de los extremos de las cadenas antes de enviarlas (INSERT, UPDATE, DELETE y SQL generado). `dump` pasa `False` para copiar el origen sin alterarlo | Default `True` |
| `execution.coerce_to_table` | `bool` | Convierte el **texto** que va a una columna numérica, lógica o de fecha al tipo de la columna, si es exacto (9.5.0). Ver [Texto y tipos de la tabla](#texto-y-tipos-de-la-tabla-950) | Default `True` |
| `execution.null_markers` | `tuple[str, ...]` | Textos que son NULL en una columna que no es de texto (9.5.0), con `coerce_to_table`. Para un fichero, `DEFAULT_NULL_MARKERS` | Default `()` |
| `execution.timezone_policy` | `"naive" \| "utc"` | Fechas con zona hacia una columna que no la guarda (9.5.0): la hora local que trae el valor o la hora UTC. Las columnas con zona guardan el instante | Default `"naive"`; otro valor, `ValueError` |
| `execution.reflect_foreign_keys` | `bool` | Si `True`, la `Table` de `reflect_table` incluye las claves foráneas de la tabla. `BulkCrud` no las usa: con `False` no se leen y la reflexión es más barata (SQL Server: ≈ 32 → 16 ms por tabla). `dump` pasa `False` | Default `True` |
| `parallel` | `ParallelOptions \| None` | Ejecución paralela de `bulk_*_from_df`: el DataFrame se reparte en particiones disjuntas (INSERT: tramos consecutivos; UPDATE/DELETE: por PK, o `partition_column`, por rangos si es una columna entera o datetime y por hash si no) que carga `ParallelBulkLoader`, una transacción por partición. **Deja de ser atómica.** Ver [carga paralela](#carga-paralela-desde-bulkcrud-v300) | Default `None` (en serie) |
| `df` | `pd.DataFrame` | Datos fuente | No puede estar vacío; columnas deben coincidir con tabla destino |
| `tabla_destino` | `str` | Nombre de la tabla en BD | Debe existir; se normaliza mayúsculas/minúsculas por motor |
| `generar_sql` | `bool \| None` | Alias de `dry_run` (se prefiere `dry_run`). `True`: escribir el SQL generado en fichero **sin ejecutar nada**; `False`: ejecutar | Si `True`, `path_sql` es obligatorio. `None` (default): lo que diga `dry_run`; sin ninguno de los dos, **ejecuta** (desde 5.0.0; hasta 4.x generaba el SQL, ver [Migración a la API 5.0](../guides/api_5_0_migration.md)) |
| `dry_run` | `bool \| None` | Modo seco (desde 4.5.0, solo palabra clave; nombre preferido desde 5.0.0): `True` escribe el SQL en `path_sql` sin tocar la BD; `False` o `None` (default) ejecuta | `ValueError` si contradice a `generar_sql` |
| `path_sql` | `str \| Path \| None` | Directorio base para el fichero SQL (desde v1.1.0 también `str`) | Nombre generado automáticamente (tabla + operación + timestamp) |

### Paquetes de opciones (v3.0.0)

Los paquetes están en `util_bbdd.bulk` (y en `util_bbdd.bulk.options`). Son inmutables (`frozen`) y validan sus valores al
construirse, antes de tocar la BD. `ParallelBulkLoader` recibe los mismos.

| Paquete | Campos (default) |
|---|---|
| `BatchOptions` | `chunk_size=None`, `commit_every_n_chunks=None`, `prefetch_blocks=False` |
| `AuditOptions` | `csv_path=None`, `strict=False`, `sink=None`, `run_id=None`, `warn_if_disabled=True` |
| `RejectOptions` | `on_error="raise"`, `csv_path=None`, `max_rejects=None` |
| `ExecutionOptions` | `fast_executemany=True`, `insert_resolver=None`, `insert_via_openjson=True`, `pg_copy_format="auto"`, `insert_via_tuples_oracle=True`, `update_via_staging=True`, `strip_strings=True`, `reflect_foreign_keys=True`, `keep_nan=False`, `coerce_to_table=True`, `null_markers=()`, `timezone_policy="naive"` (estas tres, 9.5.0) |
| `ParallelOptions` | `mode="manual"`, `max_workers=4`, `partition_column=None`, `min_rows=None`, `disable_constraints=False`, `disable_indexes=False` (v3.2.0; `"all"` desde v3.3.0), `retry=RetryOptions()`, `require_atomic=False` (v4.5.0: `True` fuerza un hilo para que cada `bulk_*_from_df` sea atómico; solo `BulkCrud`, sin `commit_every_n_chunks`), `constraints_journal=None` (9.5.0, ver [carga paralela](bulk_parallel.md)) |
| `RetryOptions` | `max_retries=0`, `backoff=(0.5, 30.0)`, `retry_on=None` |

```python
from util_bbdd.bulk import AuditOptions, BatchOptions, BulkCrud, RejectOptions

crud = BulkCrud(
    engine,
    batch=BatchOptions(commit_every_n_chunks=20),
    audit=AuditOptions(csv_path="logs/audit.csv"),
    rejects=RejectOptions(on_error="isolate", csv_path="logs/rejects.csv", max_rejects=100),
)
```

### Carga paralela desde BulkCrud (v3.0.0)

Con `parallel=ParallelOptions(...)`, `bulk_insert_from_df`, `bulk_update_from_df` y `bulk_delete_from_df` (con
`generar_sql=False`) consultan [`ParallelPlanner`](bulk_parallel.md#planificador-parallelplanner-v300): si el plan da más de
un hilo, reparten el DataFrame y lo cargan con `ParallelBulkLoader`; si no, siguen en serie como siempre.

- `mode="manual"`: `max_workers` hilos, recortados por la capacidad del pool, SQLite (un solo escritor) y el UPDATE de
  PostgreSQL sin privilegio `TEMP`.
- `mode="auto"`: además, solo paraleliza las combinaciones de motor y operación que ganan en las mediciones del banco
  ([benchmarks](../guides/benchmarks.md#carga-paralela-por-particiones)) y desde el menor volumen medido.
- Siempre en serie: con `generar_sql=True`, dentro de `bulk_session()` (los hilos usan otras conexiones) y en las vías
  `*_from_chunks` (el iterable se recorre una sola vez y la reanudación de una partición necesita volver a leerla).
- Cada partición es una transacción: si alguna falla, las demás quedan confirmadas y se lanza `ParallelLoadError`, con el
  `ParallelLoadResult` en `exc.result` y en `last_parallel_result`.
- Con `rejects.on_error="isolate"`, el CSV de rechazos lleva la partición en `particion` y en `fila` la posición dentro de
  ella (no en el DataFrame); `max_rejects` es por partición. Dentro de `rejects_scope()` la carga va en serie.
- UPDATE y DELETE se reparten por rangos solo si la PK es una columna entera o datetime **sin repetidos**; si no, por
  hash, para que las filas con la misma clave vayan siempre a la misma partición.

```python
from util_bbdd.bulk import BulkCrud, ParallelOptions

crud = BulkCrud(engine, parallel=ParallelOptions(mode="auto"))
print(crud.parallel_plan("insert", len(df)).reasons)  # por qué irá en serie o en paralelo
crud.bulk_insert_from_df(df, "ventas", generar_sql=False)
```

#### Si se pierde la conexión durante el COMMIT (11.0.2)

Si la conexión se corta mientras se confirma, el servidor puede haber guardado las filas sin que llegue la respuesta. En
ese caso:

- Un INSERT **no se reintenta**, aunque `RetryOptions(max_retries=N)` o `retry_on` lo permitan: en una tabla sin PK ni
  clave única, repetirlo duplicaría las filas sin ningún error. La partición queda en `partition_errors` con el texto
  `el resultado del COMMIT es incierto`, y sus filas no cuentan en `total_rows`.
- UPDATE y DELETE sí se reintentan: van por PK y repetirlos deja la tabla igual.
- Si el servidor contesta que ha deshecho la transacción (conflicto de serialización o deadlock), se reintenta como
  cualquier otro error transitorio.
- Sin carga paralela, `BulkCrud` no reintenta nunca. La excepción es la del driver y lleva la misma frase en
  `exc.__notes__`.

Antes de repetir la carga, comprueba en la tabla si las filas de esa partición están. Con `commit_every_n_chunks`,
`PartitionResult.rows` da las confirmadas con seguridad: la duda es solo sobre las del último COMMIT.

### Texto y tipos de la tabla (9.5.0)

Con `coerce_to_table=True` (por defecto) el tipo lo decide la tabla destino, no el contenido:

| Texto | Columna | Se envía |
|---|---|---|
| `"01234"` | `VARCHAR` | `"01234"`: las columnas de texto no se tocan |
| `"01234"` | `INTEGER` | `1234` |
| `"1.50"` | `NUMERIC` | `Decimal("1.50")` |
| `"true"`, `"0"` | `BOOLEAN`, `BIT`, `TINYINT(1)` | verdadero, falso |
| `"2024-01-02"`, `"2024-01-02T03:04:05.123456+02:00"` | `DATE`, `DATETIME`, `TIMESTAMP` | la fecha |
| `"1,5"`, `"03/04/2024"`, `"5.5"` hacia `INTEGER` | — | como está: no es exacto o es ambiguo, y decide el motor |

Los valores que ya llegan con su tipo no cambian, con una excepción: los números (11.2.0) y los lógicos (11.2.1) de una
columna `object` del DataFrame (las celdas de un Excel) se envían como texto si la columna es de texto; con `mssql-python`, también las
fechas. Antes, Oracle y SQL Server rechazaban una columna con valores de varios tipos o cambiaban unos por el tipo de otros. En Oracle, un
lógico se guarda como `TRUE` o `FALSE` (`1` o `0` antes de la 23), y una columna de texto no admite fechas junto con textos o números:
conviértelas antes en texto. Con `coerce_to_table=False`, los valores se envían como hasta 9.4.0,
salvo los números de una columna con algún `Decimal` hacia una de texto de SQL Server o SQLite, que van como texto (11.2.3 y 11.2.5).

SQLite no admite `Decimal`. Hacia una columna entera, `JSON` o sin tipo se envía como `int` o `float` si guarda el número exacto; si no, como
texto en la columna sin tipo y con error en las demás. Hacia un `BLOB`, cualquier número va como los bytes de su texto (11.2.6).

En PostgreSQL con `psycopg` (3), un `float` o `Decimal` sin decimales hacia una columna entera va como `int` (11.2.6): pandas convierte en `float`
una columna de enteros con nulos. Con decimales (`1.5`), PostgreSQL rechaza el lote.

SQL Server quita los decimales de un número hacia una columna entera (`1` por `1.5`) y lo redondea a los decimales de una `DECIMAL`, `NUMERIC`
o `MONEY`, con cualquier driver. Con `pyodbc`, varios `Decimal` así daban un error hasta la 11.2.5, también hacia una `FLOAT`.

`read_tabular` e `iter_tabular` leen un CSV (o una hoja de Excel, solo `read_tabular`) sin deducir tipos: `pandas.read_csv`
convierte `01234` en `1234` y `NA` en nulo antes de que la tabla pueda decidir. Solo la celda vacía es nula.

```python
from util_bbdd.bulk import DEFAULT_NULL_MARKERS, BulkCrud, iter_tabular
from util_bbdd.bulk.options import ExecutionOptions

crud = BulkCrud(engine, execution=ExecutionOptions(null_markers=DEFAULT_NULL_MARKERS))
crud.bulk_insert_from_chunks(iter_tabular("clientes.csv", delimiter=";"), "clientes")
```

Si las filas del CSV tienen más campos que la cabecera, se lanza `InvalidArgumentError` (`TABULAR_EXTRA_FIELDS`) o
`ParserError`, ambos `ValueError`. Hasta 11.1.0, si era la primera fila, los valores quedaban bajo otra columna sin avisar.
También cuenta un separador al final de línea que la cabecera no lleva.

Si la cabecera repite un nombre (`id,nombre,nombre`), el DataFrame también lo repite (11.2.0), y la carga falla con
`BULK_REPEATED_TARGET` si esa columna va a la tabla. Hasta 11.1.0 la segunda se llamaba `nombre.1`, como en pandas, y se
ignoraba sin avisar. Para cargar solo una, cambia antes los nombres: `df.columns = ["id", "nombre", "otro"]`.

No validan nada más del fichero (tamaño, codificación, separador): si viene de un tercero, compruébalo antes.

### Emparejado de columnas

Cada columna del `DataFrame` va a la de la tabla que se llama igual. Si no hay ninguna, a la del nombre como lo guarda el motor
sin comillas (`FOO` es `foo` en PostgreSQL) y, si tampoco, a la única que coincide sin distinguir mayúsculas. Las que no
coinciden con ninguna se ignoran.

Desde 10.6.0, si dos columnas van a la misma (`V` y `v` hacia `v`) o no se sabe a cuál va una, la operación falla antes de escribir.
Antes se guardaba solo la última, sin avisar. Solo cuentan las columnas que se envían: en un DELETE, las de la clave primaria.

En los `*_from_chunks`, cada bloque se comprueba antes de escribirlo. Si falla uno, los anteriores se deshacen, salvo los ya
confirmados con `commit_every_n_chunks` o en paralelo; en paralelo el error llega como `ParallelLoadError`.

### Vista previa sin escribir (7.1.0)

`crud.preview(df, tabla, operation=..., mapping=None, count_matches=True)` devuelve un `BulkPreview` sin tocar los datos: el mapeo de
columnas (`mapping`, explícito o [por nombre](#emparejado-de-columnas)), las columnas ignoradas y enviadas, los
problemas que impiden la carga (`issues`, cada uno con un código `BULK_PREVIEW_*` y `params`), las filas y, en
UPDATE/DELETE (o INSERT con la PK), las filas distintas del destino con esas claves (`matches`; `None` con
`count_matches=False`). `preview.ok` dice si
se puede cargar y `preview.fingerprint()` identifica la estructura (operación, tabla, columnas, PK y mapeo), no los
datos: compárala con la de una vista previa nueva antes de cargar.

En SQL Server, una columna con `DEFAULT` no se da por obligatoria y una calculada no se envía, aunque el usuario no tenga permiso
`VIEW DEFINITION` (10.5.0). Hasta 10.4.0, sin él, la vista previa pedía la primera (`BULK_PREVIEW_MISSING_REQUIRED`) y la carga
fallaba con la segunda (error 271).

```python
preview = crud.preview(df, "clientes", operation="update", mapping={"codigo": "id", "poblacion": "ciudad"})
if preview.ok:
    crud.bulk_update_from_df(df.rename(columns=dict(preview.mapping))[list(preview.mapping.values())], "clientes")
else:
    print([(issue.code, dict(issue.params)) for issue in preview.issues])
```

Desde 9.5.0, `preview.unconvertible` da, por columna, cuántos textos no son del tipo de la columna (se enviarán como están
y lo normal es que el motor los rechace) y `preview.warnings`, los avisos que no impiden la carga:
`BULK_PREVIEW_TIMEZONE_DROPPED` (`columns`), fechas con zona hacia columnas que no la guardan con `timezone_policy="naive"`.
Ninguno lleva valores ni cambia `ok` o `fingerprint()`.

`crud.preview_from_chunks(chunks, tabla, operation=...)` (9.5.0) hace lo mismo con un fichero que no cabe en memoria: recorre
los bloques y suma filas, coincidencias y textos no convertibles. Una clave repetida en dos bloques cuenta dos veces.

Códigos: `BULK_PREVIEW_UNKNOWN_COLUMNS`, `BULK_PREVIEW_MAPPING_NOT_IN_FRAME`, `BULK_PREVIEW_NO_COLUMNS`,
`BULK_PREVIEW_MISSING_REQUIRED`, `BULK_PREVIEW_NO_PRIMARY_KEY`, `BULK_PREVIEW_MISSING_PRIMARY_KEY`,
`BULK_PREVIEW_NOTHING_TO_UPDATE`, `BULK_PREVIEW_IDENTITY_CONFLICT`, `BULK_PREVIEW_IDENTITY_ALWAYS` y, desde 10.3.0,
`BULK_PREVIEW_REPEATED_TARGET` (`columns`): varias columnas del `DataFrame` van a la misma de la tabla, por el mapeo, por un
nombre repetido o por diferir solo en mayúsculas. Desde 10.6.0 la carga también lo rechaza (`BULK_REPEATED_TARGET`).
Una columna que no se sabe a cuál va sale en `BULK_PREVIEW_UNKNOWN_COLUMNS` (en la carga, `BULK_AMBIGUOUS_COLUMN`).

`matches` usa una consulta por bloque de claves (7.2.0): PostgreSQL `= ANY(CAST(:k AS tipo[]))` (con `unnest` si la
PK es compuesta), SQL Server `OPENJSON` y, con PK compuesta, `(a, b) IN ((…), …)` en MySQL, MariaDB y SQLite (en Oracle, la consulta de 7.1.0: ahí el `IN` de filas es más lento).
Con PK simple, Oracle usa desde 8.1.0 una colección `SYS.ODCINUMBERLIST` u `ODCIVARCHAR2LIST`
(`IN (SELECT column_value FROM TABLE(:keys))`) si la columna es numérica entera o decimal o de texto no Unicode.
La misma función está en `util_bbdd.bulk.preview.count_matches(engine, table, keys, pk)`.

Con `operation="update"`, `update_strategy` (7.2.0) dice qué vía tomará el UPDATE (`BulkUpdateStrategy`):

| `kind` | `reason` | Cuándo |
|---|---|---|
| `staging` | `BULK_UPDATE_STAGING_AVAILABLE` | PostgreSQL, MySQL o MariaDB con el permiso de tablas temporales (`TEMP` / `CREATE TEMPORARY TABLES`); SQL Server con `OPENJSON` (7.2.0, sin permiso que comprobar) |
| `staging` (`verified=False`) | `BULK_UPDATE_PRIVILEGE_UNVERIFIED` | No se pudo comprobar el permiso (rol activo en MySQL/MariaDB o error del catálogo): se intentará y, si falla, fila a fila |
| `row_by_row` | `BULK_UPDATE_TEMP_PRIVILEGE_MISSING` | Falta el permiso: `executemany` fila a fila, mucho más lento con volumen |
| `row_by_row` | `BULK_UPDATE_STAGING_DISABLED` | `ExecutionOptions(update_via_staging=False)` |
| `executemany` | `BULK_UPDATE_OPENJSON_UNAVAILABLE` | SQL Server con nivel de compatibilidad < 130 (sin `OPENJSON`) |
| `executemany` | `BULK_UPDATE_DIALECT_WITHOUT_STAGING` | Resto de motores (Oracle, SQLite…) |

### Qué fila corresponde a una clave (10.1.0)

El UPDATE, el DELETE y `preview` tocan solo la fila cuya clave es la pedida, aunque el valor no llegue con el tipo de la
columna:

| Clave | Columna de la PK | Fila |
|---|---|---|
| `1234` | `VARCHAR` | `1234`; no `01234` ni `1234.0` |
| `1234.0` (`float`) | `VARCHAR` | la que guarda el INSERT de ese motor: `1234` en MySQL, MariaDB, Oracle y SQL Server con `mssql-python`; `1234.0` en PostgreSQL y SQL Server con los demás drivers |
| `"abcdeXYZ"` | `VARCHAR(5)`, `CHAR(5)` | ninguna: no se recorta |
| `"ab"` | `CHAR(5)` | `ab`: los espacios de relleno no cuentan |
| `1.234` | `NUMERIC(6, 2)` | ninguna: no se redondea |
| `1.5` | `INTEGER` | ninguna |
| `1234.0`, `"01234"` | `INTEGER` | `1234` |

**Envía como texto las claves de una PK de texto.** El INSERT guarda un `float` con un texto que depende del driver, y estos no
corresponden a ninguna fila (el UPDATE y el DELETE no cambian nada y `preview` no los cuenta):

| Motor y driver | `float` sin fila |
|---|---|
| MySQL, MariaDB | Desde `1e15` y los que se escriben con exponente (`1.5e-05`) |
| SQL Server con `pymssql`; PostgreSQL con `psycopg2` | Los que se escriben con exponente (`1e16`, `1.5e-05`) |
| SQL Server con `pyodbc` | Esos y los de más de unas 13 cifras: el driver los guarda cortados |
| SQL Server con `mssql-python` | Los de más de seis cifras: el servidor los guarda redondeados |

En PostgreSQL con `psycopg` pasa lo mismo con un `Decimal` escrito con exponente (`Decimal("1E+3")`).

### Contrato de salida

- Los métodos de escritura (`bulk_insert_from_df`, `bulk_update_from_df`, `bulk_delete_from_df`) retornan `None`.
- `bulk_insert_from_chunks` retorna `int` (filas insertadas); `bulk_update_from_chunks` y `bulk_delete_from_chunks`, las filas enviadas.
- El error de un lote lleva una nota (`exc.__notes__`) con la operación, la tabla, el lote (y el chunk en `*_from_chunks`) y las filas de la entrada: `bulk UPDATE en 'items': falló el lote 1 del chunk 3 (filas 4005–4009 de la entrada, base 0)`. El tipo y el mensaje de la excepción no cambian.
- `sync_pk_sequences` retorna `list[PKSyncResult]`; errores capturados en `PKSyncResult.status="error"`, nunca propagados.
- Si una columna `datetime64[ns]` tiene nanosegundos, se truncan a microsegundos con un WARNING (9.5.0). También en
  `bulk_insert_from_chunks` (11.1.0): un solo aviso, con las columnas del primer bloque que los tenga; en paralelo, uno por bloque.
- Un booleano en una columna de un carácter se guarda como `1` o `0`, tenga nulos la columna o no. Hasta la 11.0.2, en PostgreSQL una
  columna `bool` sin nulos se guardaba como `t` o `f`.
- Un nombre con punto se busca como `esquema.tabla` y, si no existe, como una tabla con ese nombre entero (9.5.0).
- Efectos secundarios: filas modificadas en BD, fichero `.sql` opcional, entrada en CSV de auditoría.
- Auditoría y transacciones: fuera de `bulk_session` cada operación se anota al terminar, con sus datos ya confirmados. Dentro de `bulk_session` (y en `bulk_insert_from_chunks`, que abre la suya) se anota cuando un commit la confirma: al salir del bloque o, con `commit_every_n_chunks`, en el commit periódico. Si la sesión acaba en rollback no queda ninguna fila de auditoría de lo deshecho (se avisa con un WARNING), y reintentar la sesión no la duplica. Con `commit_every_n_chunks`, una operación que falla con parte de sus lotes ya confirmados no se anota; `rows_committed` da esas filas. Las operaciones con `generar_sql=True` no tocan la BD y se anotan al momento.

### Progreso y cancelación (v4.5.0)

Los seis métodos de carga aceptan `on_progress` y `cancel_token` ([contrato común](progress_autodoc.md)). Eventos de la
operación `"bulk"`, fase `"rows"`: uno al empezar (`current=0`) y uno por lote ejecutado con las filas enviadas hasta
ahora (también las apartadas por `on_error="isolate"`); `total` es `len(df)` en `*_from_df` y `None` en `*_from_chunks`;
`message` es la tabla destino. En una carga paralela, `current` suma todos los hilos. Con `generar_sql=True` no hay
eventos ni se comprueba la cancelación.

La cancelación se comprueba antes de cada lote y sale con `OperationCancelledError` **después** de deshacer la
transacción en curso:

| Modo | Qué queda en la BD tras cancelar |
|---|---|
| Una transacción (por defecto) | **Nada de la operación**: también se deshacen sus lotes ya ejecutados. En `*_from_chunks`, nada de la secuencia |
| Dentro de `bulk_session()` | Nada de la sesión, si la excepción sale del bloque (las operaciones anteriores de la sesión también se deshacen) |
| `commit_every_n_chunks` | Los lotes ya confirmados; `last_operation_rows_committed` dice desde dónde reanudar |
| Paralelo (`ParallelOptions`) | Las particiones que terminaron; cada una deshace su lote en curso (`last_parallel_result`, `rows_committed`) |

```python
from util_bbdd.progress import CancellationToken

token = CancellationToken()  # token.cancel() desde otro hilo
crud.bulk_insert_from_df(df, "ventas", generar_sql=False, on_progress=print, cancel_token=token)
```

### Errores y casos especiales

| Error | Cuándo ocurre |
|---|---|
| `ValueError` | `engine=None`, DataFrame vacío, `generar_sql=True` sin `path_sql`, no hay PKs para UPDATE/DELETE |
| `InvalidArgumentError` (`BULK_INCOMPLETE_PRIMARY_KEY`) | Desde 10.1.0: a un UPDATE o DELETE le falta alguna columna de la clave primaria (`params["columns"]`) |
| `InvalidArgumentError` (`BULK_KEY_NOT_A_NUMBER`) | Desde 10.1.0, en el DELETE de MySQL y MariaDB: hay claves que no son un número y la columna de la PK es numérica. MariaDB leería `"abc"` como `0` y borraría esa fila |
| `InvalidArgumentError` (`BULK_REPEATED_TARGET`) | Desde 10.6.0: varias columnas del `DataFrame` van a la misma de la tabla (`params["columns"]`). Deja solo una |
| `InvalidArgumentError` (`BULK_AMBIGUOUS_COLUMN`) | Desde 10.6.0: una columna del `DataFrame` coincide con varias de la tabla que solo difieren en mayúsculas (`params["candidates"]`). Ponle el nombre exacto |
| `SQLAlchemyError` | Error al reflejar la tabla, timeout de BD, violación de constraint |
| `AuditError` / `OSError` | Solo con `audit.strict=True`: no se pudo escribir el CSV de auditoría. Con el valor por defecto (`False`) no se lanza |
| `ParallelLoadError` | Con `parallel`: falló alguna partición de una carga paralela; las demás quedan confirmadas. `exc.result` es el `ParallelLoadResult` |
| `OperationCancelledError` | Desde 4.5.0: se canceló `cancel_token` antes de empezar o entre lotes (`phase="rows"`). Qué queda en la BD: [Progreso y cancelación](#progreso-y-cancelacion-v450). En una carga paralela tiene prioridad sobre `ParallelLoadError` y el resultado sigue en `last_parallel_result` |
| `RuntimeError` | `bulk_insert_from_chunks`, `bulk_update_from_chunks` o `bulk_delete_from_chunks` dentro de un `bulk_session` abierto: gestionan su propia transacción (dentro de la sesión, usar `*_from_df` por chunk). Desde 10.6.0, también una `bulk_session()` dentro de otra: antes, lo que venía después de la interior se guardaba aunque la exterior fallara |
| `DatabaseOperationError` (`BULK_SESSION_TRANSACTION_LOST`) | Desde 11.2.6: un error anterior deshizo la transacción de `bulk_session()`, tu código lo capturó y la sesión sigue o termina. Lo cargado antes se perdió, así que no se confirma nada más: repite la sesión entera. En PostgreSQL pasa con cualquier error de la base de datos; en MySQL y MariaDB, con interbloqueos (1213), filas cambiadas por otra transacción (1020) y, con `innodb_rollback_on_timeout`, la espera de un bloqueo agotada (1205); en SQL Server, con textos que no son una fecha o un número (241, 245, 8114), interbloqueos y `XACT_ABORT ON`. En SQL Server con `pyodbc` y `mssql-python` se detecta desde la versión 2016. Para apartar filas malas sin perder la sesión, usa `on_error="isolate"` |

**Claves del DELETE (10.6.0).** Se convierten como las del INSERT: un `UUID`, o su texto, encuentra la fila guardada en
`BINARY(16)`, `RAW(16)` o texto. Antes, MySQL y MariaDB borraban 0 filas sin error.

**Aislamiento de filas (`on_error="isolate"`), límites:**

- Se aíslan `IntegrityError` y `DataError` y, desde 9.5.0, los errores de fila que el driver da con otra clase: 1292 (fecha o número incorrecto), 3819 y 4025 (`CHECK`) en MySQL/MariaDB; 220 y 8115 (desbordamiento) y 2628 (texto demasiado largo; 8152 en bases con nivel de compatibilidad menor que 150) en SQL Server. Un error estructural (columna inexistente, permisos, sintaxis) se propaga: aislarlo rechazaría todas las filas.
- El texto demasiado largo en SQL Server se aísla con los tres drivers: con pymssql, con pyodbc (también con `fast_executemany`, que lo rechaza en el cliente) y con `mssql-python` 1.19 o posterior; las versiones anteriores no dan el número del error y la operación falla como sin aislamiento. PK duplicada y FK sí se aíslan en los 6 motores.
- **Oracle con oracledb** aísla con `batcherrors`: un envío por lote, sin bisección; el driver aplica las filas buenas y devuelve las erróneas con su posición. Así se aíslan también el valor demasiado largo (ORA-12899), NOT NULL (ORA-01400) y la precisión (ORA-01438). La columna `error` del CSV es `DatabaseError: ORA-xxxxx: …`. Excepción: en un UPDATE con alguna columna LOB (`Text`, `LargeBinary`, `JSON`, CLOB/BLOB) o `String` de más de 4000 caracteres (`VARCHAR2` largo con `MAX_STRING_SIZE=EXTENDED`) se usa la bisección, porque oracledb en modo thin (comprobado en 4.0.1, 4.0.2 y 26.0.1) da ORA-03106 con `batcherrors`, un bind LOB de más de 8000 caracteres y una fila mala (el INSERT no falla); ahí el demasiado largo sigue sin aislarse. Si `max_rejects` se supera dentro de un lote, se reenvía sin `batcherrors` y llega el error real del driver. Un lote de una sola fila (una tabla de una fila o el último lote de una carga, como 5 001 filas en lotes de 5 000) también se aísla desde 4.4.0; antes SQLAlchemy lo enviaba con `execute`, sin `batcherrors`, y la fila errónea (p. ej. la PK duplicada, ORA-00001) hacía fallar la operación.
- Si casi todas las filas fallan (p. ej. recargar datos ya cargados), la bisección acaba enviando fila a fila: usar `max_rejects`.
- La auditoría registra las filas aplicadas (enviadas − rechazadas).
- Los rechazos se escriben al detectarse: si después la operación o la sesión se deshacen por otra causa, el CSV los conserva.
- Si no se puede escribir el CSV de rechazos (p. ej. abierto en Excel), la operación falla con `OSError` y la nota «bulk: no se pudo escribir el CSV de rechazos»: no se pierde ningún rechazo en silencio. El detalle por fila va al log en DEBUG; el resumen de la operación, en WARNING.
- Con la misma PK repetida en un lote, aislar puede cambiar cuál de las filas se aplica.
- En SQLite (pysqlite), si la transacción aún no ha empezado se emite `BEGIN` antes del primer SAVEPOINT; si no, el `RELEASE` del SAVEPOINT confirmaba el lote fuera de la sesión.
- SQLite con `sqlite3` en `autocommit=True` (`connect_args={"autocommit": True}`): `ValueError` antes de enviar nada, porque no hay transacción que proteja los SAVEPOINT (las filas no se confirmaban y la BD quedaba bloqueada). El modo `isolation_level="AUTOCOMMIT"` de SQLAlchemy funciona.
- SQL Server, texto que no se puede convertir a fecha o número (241, 245 y 8114): el servidor deshace la transacción entera y no se puede aislar la fila; la operación falla. `BulkCrud.preview` los cuenta antes en `unconvertible`.
- SQL Server con `pyodbc`: un número que no cabe en una columna `DECIMAL`, `NUMERIC` o `MONEY` se aparta desde 11.2.6. Se detecta antes de enviarlo, porque el error del servidor (8023) deshace la transacción entera.
- SQL Server con `XACT_ABORT ON`: el primer error de datos deshace la transacción entera y no se puede aislar; llega ese error (`IntegrityError`/`DataError`) con una nota que lo explica, y no se aplica nada. Sin filas malas la carga funciona.
- El CSV de rechazos se escribe con el mismo lock por ruta que la auditoría (entre hilos de un proceso, no entre procesos). Si ya existe con otra cabecera, se aparta como `<nombre>.invalid-<fecha>.csv` con un WARNING y se empieza uno nuevo.

**Estrategias INSERT por motor** (cuando `insert_resolver=None`):

| Motor / driver | Estrategia |
|---|---|
| `postgresql` + `psycopg` (psycopg3) | `COPY ... FROM STDIN` — vía más rápida de PostgreSQL |
| `postgresql` + `psycopg2` | `psycopg2.extras.execute_values` — un único `INSERT ... VALUES` multi-fila por chunk |
| `mysql` / `mariadb` + `pymysql` | `executemany` del driver sin procesadores de tipo (PyMySQL lo envía como `INSERT ... VALUES` multi-fila) |
| `mysql` / `mariadb` + `mariadbconnector` | `executemany` del driver (envío masivo) si cada columna del lote tiene un único tipo Python (sin contar `None`); si no, `INSERT ... VALUES` multi-fila |
| `mysql` / `mariadb` + otro driver | `INSERT ... VALUES` multi-fila sub-loteado en grupos de 1000 filas |
| `oracle`, `mssql`, `sqlite`, `hsqldb` | `executemany` estándar de SQLAlchemy |

## 3. Componentes y Clases

| Clase | Responsabilidad |
|---|---|
| `BulkCrud` | Fachada pública para operaciones bulk; gestiona normalización, lotes y auditoría |
| `BatchStatementExecutor` | Ejecuta sentencias SQL por lotes sobre una conexión SQLAlchemy |
| `Isolator` / `RejectsWriter` (`bulk/_support/rejects.py`, internos) | SAVEPOINT por lote y bisección de `on_error="isolate"`; escritura del CSV de rechazos |
| `InsertStrategyResolver` | Selecciona la estrategia INSERT óptima según motor y driver |

## 4. Dependencias y Requisitos

| Dependencia | Propósito | Requerida | Comportamiento sin ella |
|---|---|---|---|
| `pandas` | DataFrame como fuente de datos | Sí | Sin pandas no hay datos para insertar |
| `sqlalchemy` | Reflexión de tabla, ejecución de sentencias | Sí | Módulo no funciona sin SQLAlchemy |

Cada llamada a `bulk_{insert,update,delete}_from_{df,chunks}` registra su duración total en nivel `INFO` en el logger
`util_bbdd.bulk.crud` (`⏱️  Tiempo ejecución de bulk_insert_from_df: 00:00:01.234`, con `(con error)` si lanzó una
excepción). Es el mismo logger que el resto de mensajes de `BulkCrud`; subirlo a `WARNING` silencia ambos y deja
avisos y errores:

```python
logging.getLogger("util_bbdd.bulk.crud").setLevel(logging.WARNING)
```

Ese tiempo cubre la llamada completa (reflexión de la tabla y reparto en paralelo incluidos) y es independiente de
`tiempo_seg` del CSV de auditoría, que mide solo la ejecución o la generación del SQL.

## 5. Ejemplos Relacionados

- [Ejemplo: Bulk Insert desde CSV con Auditoría](../examples/bulk_insert_csv.md) — Carga un CSV con `BulkCrud`, auditoría incluida
- [Ejemplo: Carga Paralela de Millones de Filas](../examples/parallel_bulk_insert.md) — Uso de `bulk_insert_from_chunks` con particionado
- [Ejemplo: Benchmark — Impacto de commit_every_n_chunks](../examples/benchmark_commit_cadence.md) — Ajuste de cadencia de commit para alto volumen
