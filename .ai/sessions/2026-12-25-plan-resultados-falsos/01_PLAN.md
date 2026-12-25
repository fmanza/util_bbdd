# PLAN

Base: `develop` en `d5be3efb` (10.1.0). Los números de línea son de esa versión.

## Objetivo

Que la librería deje de dar por bueno un resultado que no lo es: un texto que no es el del catálogo, una consulta que cambia
de significado, una documentación que pisa a otra o un cambio que no se detecta.

## 1. Estado de cada hallazgo

Los cinco siguen abiertos. Se han reproducido con servidores reales en contenedores propios (`scripts/`).

| Id | Dónde se ha probado | Qué pasa hoy |
|---|---|---|
| COR-01 | Oracle 23, async | El DDL de una tabla es el texto `<coroutine object AsyncLOB.read at 0x…>`. En sync está bien |
| COR-02 | MariaDB 11.4, sync y async | `DATE_FORMAT(f, '%Y-%m')` devuelve `%Y-%m`. `%(id)s` y `7 % 4` dan error de sintaxis |
| DC-1 | SQLite y PostgreSQL 17 | Las bases `ventas.2023` y `ventas.2024` escriben en la misma carpeta, `ventas`, y la segunda pisa a la primera |
| DC-2 | PostgreSQL 17 | Con `f(a integer)` y `f(a text)`, cambiar una no aparece en `changes.md` |
| META-1 | SQL Server 2022, usuario `db_datareader` | Se pierden sin aviso los DEFAULT y las columnas calculadas, y un CHECK sale como `None` |

### Qué cambia respecto a la auditoría

- **COR-02**: el arreglo propuesto, tratar MariaDB como MySQL, solo vale en async. El conector `mariadb` (sync) no convierte
  `%%` en `%`: hay que mandarle el SQL sin tocar.
- **COR-02**: hoy `'%H:%i:%s'` junto a un `{tabla}` funciona en MariaDB async por casualidad y falla en MySQL, porque `%s` se
  toma por un marcador (parte de COR-10). Sin corregirlo, este arreglo rompería el caso de MariaDB.
- **DC-1** ya está comprobado en un motor real.
- **DC-2**: si existen las funciones `"F"` y `f`, el cambio de una se atribuye a la otra.
- **META-1** también afecta a los índices filtrados, que pierden el `WHERE`. Un índice `UNIQUE` filtrado pasaría a serlo de
  toda la tabla.
- **META-1** en `comparar`: con un lado leído sin permiso, la misma base comparada consigo misma da diferencias falsas, y el
  script propone `CHECK (None)`. Con los dos lados sin permiso, no avisa de que columnas, CHECK e índices quedan sin comparar.

### Ramas de la 10.2.0 y la 10.3.0

Ninguna corrige los cinco hallazgos. Comprobado con `claude/seguridad-conexiones-c33046` en `a40146ea`: COR-02, DC-1, DC-2 y el
efecto de META-1 en `comparar` se reproducen igual, y el código de COR-01 es idéntico. La 10.3.0 no toca ningún fichero de este
plan salvo `CHANGELOG.md`.

Solo hay dos zonas en común con la 10.2.0:

- `executors/*_query_executor.py`: cambia otra parte de los mismos ficheros.
- `comparar/reporters/_sql_*.py`: añade `commented()` y `one_line()`, que este plan reutiliza.

## 2. Solución

### Commit 1. `fix(managers): leer los LOB de Oracle del catálogo en async`

| Id | Cambio | Dónde |
|---|---|---|
| COR-01 | Esperar la lectura del LOB (`await maybe_await(value.read())`) antes de cerrar el cursor | `managers/_catalog_executor.py:129-133` y `fetch_all` de `AsyncManagerCatalogExecutor` |

Se han recorrido todos los tipos de objeto del catálogo en async y no hay más casos.

### Commit 2. `fix(executors): no cambiar los % de las consultas de MariaDB`

