# Orquestador de Volcado (DumpOrchestrator)

Orquesta la copia completa de datos entre esquemas en 7 fases automáticas: introspección → análisis FK → desactivación de constraints → limpieza → carga → rehabilitación → informe Excel.

## 1. Arquitectura y Diseño

```mermaid
flowchart TD
    A[DumpOrchestrator.run] --> B[Fase 1: Introspección]
    B --> C[Fase 2: Análisis topológico FK]
    C --> D[Fase 3: Desactivar constraints]
    D --> E{truncate_target?}
    E -- Sí --> F[Fase 4: Limpiar destino]
    E -- No --> G
    F --> G[Fase 5: Carga best-effort]
    G --> H[Fase 6: Rehabilitar constraints]
    H --> J{sync_pk_sequences?}
    J -- Sí --> K[Fase 6a: Sincronizar PKs]
    J -- No --> I
    K --> I[Fase 7: Generar informe Excel]
    I --> Z[DumpResult]
```

## 2. Modelo de Datos / Contratos

### API pública

#### Clase `DumpOrchestrator`

| Método | Firma simplificada | Descripción | Retorna |
|---|---|---|---|
| `DumpOrchestrator` | `(config: DumpConfig)` | Crea los `Inspector` de origen y destino (SQLAlchemy abre una conexión a cada uno) y emite los avisos de configuración | `DumpOrchestrator` |
| `run` | `(*, on_progress=None, cancel_token=None)` | Ejecuta las 7 fases y retorna resultado completo; progreso y cancelación desde 4.4.0 (ver abajo) | `DumpResult` |
| `plan` | `()` | Vista previa sin escribir en el destino (4.4.0): orden de carga, ciclos, tablas sin destino, columnas por tabla y avisos | `DumpPlan` |
| `restore_constraints` (función de `util_bbdd.dump`) | `(engine, journal, *, check_database=True)` | Reactiva lo que dejó desactivado un volcado interrumpido, a partir de su diario (4.4.0; ver abajo) | `list[ConstraintResult]` |

#### Dataclass `DumpConfig` (parámetros principales)

