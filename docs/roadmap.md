<!-- arquetipo: informativo-libre -->
# Roadmap de util_bbdd

Visión de versiones de la librería: qué se ha entregado, qué hay en curso y hacia dónde va.
El detalle exhaustivo de cada cambio vive en el
[CHANGELOG](https://github.com/fmanza/util_bbdd/blob/main/CHANGELOG.md) (formato
[Keep a Changelog](https://keepachangelog.com/) + [SemVer](https://semver.org/)); esta página
es la vista panorámica.

> **Versión vigente: v11.3.0.** API pública estable bajo SemVer: la raíz `util_bbdd` (13 puntos de entrada) y sus
> submódulos públicos solo cambian de forma incompatible en una versión MAJOR. Las series `0.x` eran pre-estables.

## En curso (`develop`)

Tras v11.3.0, sin trabajo en curso. Lo que se añada a `develop` antes del próximo tag aparecerá en el
[CHANGELOG](https://github.com/fmanza/util_bbdd/blob/main/CHANGELOG.md).

### Limitaciones conocidas de los drivers

Solo quedan anotadas dos limitaciones, y ninguna se puede corregir desde la librería porque están
en el driver. Decisiones en [ADR-005](adr/ADR-005-conexiones-multimotor.md).

| Motor | Limitación | Qué hace la librería | Alternativa |
|---|---|---|---|
| MariaDB (sync) | MariaDB Connector/Python no tiene `ssl_verify_identity`: con `tls_mode="verify-ca"` verifica la CA **y** el hostname a la vez, sin forma de verificar solo la CA (comprobado el 2026-10-09 con CA propia). | `verify-full` da `CONNECTION_TLS_MODE_UNSUPPORTED` (8.0.0). | Conectar con un nombre o IP que figure en el certificado del servidor, o el manager async (aiomysql). Ver [TLS](guides/connection_guide.md#tls-tls_mode). |
| SQL Server | pymssql no valida el certificado por conexión: depende de FreeTDS (`freetds.conf`). | Con pymssql, `tls_mode` admite `disable`/`prefer`/`require`; `verify-full` da `CONNECTION_TLS_MODE_UNSUPPORTED` (8.0.0). | `driver="pyodbc"` (sync) o `aioodbc` (async), con los cuatro modos. Ver [TLS](guides/connection_guide.md#tls-tls_mode). |

## Entregado

### Serie 2.0 – 11.3.0 — Huecos de util_bbdd_web, documentación Markdown y conexiones normalizadas

| Versiones | Fechas | Hito |
|---|---|---|
| `v11.3.0` | 2026-12-30 | **MINOR 11.3.0**: un driver sin instalar o un Oracle Instant Client que no carga se distinguen de un servidor inaccesible (`category` `driver` y código `ORACLE_CLIENT_INIT_FAILED`) |
| `v11.2.7` | 2026-12-30 | **PATCH 11.2.7**: `bulk` y `dump` cargan en texto los números que no caben en un `NUMBER` de Oracle, y el script de `dry_run` guarda como la carga los `float` con `pyodbc` y los lógicos con `psycopg2` |
| `v11.2.6` | 2026-12-29 | **PATCH 11.2.6**: `bulk_session()` avisa si el servidor deshizo lo cargado, y `bulk` y `dump` cargan los decimales que daban error en SQL Server, PostgreSQL y SQLite |
| `v11.2.5` | 2026-12-29 | **PATCH 11.2.5**: `bulk` y `dump` ya no guardan otro valor con enteros muy grandes en MariaDB ni con `FLOAT` hacia texto en SQL Server |
| `v11.2.4` | 2026-12-29 | **PATCH 11.2.4**: `dump` de Oracle a SQL Server vuelve a cargar los números que van a columnas de texto |
| `v11.2.3` | 2026-12-29 | **PATCH 11.2.3**: `dump` guarda igual que en el origen los decimales que van a columnas de texto de SQL Server |
| `v11.2.2` | 2026-12-29 | **PATCH 11.2.2**: `validate_read_only` lee los comentarios como Oracle, MySQL y SQLite |
| `v11.2.1` | 2026-12-28 | **PATCH 11.2.1**: cargas de `bulk` en las que un número, un lógico o una fecha cambiaba los demás valores de su columna de texto en SQL Server y Oracle, y `validate_read_only` más estricto |
| `v11.2.0` | 2026-12-28 | **MINOR 11.2.0**: scripts de `comparar` que no se podían ejecutar enteros, constraints que `dump` dejaba desactivadas, tablas de `migrate` que el destino rechazaba y errores menores en `metadata`, `doc`, `bulk`, `analysis` y el núcleo |
| `v11.1.0` | 2026-12-28 | **MINOR 11.1.0**: once fallos que perdían datos o el estado del destino sin avisar, corregidos en `doc`, `dump`, `bulk`, `metadata` y `migrate` |
| `v11.0.2` | 2026-12-27 | **PATCH 11.0.2**: el script de `comparar` cita entero el nombre de las funciones de PostgreSQL, el informe Markdown escapa las llaves de los comentarios y `bulk` no repite un INSERT si la conexión se pierde durante el COMMIT |
| `v11.0.1` | 2026-12-27 | **PATCH 11.0.1**: cancelar una consulta async de SQL Server ya no cierra el proceso, MariaDB no repite una escritura que no se puede deshacer, `dump` devuelve las conexiones de MariaDB y MySQL comprobando las claves foráneas y un `tls_mode` no admitido conserva su código en las factorías |
| `v11.0.0` | 2026-12-27 | **MAJOR 11.0.0**: `execute_custom_*` y `execute_query_*` guardan lo que escriben, los Engine de SQLite comprueban las claves foráneas, los ficheros TLS que no se usarían dan error, la huella de `dump` cubre las columnas y no poder conectar es siempre `ConnectionError` ([guía](guides/api_11_0_migration.md)) |
| `v10.8.0` | 2026-12-27 | **MINOR 10.8.0**: lectura del catálogo, parámetros con nombre, cargas y volcados que fallan a medias, script de `comparar` con otras mayúsculas, y tablas y vistas de `migrate` que fallaban o daban otros datos |
| `v10.7.0` | 2026-12-27 | **MINOR 10.7.0**: `comparar` compara y escribe bien los textos, schemas y claves en su script SQL, `migrate` no crea vistas que den otros datos sin avisar, y `bulk` y `dump` distinguen en Oracle las columnas que solo difieren en mayúsculas |
| `v10.6.0` | 2026-12-26 | **MINOR 10.6.0**: datos que `dump` y `bulk` perdían o cambiaban sin avisar, y managers y pool: apertura y cierre simultáneos y `read_only` que ya no deshace cambios sin confirmar |
| `v10.5.0` | 2026-12-25 | **MINOR 10.5.0**: `comparar` ya no da por eliminado, ni borra en el script, lo que el usuario no tiene permiso para ver |
| `v10.4.0` | 2026-12-25 | **MINOR 10.4.0**: consultas, documentación y comparaciones que daban un resultado falso sin avisar: `%` en MariaDB, LOB que no se pueden leer y lo que SQL Server oculta sin `VIEW DEFINITION` |
| `v10.3.0` | 2026-12-25 | **MINOR 10.3.0**: comprobaciones que util_bbdd_web hacía por su cuenta: `validate_read_only` rechaza funciones que una transacción de solo lectura no frena, y la vista previa de la carga avisa de dos columnas hacia la misma de la tabla |
| `v10.2.0` | 2026-12-25 | **MINOR 10.2.0**: correcciones de seguridad y de conexión: TLS que se comprueba o se rechaza, consultas de solo lectura que no escriben, contraseñas fuera de errores y log, nombres del catálogo neutralizados en las salidas, y pools que no prestan conexiones rotas ni con cambios ajenos |
| `v10.1.0` | 2026-12-25 | **MINOR 10.1.0**: correcciones de `bulk`, `dump` y conexión para no cambiar, borrar ni perder datos sin avisar: claves comparadas con el tipo de la PK, clave primaria completa obligatoria en UPDATE y DELETE, volcado que no toca tablas ajenas y `autocommit` en el pool de MariaDB |
| `v10.0.2` | 2026-12-24 | **PATCH 10.0.2**: código privado sin uso fuera del generador Excel de `doc`, sin cambiar el Excel generado, y el ejemplo `migrate_oracle_mariadb` explicado para Oracle 11 |
| `v10.0.1` | 2026-12-24 | **PATCH 10.0.1**: en SQL Server, una fila con un texto demasiado largo se aparta con `on_error="isolate"` también con `mssql-python` (1.19 o posterior), con pyodbc y `fast_executemany`, y con compatibilidad menor que 150, en vez de fallar la carga entera |
| `v10.0.0` | 2026-12-23 | **MAJOR 10.0.0**: con destino MariaDB o MySQL, las tablas toman el charset y la collation de la base si no se indican ([guía](guides/api_10_0_migration.md)). Plan, vista previa del volcado y resultado en el destino en Excel; avisos en inglés; `undo()`, claves a tablas que faltan y creación de la base de destino |
| `v9.10.0` | 2026-12-23 | **MINOR 9.10.0**: todas las tablas del volcado se pueden leer en el mismo instante del origen (`read_consistency="snapshot"`) |
| `v9.9.2` | 2026-12-23 | **PATCH 9.9.2**: siete ficheros grandes divididos por tema; sin cambios de comportamiento ni de API |
| `v9.9.1` | 2026-12-23 | **PATCH 9.9.1**: en Oracle 11, un volcado sobre la misma tabla se rechaza en vez de vaciarla, y se aplica `max_chunk_bytes` |
| `v9.9.0` | 2026-12-23 | **MINOR 9.9.0**: `doc` recoge `CHECK`, triggers, secuencias y detalle de los índices, dice qué deja fuera y da un DDL que se puede ejecutar |
| `v9.8.0` | 2026-12-23 | **MINOR 9.8.0**: `comparar` detecta diferencias que pasaban por iguales, dice qué no ha comparado y genera un script SQL que no pierde nada |
| `v9.7.0` | 2026-12-23 | **MINOR 9.7.0**: `migrate` traduce o avisa lo que el DDL perdía, el modo seco puede validar todos los objetos y planificar con muchas vistas es más rápido |
| `v9.6.0` | 2026-12-23 | **MINOR 9.6.0**: copia en el servidor solo si se demuestra que es el mismo, vaciado fallido sin carga, constraints como estaban y valores exactos en `dump` |
| `v9.5.0` | 2026-12-23 | **MINOR 9.5.0**: carga con el tipo de la tabla destino, lectura fiel de CSV y Excel, `target_identity`, y correcciones de `bulk` y `dump` |
| `v9.4.0` | 2026-12-22 | **MINOR 9.4.0**: se retira el motor de tipos anterior de `MigrationPlanner` (R-5 de TY-11); `UTIL_BBDD_TYPE_ENGINE` se ignora con un aviso y desaparece el código `MIGRATE_TYPE_ENGINE_INVALID`. El DDL, los avisos y la huella de los planes no cambian |
| `v9.3.0` | 2026-12-21 | **MINOR 9.3.0**: tipos de `MigrationPlanner` y del volcado revisados entre todos los pares de motores (inventario R-0 de TY-11: DDL inválido o con pérdida, avisos coherentes, fechas y texto sin límite) y motor de tipos nuevo por defecto (lectores y escritores por motor; `v1` hasta R-5); `mariadb_row_size` para tablas de MariaDB/MySQL cuya fila no cabe; elección `BIT(1)` hacia Oracle; INSERT de Oracle con tuplas (`insert_via_tuples_oracle`); driver `mssql_python`; arreglos de `bulk` en Oracle 11 y SQL Server; `local_infile` desactivado en MariaDB |
| `v9.2.1` | 2026-12-20 | **PATCH 9.2.1**: Oracle como origen de `MigrationPlanner` — `TIMESTAMP WITH TIME ZONE` va a `TIMESTAMPTZ`/`DATETIMEOFFSET` (antes perdía la zona sin aviso), `TIMESTAMP WITH LOCAL TIME ZONE` con aviso, e `INTERVAL DAY TO SECOND`/`YEAR TO MONTH` a `INTERVAL`, `BIGINT` (µs) o `VARCHAR(30)` (antes texto); el volcado avisa `TYPE_TZ_LOSS` con fechas con zona de Oracle y `timezone_policy="naive"` |
| `v9.2.0` | 2026-12-20 | **MINOR 9.2.0**: tipos del plan de migración hacia Oracle — aviso `ORACLE_LENGTH_EXCEEDED` con la alternativa `EXTENDED`, `type_choices(..., oracle_max_string_size=)`, `VARCHAR2(n CHAR)` para `NVARCHAR`/`NCHAR` largos, límite de `RAW` según `MAX_STRING_SIZE` y `ENUM` de MariaDB/MySQL con `CHECK`; hotfix: `validate_fks_after` ya no deja FK sin comprobar en cadena tras perder la conexión |
| `v9.1.1` | 2026-12-19 | **PATCH 9.1.1**: longitudes de texto hacia Oracle en `MigrationPlanner` — `NVARCHAR(2001..4000)`, `NCHAR(>1000)` y `CHAR(>2000)` de SQL Server, `CHARACTER`/`BIT(>2000)` y `BIT VARYING(>4000)` de PostgreSQL pasan al tipo que cabe (`NVARCHAR2`, `VARCHAR2`, `NCLOB`, `CLOB`) con aviso `WARNING`; antes ORA-00910 |
| `v9.1.0` | 2026-12-18 | **MINOR 9.1.0**: rendimiento de `bulk` y `dump` (INSERT por OPENJSON en SQL Server con pymssql −91 %, COPY binario en PostgreSQL −18 %, `server_side_copy` −60 % en el mismo motor, `max_chunk_bytes`, carga por bloques en paralelo, huella `expected_fingerprint` y recuento estimado); comprobación de tipos y políticas de valores del volcado; tipos elegibles por versión del destino, con conversión de valores y por columna (`column_overrides`). Cambia el DDL de algunos tipos (ver «Cambios de comportamiento» del CHANGELOG) |
| `v9.0.1` | 2026-12-17 | **PATCH 9.0.1**: `pool_timeout` acota la espera de conexión con el pool agotado en Oracle sync y en los pools async (antes sin límite; `PoolTimeoutError`); las columnas CLOB/BLOB de Oracle llegan con su contenido en `AsyncDatabaseManager`; `odbc_driver` de SQL Server sin valor por defecto en `get_connection_spec`. |
| `v9.0.0` | 2026-12-17 | **MAJOR 9.0.0**: se retiran `BulkCrud.get_columna_may_min()` y `obtener_valor_max_columna()`. `AsyncDatabaseManager(queries_file=...)` para las consultas con nombre en async; `max_overflow` solo en los pools que cierran las conexiones extra (Oracle y PostgreSQL crecen hasta `pool_size + max_overflow`; SQL Server async, tamaño fijo). Detalle y alternativas: [CHANGELOG](https://github.com/fmanza/util_bbdd/blob/main/CHANGELOG.md). |
| `v8.0.0 – v8.1.0` | 2026-12-15 – 2026-12-16 | **MAJOR 8.0.0**: parámetros de conexión con nombres comunes y catálogo tipado (`get_connection_spec`), `migrate_conn_params` y readiness en el idioma pedido, con categorías y `readiness_catalog`. 8.0.1: `migrate_conn_params` traduce a `thick` un Oracle con `oracle_client_path`. 8.1.0: `query_timeout` y `lock_timeout` en MySQL y MariaDB, `tls_ca` en Oracle (modo thin), recuento de coincidencias de Oracle −97 % y UPDATE paralelo de SQL Server desde 200K filas. Guía: [Migración a la API 8.0](guides/api_8_0_migration.md). |
| `v7.0.0 – v7.2.1` | 2026-12-09 – 2026-12-12 | **MAJOR 7.0.0**: Python 3.15 pasa a ser la única versión soportada (la API no cambia). 7.0.1: mínimos de dependencias con wheels para 3.15; 7.1.0 y 7.2.0: responsabilidades que resolvía util_bbdd_web y rendimiento de la carga bulk; 7.2.1: volcado hacia PostgreSQL con `GENERATED ALWAYS AS IDENTITY`. |
| `v6.0.0 – v6.1.0` | 2026-11-30 | **MAJOR 6.0.0**: se retira `markdown.mkdocs_yml` y `MigrationPlanner` hacia Oracle conserva las fracciones de segundo; 6.1.0: `code` y `params` propios en los errores de configuración de la documentación. Guía: [Migración a la API 6.0](guides/api_6_0_migration.md). |
| `v5.0.0 – v5.10.0` | 2026-10-29 – 2026-11-25 | **MAJOR 5.0.0**: valores por defecto seguros (p. ej. `DumpConfig` sin `truncate_target` ya no vacía el destino) y retirada de lo obsoleto. Después: `NUMBER` de Oracle como `Decimal` (5.1.0), documentación de BD en **Markdown** con Mermaid (5.3.0, [ADR-006](adr/ADR-006-catalogo-documentacion-markdown.md)), filtro de tablas (5.5.0 y 5.9.0), Zensical como único generador (5.6.0) y resultados en español o inglés con `locale` (5.10.0). Guía: [Migración a la API 5.0](guides/api_5_0_migration.md). |
| `v4.0.0 – v4.6.0` | 2026-10-19 – 2026-10-27 | **MAJOR 4.0.0**: `oracledb` deja de instalarse con la librería (extra `oracle`). Después, olas del plan de huecos de util_bbdd_web: submódulo público `util_bbdd.progress` (progreso y cancelación, 4.1.0), comparación, migración DDL, volcado, carga bulk y catálogo de conexiones. |
| `v3.0.0 – v3.4.1` | 2026-10-16 – 2026-10-19 | **MAJOR 3.0.0**: opciones de `BulkCrud` y `ParallelBulkLoader` agrupadas y `ParallelPlanner` con reglas medidas por motor. 3.1.0: retirada de la dependencia privada `util` (`medir_tiempo` propio); 3.2.0 – 3.4.x: desactivación de índices en carga y volcado. Guía: [Migración a la API 3.0](guides/api_3_0_migration.md). |
| `v2.0.0 – v2.2.4` | 2026-10-14 – 2026-10-16 | **MAJOR 2.0.0**: retiro de `PoolExhaustedError` y `DiffReportGenerationError`. 2.1.0 – 2.2.x: validadores de rendimiento del `EngineReadinessAdvisor` y sección «Condiciones del motor» en la documentación de BD. |

### Serie 0.11 – 1.0 — Auditorías, rendimiento con banco real y conexiones

| Versiones | Fechas | Hito |
|---|---|---|
| `v1.1.0` | 2026-10-10 | Rutas `str` además de `Path` en `bulk`, `ParallelBulkLoader` y `dump` (con `output_dir` como `str` el volcado perdía su resultado); **hotfix**: las consultas async de PostgreSQL (asyncpg) fallaban siempre, con SQL Server y pyodbc las filas llegaban anidadas y el pool async ignoraba `driver_name`; `BulkCrud` dividido por dentro (mantenimiento de tabla y aislamiento de rechazos en clases propias); guías de rendimiento y de migración revisadas. |
| `v1.0.0` | 2026-10-10 | **API pública estable**: alias de 0.x retirados de la raíz y `SyncDatabaseManager.close_connection()` retirado; documentación revisada para 1.0 (README reescrito, instalación desde el repositorio, drivers de PostgreSQL, extras reales). Cobertura de tests 91 %. Guía: [Migración a la API 1.0](guides/api_1_0_migration.md). |
| `v0.44.0` | 2026-10-10 | Las excepciones se presentan como `util_bbdd.exceptions` (trazas, `repr`, logs, pickle); los pickles antiguos se siguen cargando. |
| `v0.43.0` | 2026-10-10 | **API pública 1.0, fase 0.43.0**: raíz reducida a 13 puntos de entrada con carga perezosa (`import util_bbdd` ~1,1 s → ~0,3 s), módulo público `util_bbdd.exceptions`, 46 alias con `DeprecationWarning` hasta 1.0.0 y managers sync/async simétricos (`init`, `release_connection`). Guía: [Migración a la API 1.0](guides/api_1_0_migration.md). |
| `v0.41.0 – v0.42.1` | 2026-10-09 – 2026-10-10 | Auditoría de la arquitectura de `doc/` y `analysis/` (`documentation-architecture-audit`): diagramas Graphviz por lotes (HTML con diagramas, 12× más rápido), un generador de grafos por documentación, inventario de almacenamiento declarativo por motor y API de `util_bbdd.doc` reducida a `DatabaseDocumentation`/`DocumentationResult` con errores propios. |
| `v0.36.0 – v0.40.0` | 2026-10-09 | Auditoría de conexiones multimotor (`drivers-connections-audit`, [ADR-005](adr/ADR-005-conexiones-multimotor.md)): pools con política común, validación única de `conn_params` también en async, `catalog_charset_mode`, TLS en MariaDB, avisos una sola vez y URL de los Engine sync/async con la misma semántica. |
| `v0.31.0 – v0.35.x` | 2026-10-04 – 2026-10-07 | Extracción de metadatos centralizada en `metadata/` (ADR-003), soporte de Oracle 11g con resolución perezosa de versión (ADR-004) y detección de charset de MariaDB/MySQL. |
| `v0.29.0 – v0.30.0` | 2026-10-02 – 2026-10-03 | Módulo de auditoría común `util_bbdd.audit` (ADR-002) y comparación de esquemas fiable entre motores y schemas. |
| `v0.24.0 – v0.28.0` | 2026-10-01 – 2026-10-02 | Rendimiento de `bulk` por motor (lote por motor y operación, `prefetch_blocks`), aislamiento de filas erróneas (`on_error="isolate"`, rechazos) y corrección de la pérdida de datos de la 0.24.0 en SQL Server. |
| `v0.19.0 – v0.23.0` | 2026-09-29 – 2026-10-01 | MySQL como motor propio (PyMySQL/aiomysql); `migrate` reescribe vistas con sqlglot y convierte jerarquías `CONNECT BY` de Oracle. |
| `v0.11.0 – v0.18.0` | 2026-09-22 – 2026-09-27 | Auditoría completa del proyecto y auditorías de rendimiento de `bulk` y `dump` con banco de pruebas contra motores reales. |

### Serie 0.7 – 0.10 — Rendimiento y cobertura de tipos

| Versión | Fecha | Hito |
|---|---|---|
| `v0.10.0` | 2026-06-01 | Vías rápidas de INSERT por motor en `bulk` (PostgreSQL `COPY` vía psycopg3, MySQL/MariaDB multi-fila); `dump` reutiliza la resolución única por tabla; fix de la vía rápida de PostgreSQL que era código muerto con psycopg3. |
| `v0.9.0` | 2026-06-01 | Palancas de rendimiento opt-in en `dump` (cadencia de commit, gestión de índices, paralelización), todas desactivadas por defecto y combinables. |
| `v0.8.0` | 2026-04-21 | **Cobertura completa del sistema de tipos** (introspección de tipos avanzados en los 8 motores: composite/OBJECT/UDT, JSON schema, ARRAY); hotfix de finalización del pool en cierre del intérprete. Ver [plan original (entregado)](v0.8.0/PLAN_v0.8.0_TYPE_SYSTEM_IMPROVEMENTS.md). |
| `v0.7.0` | 2026-04-21 | Monitorización de rendimiento: timing automático de operaciones en bulk CRUD (columna `tiempo_seg` en la auditoría CSV); retirada de scripts legacy con credenciales hardcodeadas. |

### Serie 0.1 – 0.6 — Construcción y consolidación

| Versión | Hito |
|---|---|
| `v0.6.7` | Comparador de esquemas, imports canónicos desde la raíz, estructura actual como estándar. |
| `v0.6.0 – v0.6.6` | Grafos multinivel, HTML tabulado, contrato documental, capa de agentes Copilot, estabilización de managers y testing. |
| `v0.5.0` | Refactorización arquitectónica (jerarquía de 3 niveles). |
| `v0.4.0` | Consolidación de conexiones (primera estable). |
| `v0.3.0` | Soporte PostgreSQL mejorado. |
| `v0.2.0` | Documentación de BD automática mejorada. |
| `v0.1.0` | CRUD base + auditoría. |

## Entregado (detalle de 1.0.0 – 2.0.0)

- **`v2.0.0`** — ✅ entregado el 2026-10-14: Breaking change MAJOR — retiro de `PoolExhaustedError` y `DiffReportGenerationError` (públicas pero nunca lanzadas, documentadas como reservadas desde v1.1.1). Guía de migración: [docs/guides/api_1_0_migration.md § v2.0.0](guides/api_1_0_migration.md#6-cambios-en-v200).
- **`v1.2.0`** — ✅ entregado el 2026-10-14: `DumpResult` informa del fallo general al reactivar las constraints del destino (antes solo quedaba en el log): campo nuevo `constraint_reactivation_error`, aditivo, + nueva hoja "Errores de Reactivación" en el informe Excel (opcional, solo si hay error).
- **`v1.0.0`** — ✅ entregado el 2026-10-10: API estable bajo SemVer y cobertura de tests ≥ 85 % (91 % medido con `pytest --cov` sin el banco).

## Futuro
Ideas exploradas pero **fuera de alcance** por ahora (registradas en el
[plan de tipos v0.8.0](v0.8.0/PLAN_v0.8.0_TYPE_SYSTEM_IMPROVEMENTS.md)):
validación completa de JSON Schema, generación de dataclasses/TypeScript, motores no relacionales
(MongoDB, Cassandra) y notificaciones de cambio de esquema en tiempo real.

---

*Esta página es planificación (`informativo-libre`): orientativa y sujeta a cambios. La fuente de
verdad de lo ya publicado es el
[CHANGELOG](https://github.com/fmanza/util_bbdd/blob/main/CHANGELOG.md).*