| Id | Cambio | Dónde |
|---|---|---|
| COR-02 sync | MariaDB: el SQL se envía sin tocar | `executors/sync_query_executor.py:260-276` |
| COR-02 async | MariaDB usa la misma regla que MySQL: solo se escapan los `%` si hay parámetros enlazados | `executors/async_query_executor.py:98-105` |
| COR-10 (solo `%s`) | `%s` deja de contar como marcador: con parámetros por nombre nunca lo es | `_PYFORMAT_LITERAL_PERCENT`, en los dos ficheros |

### Commit 3. `fix(executors): fallar si no se puede leer un LOB`

| Id | Cambio | Dónde |
|---|---|---|
| COR-06 | El error de lectura se propaga como `DatabaseOperationError`, en lugar de devolver `""` | `sync_query_executor.py:115-119`, `async_query_executor.py:91-95` |

Reproducido en Oracle con un `BFILE` cuyo fichero no existe: la fila llega con `""`, como si el documento estuviera vacío.

### Commit 4. `fix(doc): no quitar del nombre lo que va detrás de un punto`

| Id | Cambio | Dónde |
|---|---|---|
| DC-1 | Quitar solo `.docx`, `.xlsx`, `.html` y `.md`, sin distinguir mayúsculas | `doc/infrastructure/runtime/output_runtime.py:211-221` |
| DC-1 | Añadir la extensión en vez de sustituirla con `with_suffix` | `doc/application/use_cases/documentation_orchestrator.py:517` |

La función común va como método estático: `test_documentation_contract.py` no admite funciones sueltas en ese módulo.

### Commit 5. `fix(doc): distinguir las rutinas sobrecargadas en catalog.json`

| Id | Cambio | Dónde |
|---|---|---|
| DC-2 | Una sola función agrupa las rutinas por el nombre que se muestra. La usan las páginas y `catalog.json` | `doc/application/use_cases/catalog_rows.py`, `renderers/markdown/_front_matter.py:88-91,192-203` |
| DC-2 | Una rutina cuyo registro anterior no tiene firmas no se marca como modificada; se avisa de que no se pudo comparar (D-3) | `renderers/markdown/_changes.py` |

### Commit 6. `fix(metadata): marcar las definiciones que SQL Server no deja leer`

Sin el permiso `VIEW DEFINITION`, SQL Server dice que hay un DEFAULT, pero no cuál. La librería ya tiene una marca para ese
caso, `UNKNOWN_EXPRESSION` (`<expresión>`), que hoy usa SQLite. Se aplica también aquí. No cambian ni la forma de las filas ni
el modelo.

| Id | Cambio | Dónde |
|---|---|---|
| META-1 | DEFAULT, calculadas, CHECK y condición de índice: la marca si existen y no se pueden leer (`default_object_id`, `is_computed`, `has_filter`) | `metadata/sqlserver/catalog.py:78-116` |
| META-1 | Lo mismo en el DDL reconstruido | `metadata/_table_ddl.py:121-202` |
| META-1 | Lo mismo en la lectura que usa `comparar` | `metadata/reflection.py:393-410`, `metadata/sqlserver/tables.py:54` |
| META-10 | `geography`, `geometry` y `hierarchyid`: `base_type` con el nombre del tipo, no `"None"` | `metadata/sqlserver/catalog.py:263` |

`migrate` no necesita cambios: con la marca, sus avisos actuales ya cuentan lo que se pierde (`DEFAULT_EXPRESSION_SKIPPED`,
`GENERATED_COLUMN_FLATTENED`, `CHECK_SKIPPED` y el de índices). La marca no llega al DDL de destino. En la documentación aparece
escapada, y el índice, como «parcial (el motor no da la condición)».

### Commit 7. `fix(comparar): no dar por distinto lo que no se ha podido leer`