| Parámetro | Tipo | Default | Descripción |
|---|---|---|---|
| `source_engine` | `Engine` | — | Engine de origen (lectura) |
| `target_engine` | `Engine` | — | Engine de destino (escritura) |
| `source_schema` / `target_schema` | `str \| None` | `None` | Schema a volcar; `None` usa default del engine |
| `tables` | `list[str] \| None` | `None` | Tablas a volcar; `None` = todas las del origen. Admite vistas. Desde 10.1.0, si alguna no está en el origen, `DumpError` antes de tocar el destino, y las repetidas cuentan una vez |
| `table_filter` | `TableFilter \| None` | `None` | Tablas a volcar por patrones *glob* (`TableFilter.from_patterns` de `util_bbdd.metadata`, 5.9.0); incompatible con `tables`; sin ninguna tabla que case, `plan()`/`run()` lanzan `DumpError` |
| `locale` | `"es" \| "en"` | `"es"` | Idioma del informe Excel (5.10.0): nombres de hoja, cabeceras y textos fijos. Ver [Idioma de los resultados](../guides/output_language.md) |
| `chunk_size` | `int` | `5000` | Filas por chunk de lectura del origen; también el lote de escritura salvo lo que diga `write_batch_size` |
| `write_batch_size` | `int \| None` | `None` | Filas por lote de escritura. `None`: 20 000 con destino PostgreSQL (`COPY`; −31 % a 3,5M filas) y `chunk_size` en el resto (en SQL Server los lotes grandes son más lentos); con `commit_every_n_chunks`, siempre `chunk_size`. Un entero fija el lote en todos los motores |
| `output_dir` | `str \| Path` | `Path()` | Directorio donde guardar el informe Excel; se guarda como `Path` (desde v1.1.0 también `str`). Las tres rutas se leen siempre como `Path`, también para mypy, y se validan al reasignarlas (un tipo que no es ruta da `ValueError` en el acto) |
| `truncate_target` | `bool` | `False` | `False` (default desde 5.0.0; hasta 4.x era `True`, ver [Migración a la API 5.0](../guides/api_5_0_migration.md)) = modo append, no se borra nada del destino. `True` = vaciar destino antes de cargar: `TRUNCATE TABLE`; en PostgreSQL, un único `TRUNCATE` con todas las tablas del volcado (tabla a tabla si falla); `DELETE FROM` en SQLite (no tiene `TRUNCATE`) y en las tablas de SQL Server referenciadas por FK. Desde 9.6.0, una tabla que no se puede vaciar y tiene filas queda en `error` y no se carga; las demás siguen. Desde 10.1.0, tampoco se vacía ni se carga si el `DELETE` cambiaría filas de una tabla que no se vuelca (ver [Tablas que no se vuelcan](#tablas-que-no-se-vuelcan-1010)) |
| `collect_row_counts` | `bool` | `True` | `COUNT(*)` en origen y destino por tabla para la volumetría del informe; `False` los omite (`-1`, «—» en el Excel). Desde 9.1.0 los dos recuentos de cada tabla van a la vez, con una conexión de cada engine (uno tras otro si es el mismo engine o SQLite) |
| `max_chunk_bytes` | `int \| None` | `None` | 9.1.0. Tope aproximado de bytes por lote de lectura. Con LOB grandes, cada tabla se lee en lotes de `max_chunk_bytes // bytes por fila` filas (estimados con una muestra de 32 filas), como mucho `chunk_size`. Reduce la memoria pico (BLOB de 4 KB–1 MB, 16 MB: −33 % hacia MariaDB, −36 % hacia PostgreSQL) y evita paquetes demasiado grandes hacia MySQL/MariaDB; con él, el aviso de `max_allowed_packet` no se emite |
| `server_side_copy` | `"off" \| "auto"` | `"off"` | 9.1.0. Con `"auto"`, el mismo motor en origen y destino (PostgreSQL, MySQL/MariaDB, SQL Server, Oracle) y `on_error="raise"`: cada tabla se copia dentro del servidor con un `INSERT … SELECT`, sin pasar las filas por Python, si se demuestra que los dos lados son el mismo servidor (9.6.0: una marca que deja el origen y tiene que ver el destino; en Oracle, la identidad de la base y su SCN) y la conexión del destino puede leer la tabla del origen (sonda `WHERE 1=0`). `TableDumpResult.server_copy` dice si se aplicó o por qué no. Si la sonda o el `INSERT` fallan, se deshace y la tabla va por la vía normal. Diferencias: los valores los convierte el motor (un `NaN` sigue siendo `NaN`), la tabla no tiene registro en la auditoría de `bulk` y el progreso da una actualización por tabla. Identidad: `OVERRIDING SYSTEM VALUE` en PostgreSQL, `SET IDENTITY_INSERT` en SQL Server; una identidad `ALWAYS` de Oracle va por la vía normal |
| `type_check` | `"warn" \| "strict" \| "off"` | `"warn"` | 9.1.0. Comprobación de tipos columna a columna en `plan()`: avisos `TYPE_NARROWING`, `TYPE_LOB_TO_VARCHAR`, `TYPE_TZ_LOSS`, `TYPE_UNSUPPORTED_SOURCE` y `ORACLE_EMPTY_STRING`. Con `"strict"`, `run()` lanza `DumpError` (`DUMP_TYPE_CHECK_FAILED`) antes de escribir si hay alguno. No cambian la huella del plan |
| `profile_data` | `bool` | `False` | 9.1.0. Con `type_check`, mide el texto más largo de cada columna con `TYPE_NARROWING` (`MAX(LENGTH)`, una consulta por columna) y quita el aviso si los datos caben |
| `timezone_policy` | `"naive" \| "utc" \| "offset_text"` | `"naive"` | 9.1.0. Fechas con zona del origen. `"naive"`: la hora local sin zona; hacia una columna de texto se conserva el desplazamiento (9.6.0). `"utc"`: el instante en UTC (con zona si el destino la tiene; Oracle se lee con `SYS_EXTRACT_UTC`). `"offset_text"`: texto ISO 8601 con el desplazamiento, para destinos de texto |
| `empty_string_policy` | `"null" \| "space" \| "error"` | `"null"` | 9.1.0. Cadenas vacías hacia Oracle, que las guarda como `NULL`. `"space"`: se escribe `' '`; `"error"`: `DumpError` (`DUMP_EMPTY_STRING_TO_ORACLE`) |
| `nan_policy` | `"null" \| "error" \| "keep"` | `"null"` | 9.1.0. `NaN` de columnas numéricas y, desde 9.6.0, infinitos hacia MySQL/MariaDB y SQL Server, que no los admiten. `"null"`: se guarda `NULL` (los infinitos, con un WARNING y cuántos son); `"error"`: la tabla queda en `error` (`DUMP_NAN_VALUE`, `DUMP_INFINITY_VALUE`); `"keep"`: se escribe tal cual (destinos con `NaN` en `float`: PostgreSQL, Oracle `BINARY_DOUBLE`) |
| `zero_date_policy` | `"error" \| "null"` | `"error"` | 9.1.0. Fechas cero (`0000-00-00`) de MySQL/MariaDB. `"error"`: como antes (el destino las rechaza); `"null"`: se escriben como `NULL` |
| `unsupported_columns` | `"error" \| "skip" \| "as_text"` | `"error"` | 9.1.0. Columnas del origen de un tipo que SQLAlchemy no reconoce y el volcado no sabe leer (p. ej. `SDO_GEOMETRY`). `"skip"`: no se copian; `"as_text"`: se leen como texto (`TO_CHAR`, `CAST … AS NVARCHAR(MAX)`…) |
| `bfile_mode` | `"path" \| "content" \| "skip"` | `"path"` | 9.1.0. Columnas `BFILE` de Oracle. `"path"`: `DIRECTORIO/fichero` como texto (el tipo que da `MigrationPlanner`); `"content"`: los bytes del fichero (el directorio tiene que existir y ser legible; si no, `DumpError` `DUMP_BFILE_READ_FAILED`); `"skip"`: no se copian. Antes la tabla fallaba |
| `row_count_mode` | `"exact" \| "estimate"` | `"exact"` | 9.1.0. Con `"estimate"`, `source_rows` (total del progreso y cota de `parallel_pk_ranges="auto"`) sale de las estadísticas del catálogo con [`estimate_row_counts`](metadata_autodoc.md#estimate_row_counts), sin `COUNT(*)`; una tabla sin estadísticas se cuenta. El destino se cuenta siempre: las filas cargadas son exactas |
| `read_consistency` | `"off" \| "snapshot"` | `"off"` | 9.10.0. Con `"snapshot"`, todas las tablas se leen en el mismo instante del origen, o el volcado falla antes de tocar el destino. Ver [Lectura consistente](#lectura-consistente-del-origen-9100) |
| `commit_every_n_chunks` | `int \| None` | `None` | Confirma cada N lotes en lugar de una transacción por tabla (acota el undo/redo log) |
| `sync_pk_sequences` | `bool` | `True` | Resincronizar contadores PK tras la carga. Solo avanzan, salvo con `truncate_target=True` (9.5.0) |
| `manage_indexes` | `bool \| "secondary" \| "all"` | `False` | Deshabilitar/reconstruir índices secundarios no únicos; misma estrategia que `BulkCrud.maintenance_scope(disable_indexes=...)` (desde v3.2.0 también MySQL/MariaDB: InnoDB `DROP`→`ADD INDEX` sin los que necesita una FK, MyISAM/Aria `DISABLE KEYS`). Medido a 3,5M filas con 2 índices secundarios: Oracle −14 %, SQL Server −8 %, PostgreSQL sin ganancia; compensa más con muchos índices. `"all"` (v3.3.0): también índices únicos y PK/UNIQUE con sus FK entrantes, sin control de duplicados durante la carga (solo para datos validados); exige `truncate_target=True` y no admite `on_error="isolate"`; un único que no se reconstruye queda `"failed"` con sus claves duplicadas en `error_msg` |
| `validate_fks_after` | `bool` | `True` | MariaDB/MySQL (v3.3.0; por defecto desde v3.4.0, `False` vuelve a la fila única `"unverified"`): tras reactivar `FOREIGN_KEY_CHECKS`, un `NOT EXISTS` por FK de las tablas volcadas; `constraint_results` con `"enabled"`/`"failed"` por FK en vez de `"unverified"`. Coste medido: ~1 % de la carga (1M filas, 2 FK). En el resto de motores la validación ya se hace al reactivar |
| `max_parallel_tables` | `int` | `1` | Tablas en paralelo dentro del mismo nivel FK. Se recorta a lo que admita el pool. Si `source_engine` y `target_engine` comparten pool, cada tabla usa dos conexiones, así que cabe la mitad (10.8.0) |
| `parallel_pk_ranges` | `int \| "auto"` | `1` | Rangos de PK para particionar tablas grandes (PK de una columna entera). Con `"auto"` (v3.0.0) los decide `ParallelPlanner` por tabla con las filas del origen (el `COUNT(*)` de `collect_row_counts`; con `collect_row_counts=False`, la cota `MAX(pk) − MIN(pk) + 1`, que sobrestima si la PK tiene huecos): hoy solo particiona con destino SQL Server y tablas desde 3,5M filas (4 rangos, o los que quepan en el pool); el motivo de cada tabla va al log (INFO). Medido con 4 rangos a 3,5M filas frente a la carga secuencial: SQL Server −37 % (recomendado); PostgreSQL −9 % y Oracle −2 %; MySQL/MariaDB casi el doble de tiempo (no recomendado, WARNING); SQLite se fuerza a 1. Necesita un pool con capacidad ≥ rangos × `max_parallel_tables`, o el doble si origen y destino lo comparten |
| `bulk_audit_path` | `str \| Path \| None` | `None` | CSV de auditoría de los inserts en destino (desde v1.1.0 también `str`); `None` = sin auditoría |
| `bulk_audit_strict` | `bool` | `False` | Se pasa como `AuditOptions.strict` a cada `BulkCrud` y `ParallelBulkLoader`. `False`: un fallo al escribir el CSV no interrumpe la carga y se cuenta en `audit_summary.audit_failures`. `True`: el fallo deshace la carga de esa tabla (o partición) y queda como error de la tabla |
| `on_error` | `"raise" \| "isolate"` | `"raise"` | Como en [`BulkCrud`](bulk_crud.md): con `"isolate"` las filas que el destino no admite (PK duplicada, NOT NULL, valor demasiado largo o fuera de precisión) se apartan a `rejects_csv_path` y el resto de la tabla se copia; la tabla queda `success` con `rows_rejected`. Durante la carga las constraints del destino están desactivadas: FK y CHECK no fallan aquí (una fila huérfana se copia y falla al rehabilitar la constraint). En SQL Server el valor demasiado largo no se aísla. La `fila` del CSV es la posición en la lectura del origen (`SELECT` sin `ORDER BY`, no se repite entre volcados); con `parallel_pk_ranges`, la del rango, que va en `particion` |
| `rejects_csv_path` | `str \| Path \| None` | `None` | CSV de rechazos común a todas las tablas (desde v1.1.0 también `str`); obligatorio con `on_error="isolate"` |
| `max_rejects` | `int \| None` | `None` | Filas que cada tabla (o cada rango) puede rechazar; la siguiente deja esa tabla en `error` y el volcado sigue |
| `audit_sink` | `AuditSink \| None` | `None` | Destino de eventos de [auditoría](audit.md); el identificador sale en `DumpResult.audit_run_id`. El evento `table` de cada tabla llega al terminar su carga (4.4.0; antes, todos al final); los de tablas sin destino, constraints, índices y contadores PK y el `run` de cierre, al terminar el volcado. Si el de una tabla no se puede escribir, se reintenta al final |

#### Dataclass `TableDumpResult` (campos de 9.6.0)

| Atributo | Tipo | Descripción |
|---|---|---|
| `row_difference` | `int \| None` (propiedad) | Filas de más (positivo) o de menos (negativo) en el destino: las que hay menos las que había, las del origen y las apartadas. Distinto de `0` no es un error (otra aplicación pudo escribir durante el volcado), pero conviene mirarlo. `None` si la tabla no terminó en `success`, sin recuentos o con `row_count_mode="estimate"` |
| `server_copy` | `ServerCopyStatus \| None` | Con `server_side_copy="auto"`: `applied`, `different_engine`, `different_server` (no se sabe que sea el mismo servidor; desde 11.1.0, tampoco si no se pudo leer en qué base está el origen), `isolate` (`on_error="isolate"`), `value_conversion` (hay valores que convertir) `rejected_by_engine` o `consistent_read` (9.10.0: `read_consistency="snapshot"`) |
| `source_rows_estimated` | `bool` | `source_rows` sale de las estadísticas |

`DumpResult.row_differences` reúne las tablas que no cuadran: `{tabla: diferencia}`.

#### Dataclass `DumpResult`

| Atributo | Tipo | Descripción |
|---|---|---|
| `table_results` | `list[TableDumpResult]` | Resultado por tabla (incluye faltantes) |
| `constraint_results` | `list[ConstraintResult]` | Resultado de rehabilitación de constraints |
| `load_order` | `list[str]` | Orden topológico aplicado |
| `cycles_detected` | `list[list[str]]` | Grupos de tablas con FK circular |
| `report` | `Path` | Ruta del fichero Excel generado |
| `audit_summary` | `DumpAuditSummary \| None` | Métricas de auditoría del volcado leídas del CSV (`total_operaciones`, `total_filas`, tiempos, tablas) y contadores del propio volcado: `audit_failures` (registros que no se pudieron escribir), `audited_rows` (filas que este volcado escribió en el CSV), `unaudited_committed_rows` (filas confirmadas por commits periódicos que no constan en el CSV) y `audit_uncommitted_records` (con `bulk_audit_strict`, registros escritos antes de un commit que falló). `None` si no hay `bulk_audit_path` o si el CSV no tiene entradas del volcado y no hubo incidencias |
| `pk_sync_results` | `list[PKSyncResult] \| None` | Resultado sincronización PK; `None` si desactivado |
| `index_results` | `list[IndexActionResult] \| None` | Resultado gestión índices; `None` si desactivado. Si se pierde la conexión al reconstruirlos, los que faltan salen como `failed`, con su DDL si se borraron (10.8.0) |
| `audit_run_id` | `str \| None` | Identificador de la ejecución en los eventos de `audit_sink` |
| `constraint_reactivation_error` | `str \| None` | Mensaje de error si falló la reactivación general de constraints en el destino (fallo no recuperable en `ConstraintManager.enable_all()`). Distinto de `constraint_results` (fallos por-tabla/constraint). Si presente, aparece en la hoja «Errores de Reactivación» del informe Excel (con fondo rojo) y el evento `run` de `audit_sink` es `failed` con el atributo `constraint_reactivation_failed=True`. `None` si la reactivación fue exitosa. Desde 4.4.0 lleva la primera línea saneada del error, como los `error_msg` por tabla y constraint (ver abajo); el `error_msg` de los índices (`IndexActionResult`, de `bulk`) sigue con el texto completo, y con `manage_indexes="all"` lista las claves duplicadas: revisa el informe antes de compartirlo fuera del equipo |
| `constraints_journal` | `Path \| None` | Ruta del diario de constraints si sigue en `output_dir` al terminar (4.4.0): alguna constraint no se pudo reactivar (SQL Server, PostgreSQL u Oracle) o, desde 11.1.0, PostgreSQL no dejó leer las FK para validarlas. `None` si todo se reactivó o el destino no lleva diario |
| `consistent_read` | `"shared" \| "single" \| None` | 9.10.0. Cómo se leyó el origen con `read_consistency="snapshot"`: varias conexiones con la misma foto o una sola. `None` con `"off"`. También sale bajo las tablas de la hoja «Auditoría Tablas» |
| `rows_rejected` | `int` (propiedad) | Con `on_error="isolate"`: filas apartadas al CSV de rechazos en todo el volcado (suma de `TableDumpResult.rows_rejected`, que también sale en la columna «Filas Rechazadas» de la hoja «Auditoría Tablas»). En una tabla con estado `error` (p. ej. `max_rejects` superado) no se copió nada, aunque cuente los rechazos que llegó a escribir |

`total_filas` sale del CSV filtrado por la hora de inicio, así que incluye lo que otros procesos escriban en el mismo
fichero durante el volcado; `audited_rows` cuenta solo lo de este volcado. Si no coinciden se registra un WARNING con
las dos cifras.

#### Vista previa: `DumpOrchestrator.plan()` → `DumpPlan` (4.4.0)

`plan()` lee lo mismo que el análisis de `run()` (tablas de origen y destino y FK del origen, con el mismo orden
topológico) y las columnas de las tablas con destino. No desactiva constraints, no limpia ni carga, no cuenta filas y no
escribe informe ni auditoría. `plan().load_order` es el `DumpResult.load_order` que daría `run()` con el mismo catálogo.
Si falla la introspección lanza `DumpError`.

| Campo | Tipo | Descripción |
|---|---|---|
| `load_order` | `list[str]` | Orden de carga (también las tablas sin destino, como `DumpResult.load_order`) |
| `cycles` | `list[list[str]]` | Grupos de tablas con FK circular |
| `missing_target` | `list[str]` | Tablas del origen que no existen en el destino |
| `tables` | `tuple[DumpPlanTable, ...]` | Por tabla, en el orden de carga: `table_name`, `target_table` (nombre en el destino o `None`), `load_order_position` (`-1` sin destino), `in_cycle`, `skipped_columns`, `required_target_columns` (del destino, sin nulos ni valor por defecto y que el origen no tiene) `outside_references` (tablas que no se vuelcan y a las que apunta por FK; con su schema si es otro, 10.8.0) y `columns` (10.8.0: parejas `(origen, destino)` de las columnas que se copian; entran en la huella desde 11.0.0) |
| `warnings` | `tuple[DumpPlanWarning, ...]` | `code`, `message` (en español), `table` (`None` si es general), `key` y `params` (10.0.0). `localized(locale)` da el texto en `"es"` o `"en"` |
| `constraints_managed` | `bool` | `True` si `run()` desactiva las constraints del destino durante la carga. En SQLite es siempre `True`, pero solo actúa si el Engine las comprueba |

Códigos de `DumpPlanWarning.code` (`DumpWarningCode`): `MISSING_TARGET`, `NO_COMMON_COLUMNS`, `SKIPPED_COLUMNS`,
`REQUIRED_TARGET_COLUMNS` (la carga de la tabla fallará), `GENERATED_TARGET_COLUMNS` (9.1.0: columnas que calcula el
motor en el destino, calculadas o `rowversion`; no se copian), `OUTSIDE_REFERENCES`, `FK_CYCLE`,
`CONSTRAINTS_NOT_MANAGED`, `SQLITE_SOURCE` y, con `type_check` (9.1.0), `TYPE_NARROWING`, `TYPE_LOB_TO_VARCHAR`,
`TYPE_TZ_LOSS`, `TYPE_UNSUPPORTED_SOURCE` y `ORACLE_EMPTY_STRING`. `TRUNCATE_OUTSIDE_CHILDREN` (9.6.0): con
`truncate_target`, una tabla que se vacía tiene hijas por FK que no se vuelcan; en MariaDB/MySQL (y en SQLite, si el Engine no comprueba las FK) quedan
huérfanas y en los demás motores la tabla puede quedar sin vaciar ni cargar. `TRUNCATE_CHILDREN_UNKNOWN` (11.1.0): en
MariaDB/MySQL, el usuario no ve todas las tablas de la base de destino y el aviso anterior puede faltar; las hijas de otras
bases que no ve no se avisan. Con `read_consistency="snapshot"` (9.10.0),
`CONSISTENT_READ_SERIALIZED` (se pidió paralelo y este origen se lee tabla a tabla) y `CONSISTENT_READ_NON_TRANSACTIONAL`
(tabla de MySQL/MariaDB que no es InnoDB: queda fuera de la foto). Ninguno cambia la huella del plan.

#### Tablas que no se vuelcan (10.1.0)

Con `truncate_target=True`, SQL Server, Oracle y SQLite vacían con `DELETE` las tablas que otra referencia por FK. Si esa FK es
`ON DELETE CASCADE`, `SET NULL` o `SET DEFAULT`, el `DELETE` cambia también las filas de la hija. Cuando la hija tiene filas y
no está en el volcado, o está pero no se pudo vaciar, la tabla queda en `error`, sin vaciar ni cargar, y `error_msg` la nombra.
Hasta 10.0.2 esas filas se borraban o se modificaban sin aviso.

- Solución: incluir la hija en el volcado.
- Una hija vacía, una FK desactivada o una FK de la tabla a sí misma no lo impiden.
- Si el motor rechaza el `TRUNCATE` por una FK y el usuario no ve ninguna hija, la tabla tampoco se vacía. Si el usuario ve
  unas hijas y otras no, solo se protegen las que ve: usa un usuario con acceso al catálogo de todos los schemas.
- En SQL Server, Oracle y SQLite las tablas se vacían con las hijas primero según las FK del destino, aunque el origen no las tenga.
- En SQLite, si las tablas de un ciclo no se pueden vaciar a la vez, se intenta una a una. La que cambiaría filas de otra del ciclo que sigue
  sin vaciar queda en `error`, sin tocar.
- En SQLite, una hija que no se vuelca y apunta a filas de la tabla impide vaciarla con cualquier regla, también sin `ON DELETE` o con la clave aplazada (`DEFERRABLE`).

#### Destino SQLite (11.0.0)

Si el Engine del destino comprueba las claves foráneas (`PRAGMA foreign_keys`), el volcado las gestiona como en MariaDB:

1. **Vaciado** (`truncate_target=True`): con las claves activas, así que las tablas que no se vuelcan quedan protegidas. Las que
   forman un ciclo, o se referencian a sí mismas, se vacían a la vez en una transacción.
2. **Carga**: con las claves apagadas. Un ciclo o una autorreferencia se cargan en cualquier orden.
3. **Final**: se encienden en cada conexión al devolverla al pool, también si la carga falla o se cancela, y se buscan filas
   huérfanas con `PRAGMA foreign_key_check`. `constraint_results` lleva un resultado por FK (`FOREIGN KEY (columna)`): `enabled`,
   `failed` si hay huérfanas, que se han cargado igualmente, o `unverified` si SQLite no puede comprobarla.

Si el Engine no las comprueba, el volcado no toca nada y `constraint_results` queda vacío. Mientras dura el volcado, otro hilo que
use el mismo Engine también tiene las claves apagadas, y una conexión que sacó entonces las conserva así hasta que la devuelve. En MariaDB y
MySQL hay el mismo límite. Tampoco las gestiona si SQLite no deja apagarlas, como en un Engine propio con `autocommit=False`: avisa en el log y
una autorreferencia puede fallar según el orden de las filas.

#### Lectura consistente del origen (9.10.0)

```python
config = DumpConfig(
    source_engine=source,
    target_engine=target,
    truncate_target=True,
    read_consistency="snapshot",
)
result = DumpOrchestrator(config).run()
print(result.consistent_read)  # "shared" o "single"
```

| Origen | Modo | Paralelo | Requisitos |
|---|---|---|---|
| PostgreSQL | `shared` | Sí | Dos conexiones o más en el pool (tres si el destino usa el mismo engine) |
| MySQL, MariaDB | `single` | No | Tablas InnoDB |
| SQL Server | `single` | No | `ALLOW_SNAPSHOT_ISOLATION ON` en la base de origen; la librería no la activa |
| Oracle | `single` | No | No vale el usuario `SYS` |
| SQLite | `single` | No | Base en fichero, distinta de la del destino |

- La foto se toma antes de vaciar el destino y se cierra al terminar la carga, también con error o cancelación.
- En modo `single` no se aplican `max_parallel_tables` ni `parallel_pk_ranges`. En ningún modo se usa `server_side_copy`.
- Si se pierde la conexión que guarda la foto, las tablas que faltan quedan en `error`: no se leen de otro momento.
- El origen mantiene una transacción abierta mientras dura la carga. Diseño y coste medido:
  [ADR-007](../adr/ADR-007-lectura-consistente-volcado.md).

**Proyección en el origen (9.1.0).** Sin opciones, el volcado lee con una expresión SQL los tipos que el driver no
entrega en un formato que el destino acepte: `money` de PostgreSQL (`::numeric`), `BIT(n)` de MySQL/MariaDB (texto de
bits; desde 9.3.0 también `BIT(1)`), `INTERVAL YEAR TO MONTH` de Oracle (`'1 years 2 months'`), `XMLTYPE` de Oracle
(`XMLSERIALIZE`) y `sql_variant` de SQL Server (texto según el tipo de cada valor, sin perder precisión desde 9.6.0).
Antes esas tablas fallaban. Desde 9.6.0 también `json`/`jsonb` (texto: Python perdía dígitos) e `interval` de PostgreSQL
hacia `INTERVAL` o texto (por partes: `timedelta` no tiene meses; en texto, `P1M2DT3H0M0S`). Un `TIME` de MySQL o MariaDB hacia texto queda
como lo escribe el servidor, `01:30:00` (11.2.0; antes, `P0DT1H30M0S`). Una tabla con valores que
convertir no usa `server_side_copy`; si la proyección solo evita que Python altere el valor y el tipo es el mismo, sí.

Desde 10.6.0, una columna `DOMAIN` de PostgreSQL se lee como su tipo base. Antes, un `DOMAIN` sobre `interval` guardaba
`32 days` por `1 mon 2 days`, y uno sobre JSON podía perder dígitos.

**Emparejado de columnas (10.6.0).** Cada columna del origen va a la del destino que se llama igual y, si no hay, a la única que
coincide sin distinguir mayúsculas (`UserID` → `userid`). Las que no tienen pareja no se copian (`SKIPPED_COLUMNS`). Si no se sabe a
cuál va alguna, `plan()` y `run()` fallan con `DUMP_COLUMN_COLLISION` antes de tocar el destino. Antes, con `"Nombre"` y `nombre` en los
dos lados, un valor se perdía y el otro iba a la columna equivocada.

En Oracle, `"nombre"` (entre comillas, en minúsculas) y `NOMBRE` en la misma tabla no se pueden distinguir. Desde 10.7.0 dan ese mismo
error, también antes de tocar el destino. Cambia el nombre de una o excluye la tabla.

**Horas de MySQL/MariaDB (9.6.0).** Su `TIME` va de −838 a 838 horas. Hacia el `TIME` de otro motor se copia de 00:00:00
a 23:59:59; fuera de ahí la tabla queda en `error` (`DUMP_TIME_OUT_OF_RANGE`) con la columna, o se aparta la fila con
`on_error="isolate"`. Para conservarlas, usa una columna de texto en el destino.

**Cadenas de bits (9.3.0).** El `BIT`/`BIT VARYING` de PostgreSQL y el `BIT` de MariaDB/MySQL llegan como texto
`'0101…'`, y el volcado los adapta a la columna destino:

- hacia un booleano (`BIT` de SQL Server, `BOOLEAN`), `'0'`/`'1'` pasa a `False`/`True`;
- hacia un entero o un número (`NUMBER(1,0)` de Oracle, `TINYINT`), pasa a su entero;
- hacia texto (`CHAR(n)`/`VARCHAR(n)`, que es lo que da el plan de migración cuando el destino no tiene cadenas de
  bits), queda tal cual;
- hacia un `BIT(n)` de PostgreSQL o de MariaDB/MySQL, también queda tal cual (`BulkCrud` lo convierte en entero para
  MariaDB/MySQL).

Un valor de más de un bit hacia un booleano no se convierte: el driver lo rechaza y la tabla queda en `error`, en lugar
de perder bits. Hasta 9.2.x fallaban `BIT(1)` hacia SQL Server, Oracle y PostgreSQL, y toda cadena de bits hacia una
columna binaria. El SQL Server `BIT` como origen es booleano y no cambia.

```python
from util_bbdd.dump import DumpOrchestrator

plan = DumpOrchestrator(config).plan()
for warning in plan.warnings:
    print(warning.code, warning.table, warning.message)
if not any(w.code == "REQUIRED_TARGET_COLUMNS" for w in plan.warnings):
    result = DumpOrchestrator(config).run()
```

#### Vista previa en Excel: `write_dump_plan_excel()` (10.0.0)

Guarda el plan en un libro para aprobarlo antes de escribir en el destino:

```python
from util_bbdd.dump import DumpOrchestrator, write_dump_plan_excel

plan = DumpOrchestrator(config).plan()
write_dump_plan_excel(plan, "informes/vista_previa.xlsx", source_rows={"clientes": 1200})
```

| Hoja | Contenido |
|---|---|
| Resumen | Tablas, tablas sin destino, ciclos, avisos, columnas sin correspondencia y si se desactivan las constraints |
| Orden de carga | Una fila por tabla, numerada desde 1. Las filas de origen y destino solo salen si se pasan `source_rows` (por tabla de origen) y `target_rows` (por tabla de destino) |
| Avisos | Todos los de `plan.warnings`: código, tabla y mensaje |
| Columnas sin correspondencia | Las que no se copian y las obligatorias del destino que el origen no tiene |

`locale="en"` traduce hojas, cabeceras y textos fijos, no el mensaje de los avisos. Un texto que no cabe en una celda
(32 767 caracteres) se corta y se indica. Si no se puede escribir el fichero, lanza `DumpReportError`.

#### Huella revisada: `run(expected_fingerprint=)` (9.1.0)

Con la `DumpPlan.fingerprint()` de la vista previa que se revisó, `run()` planifica **una sola vez** (el mismo análisis
sirve para comparar y para cargar) y, si las tablas, columnas, orden o ciclos cambiaron, lanza `DumpPlanChangedError`
(código `DUMP_PLAN_CHANGED_ERROR`, con `expected` y `actual`) antes de escribir nada: ni constraints, ni índices, ni
filas, ni informe. El llamador no necesita repetir `plan()` para comprobarlo. Desde 10.6.0, `plan()` y `run()` leen el catálogo cada
vez: con el mismo `DumpOrchestrator`, antes no se veían los cambios hechos después del `plan()`.

Desde 11.0.0, la huella cubre también las columnas que se copian: cambia si el origen gana una columna que el destino ya tenía, o si una
pasa a ir a otra. No cubre los tipos (los avisa `type_check`) ni las filas. **Una huella guardada con 10.x no coincide**: repite la
vista previa.

```python
from util_bbdd.dump import DumpOrchestrator, DumpPlanChangedError

revisada = DumpOrchestrator(config).plan().fingerprint()  # vista previa
...
try:
    result = DumpOrchestrator(config).run(expected_fingerprint=revisada)
except DumpPlanChangedError as exc:
    print("Repite la vista previa:", exc.actual)
```

#### Progreso y cancelación: `run(on_progress=, cancel_token=)` (4.4.0)

Con el contrato de [`util_bbdd.progress`](progress_autodoc.md), operación `"dump"`:

| Fase | Eventos | `current` / `total` / `message` |
|---|---|---|
| `"tables"` | Uno al empezar la carga y uno por tabla terminada (también con `max_parallel_tables`, desde el hilo principal) | tablas terminadas / tablas con destino / nombre de la tabla (vacío en el inicial) |
| `"rows"` | Uno por lote escrito de cada tabla (desde el hilo que la carga) | filas escritas de la tabla / `COUNT(*)` del origen (`None` con `collect_row_counts=False`) / nombre de la tabla |

La cancelación se comprueba antes de desactivar las constraints (si ya está cancelado, no se toca el destino), antes
de cada tabla y entre lotes. `OperationCancelledError` (`phase` `"tables"` o `"rows"`) sale **después** de reconstruir
los índices (`manage_indexes`) y reactivar las constraints, y el diario de constraints se borra si todo se reactivó.
La tabla en curso se deshace (salvo los lotes ya confirmados con `commit_every_n_chunks`) y las terminadas quedan
cargadas; con `truncate_target=True` las que faltaban ya están vacías. El evento `run` de `audit_sink` queda `failed`
con `error_type="OperationCancelledError"`. Con `parallel_pk_ranges`, una tabla que se carga por rangos no se
interrumpe a mitad ni emite `"rows"`: se comprueba antes de empezarla. Una cancelación que llega tras el último lote
de la última tabla no interrumpe nada: el volcado termina con normalidad.

```python
from util_bbdd.progress import CancellationToken

token = CancellationToken()  # token.cancel() desde otro hilo
result = DumpOrchestrator(config).run(on_progress=lambda e: print(e.phase, e.current, e.total), cancel_token=token)
```

#### Diario de constraints y `restore_constraints` (4.4.0)

En SQL Server, PostgreSQL y Oracle lo que el volcado desactiva queda desactivado en el catálogo si el proceso muere a
mitad (timeout, `kill`). Antes de desactivar nada, `run()` escribe en `output_dir` el diario
`constraints_journal.json` (motor, schema y tablas o constraints) y lo borra cuando todas se reactivan. Si el diario
sigue ahí, `restore_constraints(engine, ruta)` reactiva cada entrada desde otro proceso, igual que el volcado al
terminar, y borra el diario si ninguna falla. Es idempotente: reactivar lo ya activo no hace nada y, sin diario,
devuelve `[]`. En MariaDB/MySQL la desactivación es de la sesión (`FOREIGN_KEY_CHECKS`) y muere con ella: no hay
diario.

- Un `run()` con un diario pendiente en su `output_dir` lanza `DumpConstraintError` antes de tocar el destino.
- Una reactivación que falla (p. ej. filas que incumplen una FK) deja el diario y su ruta en
  `DumpResult.constraints_journal`, para reintentar tras corregir los datos.
- En PostgreSQL, si no se pueden leer las FK para validarlas, los triggers quedan activos, cada tabla sale como
  `unverified` en `constraint_results` y el diario se conserva para repetir la validación (11.1.0). Hasta que se restaure o se
  borre, otro `run()` con ese `output_dir` no empieza.
- Oracle: las constraints se reactivan en el orden contrario al que se desactivaron, para que una `UNIQUE` lo esté antes que las
  claves foráneas que la usan; también con diarios de versiones anteriores (11.2.0).
- SQL Server: si una tabla tiene una constraint que los datos incumplen, las demás se reactivan una a una. `constraint_results`
  lleva entonces una fila por constraint, en lugar de una con `ALL` (11.2.0).
- El diario anota el servidor y la base de datos (11.1.0). Con un engine de otra base, `restore_constraints` lanza
  `InvalidArgumentError` (`DUMP_JOURNAL_DATABASE_MISMATCH`) y no cambia nada: antes no encontraba nada que reactivar, borraba
  el diario y la base del volcado se quedaba con las constraints desactivadas. Si es la misma base con otro nombre o en otro
  servidor, usa `check_database=False`. Lo que el usuario no pueda leer, y los diarios anteriores, no se comprueban.
- `ConstraintManager(engine, schema, journal_path=ruta)` hace lo mismo fuera del volcado.

```python
from util_bbdd.dump import restore_constraints

results = restore_constraints(target_engine, "salida/constraints_journal.json")
pendientes = [r for r in results if r.status == "failed"]
```

### Contrato de entrada

Ver tabla de `DumpConfig` arriba. Los engines deben estar conectables antes de llamar a `run()`.

### Contrato de salida

- `run()` retorna `DumpResult` siempre, incluso si algunas tablas fallaron (comportamiento best-effort).
- El informe Excel se genera siempre en `output_dir`, independientemente de errores parciales. Un `output_dir`
  relativo (el valor por defecto es `Path()`) se resuelve contra el directorio de trabajo del proceso.
- Si falla el resumen del CSV de auditoría (CSV ilegible o sin las columnas esperadas), se registra un WARNING, el
  informe sale sin la hoja «Auditoría Bulk» y `audit_summary` es `None`.
- Si falla el propio informe, la carga ya ha terminado: `run()` lanza `DumpReportError` con el resultado completo en
  `exc.result` (su `report` es la ruta prevista, `exc.output_path`, que no llegó a crearse).
- El informe se llama `dump_report_<AAAAMMDD_HHMMSS>.xlsx`; si ya existe uno con ese nombre (dos volcados en el mismo
  segundo), se añade `_2`, `_3`… en lugar de sobrescribirlo.
- Los textos del informe se escriben sin caracteres de control, y los que empiezan por `=` se guardan como texto, no
  como fórmula (igual en los informes Excel de `bulk`, `comparar` y `doc`; los informes Word de `comparar` y `doc`
  también eliminan los caracteres de control).

```python
from util_bbdd.dump import DumpOrchestrator, DumpReportError

try:
    result = DumpOrchestrator(config).run()
except DumpReportError as exc:
    result = exc.result  # la carga se completó; solo falta el Excel
```

### Errores y casos especiales

| Error | Cuándo ocurre |
|---|---|
| `SQLAlchemyError` | Al crear el `DumpOrchestrator`, si no se puede conectar al origen o al destino |
| `ValueError` | Al crear `DumpConfig`: `chunk_size`, `commit_every_n_chunks`, `write_batch_size` o la combinación `on_error`/`rejects_csv_path`/`max_rejects` no válidos, o `tables` y `table_filter` a la vez (5.9.0), o `locale` no soportado (5.10.0), o `row_count_mode` distinto de `"exact"` y `"estimate"` (9.1.0) |
| `DumpError` | En `run()` y `plan()`, si falla la lectura de las tablas de origen o destino (con el `SQLAlchemyError` en `__cause__`), o si ninguna tabla del origen casa con `table_filter` (5.9.0). Desde 9.6.0, si origen y destino son la misma tabla (`DUMP_SAME_SOURCE_AND_TARGET`) o dos tablas del origen van a la misma del destino (`DUMP_TARGET_COLLISION`). Desde 10.6.0, si no se sabe a qué columna del destino va una del origen (`DUMP_COLUMN_COLLISION`, con `table`, `source_columns` y `target_columns` en `params`). Desde 10.1.0, si una tabla de `tables` no está en el origen o no se puede leer (`DUMP_SOURCE_TABLES_NOT_FOUND`, con `tables` en `params`). Desde 9.10.0, si `read_consistency="snapshot"` no se puede garantizar (`DUMP_CONSISTENT_READ_UNAVAILABLE`, con `engine` y `reason` en `params`). Desde 10.8.0, en `run()`, si origen y destino comparten un pool de una sola conexión (`DUMP_POOL_TOO_SMALL`): hacen falta dos. No se comprueba con `server_side_copy="auto"` |
| `DumpConstraintError` (subclase de `DumpError`) | En `run()`, si no se pueden desactivar las constraints del destino, si no se puede escribir el diario o si ya hay uno pendiente en `output_dir` (4.4.0). Un fallo al reactivarlas no se lanza: se registra como ERROR en el log |
| `ValueError` en `restore_constraints` | El fichero no es un diario válido, es de otro motor que el engine o, desde 11.1.0, de otra base de datos (`DUMP_JOURNAL_DATABASE_MISMATCH`, con `journal_server`, `journal_database`, `engine_server` y `engine_database` en `params`) |
| `DumpPlanChangedError` (subclase de `DumpError`, 9.1.0) | En `run(expected_fingerprint=…)`, si la huella del plan actual es otra. No se ha escrito nada |
| `DumpReportError` | No se pudo generar el informe Excel (directorio, permisos, fichero abierto, disco lleno). La carga ya terminó: `exc.result` lleva el `DumpResult` |
| Error capturado en `TableDumpResult.error_msg` | Fallo en carga de una tabla individual; el resto continúa. Desde 10.8.0, también uno no previsto (por ejemplo, un número que el driver no admite); solo detienen el volcado la cancelación y la falta de memoria. Desde 4.4.0 (seguridad), `error_msg` de tablas y constraints y `constraint_reactivation_error` llevan solo la primera línea del error: sin la sentencia ni sus parámetros (filas del origen), sin URL y con los valores que MySQL/MariaDB (`Duplicate entry '…'`), SQL Server (`duplicate key value is (…)`) y PostgreSQL (`invalid input syntax …: "…"`) ponen en ella enmascarados. La traza completa sigue en el log |
| Origen SQLite (WARNING al crear el orquestador) | SQLite no tiene tipos de columna: los DECIMAL se leen como `float` y pueden perder precisión. Desde 4.4.0 el texto ISO de las columnas declaradas `DATE`, `DATETIME`/`TIMESTAMP` y `TIME` se convierte al leer en `date`, `datetime` y `time` si la columna del destino es de fecha u hora (`TIME` solo hacia `TIME`); antes, con destino SQLite, esas tablas terminaban en `error`. Hacia una columna de texto, o con un valor que no es ISO, llega texto como antes: un destino servidor lo intenta convertir y uno SQLite lo rechaza |
| Destino SQLite con `parallel_pk_ranges` o `max_parallel_tables` > 1 (WARNING) | SQLite admite un solo escritor: se carga sin paralelismo |
| Destino MySQL/MariaDB con `parallel_pk_ranges` > 1 (WARNING) | La carga por rangos es más lenta que la secuencial en estos motores; se aplica igualmente |

## 3. Componentes y Clases

| Clase | Responsabilidad |
|---|---|
| `DumpOrchestrator` | Coordinación de las 7 fases del volcado |
| `DumpConfig` | Configuración del volcado (dataclass; normaliza las rutas a `Path` y valida al construirse) |
| `DumpResult` | Resultado completo incluyendo ruta del informe Excel |
| `DumpPlan` | Vista previa de `plan()` (4.4.0): orden de carga, ciclos, tablas y avisos, sin escribir |
| `ConstraintManager` | Gestión de desactivación/rehabilitación de constraints por motor |
| `IndexManager` | Gestión de desactivación/reconstrucción de índices secundarios |
| `DumpReporter` | Generación del informe Excel de auditoría |
| `write_dump_plan_excel` | Vista previa (`DumpPlan`) en Excel (10.0.0) |

## 4. Dependencias y Requisitos

| Dependencia | Propósito | Requerida | Comportamiento sin ella |
|---|---|---|---|
| `sqlalchemy` | Inspector, engines y ejecución SQL | Sí | Módulo no funciona |
| `metadata/sqlserver` (interno) | SQL de las FK de todo el esquema en SQL Server (orden de carga y limpieza en una consulta) | Sí | — |
| `BulkCrud` (interno) | Inserción de datos en destino | Sí | Módulo no funciona |
| `openpyxl` | Generación del informe Excel | Sí | Error al intentar generar el informe |
| `pandas` | Lectura de datos en chunks desde origen | Sí | Sin pandas no se pueden leer datos |

## 5. Ejemplos Relacionados

- [Ejemplo: Volcado de Datos entre Motores](../examples/dump_data_export.md) — PostgreSQL → SQL Server con `DumpOrchestrator`, modo paralelo y auditoría