| Id | Cambio | Dónde |
|---|---|---|
| META-1 | Si un lado tiene la marca, ese dato va a `not_compared` (`DEFINITION_UNAVAILABLE`) y no cuenta como diferencia | `comparar/comparator.py:~625-655`, `_constraints.py`, índices |
| META-1 | Vistas y rutinas: lo mismo cuando falta la definición en un solo lado. Hoy salen como «modificadas» | `comparar/comparator.py:~944` y `~1036` |
| META-1 | En el script, una sentencia que lleve la marca va comentada, con el motivo | `comparar/reporters/_sql_columns.py`, `_sql_tables.py` y el SQL de los índices |
| META-1 | El texto del aviso dice «en ninguno de los dos lados»: pasa a «en al menos uno de los dos lados» | `data/i18n/{es,en}/comparar.json:162` |

### Commit 8. `docs: resultados falsos corregidos en la 10.4.0`

`CHANGELOG.md` y las páginas del apartado 4. La versión se sube aparte con `/version-closure`.

## 3. Pruebas

Cada prueba nueva debe fallar antes del commit y pasar después.

| Commit | Prueba nueva |
|---|---|
| 1 | Unitaria con un LOB async simulado que exige el cursor abierto. Integración: DDL async igual al sync en Oracle |
| 2 | Unitaria de los cuatro caminos (MariaDB y MySQL, sync y async) con `%Y-%m`, `%`, `%(id)s`, `LIKE 'a%'` y `%H:%i:%s`. Integración en MariaDB y MySQL |
| 3 | Unitaria sync y async: la lectura que falla lanza `DatabaseOperationError` |
| 4 | Dos bases SQLite, `ventas.2023.db` y `ventas.2024.db`, dan dos carpetas. `informe.docx`, `informe.HTML` e `informe` siguen dando `informe` |
| 5 | Cambiar una sobrecarga marca solo esa. `F` y `f` no se mezclan. Un `catalog.json` antiguo no genera cambios falsos |
| 6 | Unitaria del SQL y de las filas. Integración en SQL Server con un usuario `db_datareader`, sync y async: ningún `None` |
| 7 | La misma base leída con y sin permiso: ninguna diferencia, y todo lo no leído en `not_compared`. El script no lleva la marca fuera de un comentario |

### Pruebas actuales que dan por bueno el fallo

| Prueba | Qué exige hoy | Qué se hace |
|---|---|---|
| `test_async_sync_parity_results.py::test_mariadb_doubles_literal_percent` | `'%%test%%'` | Corregir |
| `test_async_sync_parity_results.py::test_execute_resolved_applies_normalization_before_cursor_execute` | `'%%test%%'` | Corregir |
| `test_async_sync_parity_results.py::test_sync_and_async_normalization_are_identical` | El mismo SQL en sync y async, sin parámetros | Sigue pasando. Se le añade el caso con parámetros, donde MariaDB sí difiere |
| `test_oracle_lob_executor_materialization.py::test_async_executor_lob_read_failure_yields_empty_string` | `""` | Corregir |
| `test_executor_shared_mixin.py::test_sync_materialize_reads_each_lob_once_and_keeps_failures_as_empty_string` | `""` | Corregir |

## 4. Documentación

| Fichero | Cambio |
|---|---|
| `CHANGELOG.md` | Cambios de comportamiento y correcciones |
| `docs/api/query_system.md`, `query_execution.md` | Cómo escribir `%` en MariaDB y MySQL |
| `docs/api/database_documentation.md` (55, 376, 431) | Qué extensiones se quitan de `fichero_salida` |
| `docs/guides/markdown_documentation_guide.md` (292) | Las sobrecargas sí se distinguen: el texto actual ya no es cierto |
| `docs/api/metadata_manager.md`, `docs/functional/migrate_sqlserver_source.md` | Permiso `VIEW DEFINITION` y significado de `<expresión>` |
| `docs/guides/comparator.md`, `docs/guides/ddl_migration_guide.md` | Qué se ve sin ese permiso |
| `docs/guides/troubleshooting.md` | «Aparece `<expresión>`»: conceder `VIEW DEFINITION` |

## 5. Fuera de alcance

El resto de hallazgos de la auditoría no se toca.
