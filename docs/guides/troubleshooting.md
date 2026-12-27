# Troubleshooting — util_bbdd

## 1. Objetivo

Diagnosticar y resolver los errores más frecuentes de conexión, pool, drivers y operaciones bulk en `util_bbdd`.

## 2. Requisitos Previos

- `util_bbdd` instalado y el driver del motor configurado (ver [Guía de Instalación](../installation.md))
- Acceso al log de Python habilitado (`logging.basicConfig(level=logging.DEBUG)`) para diagnóstico de errores de pool y conexión

## 3. Pasos

### Habilitar logging de diagnóstico

```python
import logging
logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s %(name)s %(levelname)s %(message)s",
)
```

### Verificar conexión básica antes de ejecutar operaciones

```python
from util_bbdd import SyncDatabaseManager

try:
    mgr = SyncDatabaseManager("postgresql", conn_params)
    mgr.get_database_version()
    print("Conexión OK")
    mgr.close()
except Exception as e:
    print(f"Error de conexión: {e}")
```

### Aumentar tamaño del pool para errores de concurrencia

Los parámetros de pool van en `conn_params` y dependen del motor (desde 8.0.0 PostgreSQL admite `pool_size`,
`max_overflow`, `pool_timeout`, `pool_recycle` y `max_idle`; un parámetro que el motor no tiene da
`CONNECTION_PARAM_UNKNOWN`; la lista de cada motor la da `get_connection_spec(db_type)`; tabla por motor en la
[guía async](async_guide.md#paso-3-configurar-el-pool-segun-el-workload)):

```python
manager = SyncDatabaseManager(
    db_type="postgresql",
    conn_params={
        "host": "...", "database": "...", "user": "...", "password": "...",
        "pool_size": 20,
        "pool_timeout": 60,
    },
)
```

## 4. Verificación

```bash
# Verificar que el driver del motor está instalado
python -c "import psycopg; print('psycopg OK')"     # PostgreSQL (psycopg 3; async: asyncpg)
python -c "import mariadb; print('mariadb OK')"      # MariaDB (Connector/Python)
python -c "import pymysql; print('pymysql OK')"      # MySQL
python -c "import pymssql; print('pymssql OK')"      # SQL Server (por defecto; o pyodbc)

# Verificar conectividad básica con util_bbdd
python -c "
from util_bbdd import SyncDatabaseManager
with SyncDatabaseManager('sqlite', {'database': ':memory:'}) as m:
    print('util_bbdd OK:', m.get_tables())
"
```

## 5. Variantes y Solución de Problemas

| Error / Síntoma | Causa probable | Solución |
|---|---|---|
| `PoolTimeoutError` (pool sync de PostgreSQL, MySQL, SQL Server u Oracle; pool async de PostgreSQL, MariaDB, MySQL, SQL Server u Oracle) | Pool agotado durante `pool_timeout` segundos: más hilos o corrutinas que conexiones, o consultas lentas que las retienen | Aumentar `pool_size` o `pool_timeout`; optimizar las consultas lentas; en async, limitar la concurrencia con `asyncio.Semaphore(n)`. Hasta el hotfix B2 (2026-12-17), Oracle sync y los pools async esperaban sin límite |
| `ConnectionError` al crear el manager (con pool, `PoolOpeningError`; hasta 10.7.0, `DatabaseConfigurationError`) | Servidor no alcanzable, credenciales incorrectas, listener apagado | Verificar host/port/credenciales; probar la conectividad de red con el puerto |
| `TypeError: BulkCrud.__init__() got an unexpected keyword argument 'chunk_size'` (o `ParallelBulkLoader` con `max_workers`, `audit_csv_path`…) | Código escrito para 2.x: desde 3.0.0 las opciones de `BulkCrud` y `ParallelBulkLoader` van en paquetes | Pasar las opciones en su paquete, p. ej. `BulkCrud(engine, batch=BatchOptions(chunk_size=5_000))`; tabla de equivalencias en [Migración a la API 3.0](api_3_0_migration.md) |
| `InvalidDatabaseType` | `db_type` escrito incorrectamente | Usar exactamente: `mariadb`, `mysql`, `oracle`, `postgresql`, `sqlite`, `hsqldb`, `sqlserver` |
| `No module named 'psycopg'` | Driver no instalado en el entorno virtual activo | Instalar el extra `postgresql` en el entorno virtual correcto: `pip install "util_bbdd[postgresql] @ git+https://github.com/fmanza/util_bbdd.git@v9.0.1"` (los managers usan psycopg 3, no `psycopg2`) |
| `CERT_E_CN_NO_MATCH` con `tls_mode="verify-ca"` en MariaDB sync | El hostname de conexión no figura en el certificado. MariaDB Connector/Python no tiene `ssl_verify_identity`: verifica CA y hostname a la vez (límite del driver) | Conectar con un nombre o IP que esté en el certificado (ver [Guía: Conexión § TLS](connection_guide.md#tls-tls_mode)) |
| `CONNECTION_TLS_MODE_UNSUPPORTED` | El driver no cumple ese `tls_mode` (`verify-full` con MariaDB sync o pymssql) o, en Oracle, el `dsn` no usa TCPS, desactiva `SSL_SERVER_DN_MATCH` o es un alias que no se puede comprobar (10.2.0) | Un modo de `supported`, `driver="pyodbc"` en SQL Server o un `dsn` con `tcps://` en Oracle (ver [Guía: Conexión § TLS](connection_guide.md#tls-tls_mode)) |
| `READ_ONLY_NOT_A_QUERY` (Oracle) | Una sentencia que no es `SELECT` ni `WITH` con `read_only=True` (10.2.0): el DDL y el PL/SQL se confirman aunque la transacción sea de solo lectura | Quitar `read_only=True` si la sentencia tiene que escribir |
| `READ_ONLY_PENDING_CHANGES` | `read_only=True` con cambios sin confirmar en la misma conexión (`use_pool=False` o SQLite). Antes se deshacían sin aviso | `commit()` o `rollback()` antes, u otro manager para la consulta (ver [Consultas de solo lectura](../api/query_execution.md#cambios-sin-confirmar-en-la-misma-conexion)) |
| SQLite: `BulkCrud` da `FOREIGN KEY constraint failed` desde la 11.0.0 | El Engine comprueba las claves foráneas, como ya hacía el manager | Cargar antes las filas referenciadas y corregir las huérfanas, que se encuentran con `PRAGMA foreign_key_check`. Para no comprobarlas, ver [Guía: Conexión](connection_guide.md#sqlite-claves-foraneas) |
| SQLite: un volcado deja la tabla en `error` con `FOREIGN KEY constraint failed` al vaciarla | Una tabla que no se vuelca apunta a sus filas | Incluirla en el volcado (ver [Destino SQLite](../api/dump.md#destino-sqlite-1100)) |
| `cannot insert multiple commands into a prepared statement` (PostgreSQL) o error de sintaxis tras el `;` (MySQL y MariaDB) | Varias sentencias separadas por `;` en una consulta con `read_only=True` (10.2.0) | Una llamada por sentencia |
| SQL Server con `use_pool=True`: desde 10.2.0, lo escrito sin `commit()` no se guarda | El pool hace `rollback()` al devolver la conexión; antes lo confirmaba el siguiente `commit()` de otro uso | Llamar a `commit()` en la misma conexión antes de devolverla |
| `Oracle async no admite oracle_client_mode='thick'` (10.2.0) | python-oracledb solo es asíncrono en modo thin; antes se usaba thin sin avisar | El manager sync, o quitar el parámetro con Oracle 12.1 o posterior |
| PostgreSQL o SQL Server async: la conexión falla a los 10 o 20 s (10.2.0) | El pool conecta con `connect_timeout`; antes, con `pool_timeout` (30 s) | Subir `connect_timeout` |
| MySQL o MariaDB async: `El servidor no ha completado la conexión en N s (connect_timeout)` | El servidor, o un proxy, acepta la conexión y no contesta a tiempo; antes la espera no tenía límite | Comprobar el servidor o el proxy; si solo es lento, subir `connect_timeout` |
| Contraseña incorrecta desde 10.2.0 | Se guardó con espacios al principio o al final, que ya no se quitan | Corregir la contraseña guardada |
| `CONNECTION_TLS_FILES_UNUSED` (11.0.0; antes, un aviso en el log) | El `tls_mode` no usa ese fichero o no valida el servidor | Indicar `verify-ca` o `verify-full` (ver [Guía: Conexión § TLS](connection_guide.md#tls-tls_mode)) |
| `CONNECTION_PARAM_RENAMED` / `CONNECTION_PARAM_REMOVED` | `conn_params` con nombres de 7.x | `migrate_conn_params` (ver [Migración a la API 8.0](api_8_0_migration.md)) |
| `CONNECTION_PARAM_UNKNOWN` | Desde 8.0.0 un parámetro que el motor no tiene (una errata, o `encoding_errors` en MariaDB) se rechaza en lugar de descartarse; el mensaje lista los válidos | Corregir el nombre; la lista completa la da `get_connection_spec(db_type)` |
| `CONNECTION_PARAMS_ONE_OF` (Oracle) | Ninguno o más de uno de `dsn`, `service_name` y `sid` | Dejar exactamente uno |
| `CONNECTION_PARAM_REQUIRES` | Falta un parámetro que otro exige: `oracle_client_path` con `oracle_client_mode="thick"`, o `tls_ca` con `tls_mode="verify-full"` en MySQL | Añadir el parámetro que indica `params` |
| `CONNECTION_PARAM_NOT_APPLICABLE` (Oracle) | `tls_ca` o `tls_mode="verify-ca"` con `oracle_client_mode="thick"`: solo valen en modo thin (8.1.0) | En thick, la CA va en el wallet de `sqlnet.ora`; o usar el modo thin |
| `CONNECTION_INIT_COMMAND_CONFLICT` (MariaDB) | `init_command` propio junto con `query_timeout` o `lock_timeout` (8.1.0) | Quitar uno de los dos o poner los tiempos en el propio `SET` (ver [Guía: Conexión](connection_guide.md#mysql-y-mariadb-query_timeout-y-lock_timeout)) |
| `QueryTimeoutError` en MySQL/MariaDB (errores 3024 / 1969) | El `query_timeout` de la conexión o el `timeout=` de `execute_custom_result` cortó la consulta en el servidor (8.1.0). En MySQL solo corta `SELECT`; en MariaDB, cualquier sentencia, también cargas | Subir o quitar `query_timeout` (0 = sin límite) en las conexiones que cargan o vuelcan datos |
| `LOCALE_UNSUPPORTED` / `READINESS_PURPOSE_INVALID` en `get_engine_readiness` o `assess` | `locale` distinto de `es`/`en`, o `purpose` distinto de `read`/`write`/`bulk` | Usar un valor admitido (ver [EngineReadinessAdvisor](../api/engine_readiness_advisor.md)) |
| `pyodbc.Error: ('IM002'...)` SQL Server | ODBC driver nativo no instalado en el SO | Instalar Microsoft ODBC Driver for SQL Server (ver installation.md) |
| `Lost connection to server` MariaDB bulk | `max_allowed_packet` del servidor es insuficiente | Reducir el tamaño de lote a 500 (`BulkCrud(engine, batch=BatchOptions(chunk_size=500))`; en el volcado, `DumpConfig(chunk_size=500)`) o aumentar `max_allowed_packet` en el servidor |
| Volcado a MariaDB/MySQL: constraints «Sin verificar» (`unverified`) con `Lost connection to server during query` | Con `validate_fks_after` (por defecto), cada FK se comprueba con un `NOT EXISTS` que recorre la tabla hija entera sin devolver nada hasta acabar; en tablas de millones de filas supera el `read_timeout` de la conexión (30 s por defecto) y el driver corta. Hasta 9.2.0, las FK siguientes quedaban también `unverified` («Can't reconnect until invalid transaction is rolled back») | Los datos están cargados y las FK siguen definidas: solo falta comprobar huérfanos. Subir `read_timeout` en `conn_params` del destino (p. ej. 600) para el volcado, o lanzar a mano `SELECT 1 FROM hija c WHERE c.col IS NOT NULL AND NOT EXISTS (SELECT 1 FROM padre p WHERE p.pk = c.col) LIMIT 1` (sin filas = sin huérfanas) |
| `ORA-24816: Expanded non LONG bind data supplied after actual LONG or LOB column` (Oracle 11.2, modo thick) | Oracle 11 no admite un texto ligado por tipo (`NVARCHAR2`, `CHAR`, `NCHAR`) detrás de un `CLOB`/`NCLOB`/`BLOB` de más de 4000. Desde 9.3.0 `BulkCrud` (y el volcado) ponen los LOB al final del INSERT y del `SET` del UPDATE; sigue pasando en el UPDATE de una columna LOB cuando la PK es `NVARCHAR2`, `CHAR` o `NCHAR` (el `WHERE` va detrás del `SET`) | Actualizar a 9.3.0. Para ese UPDATE no hay otro orden posible: borrar y volver a insertar esas filas (`bulk_delete_from_df` + `bulk_insert_from_df`; el INSERT sí funciona), si sus FK lo permiten, o usar Oracle 12 o posterior, que no tiene la restricción |
| Con `RejectOptions(on_error="isolate")` en Oracle 11 y una columna `CLOB`/`BLOB`, se rechazan con `ORA-03106: fatal two-task communication protocol error` filas que eran buenas (las que siguen a una errónea del lote) | Oracle 11.2 devuelve `ORA-03106` en `batcherrors` para las filas que siguen a un error cuando el INSERT lleva un LOB | Actualizar a 9.3.0: si `batcherrors` devuelve `ORA-03106`, `BulkCrud` deshace el lote y aísla sus filas por bisección; solo se rechazan las erróneas |
| Oracle 11: un volcado con el mismo schema en origen y destino termina bien y deja las tablas vacías (`truncate_target=True`) | De 9.6.0 a 9.9.0, la comprobación de que origen y destino son la misma tabla fallaba en Oracle 11 (`ORA-02003`) y se daban por servidores distintos | Actualizar a 9.9.1: se rechaza con `DUMP_SAME_SOURCE_AND_TARGET` antes de escribir |
| Registro `WARNING`: «No se pudo comprobar si origen y destino son el mismo servidor» | Falló la consulta de comprobación. Se dan por distintos: no hay copia en el servidor ni se detecta un volcado sobre la misma tabla | Comprobar que origen y destino no son el mismo schema antes de vaciar el destino |
| Oracle 11: con `disable_indexes="all"`, el índice de la PK sale en `index_results` como `skipped` | Oracle 11 deja `ALL_CONSTRAINTS.INDEX_OWNER` vacío, y el índice de la PK se tomaba también por un índice único suelto. Con un origen Oracle 11, `migrate` lo copiaba además como índice único y `doc` lo mostraba como índice normal | Actualizar a 9.3.0 |
| Índice único `skipped` con `DBMS_METADATA.GET_DDL falló: ORA-39212: installation error: XSL stylesheets not loaded correctly` (u `ORA-06502`) | `DBMS_METADATA` no está instalado entero: las imágenes «slim» de Oracle XE 11 no traen `$ORACLE_HOME/rdbms/xml/xsl`. Sin el DDL, `disable_indexes="all"` no toca el índice (se mantiene durante la carga) | Usar una instalación completa o, como `SYS`, `EXEC DBMS_METADATA_UTIL.LOAD_STYLESHEETS` si los ficheros existen. La carga funciona igual, con el índice activo |
| MariaDB con `use_pool=True`: desde 10.1.0, lo escrito sin `commit()` no se guarda | El pool cumple ahora `autocommit=False`; antes solo en el primer uso de cada conexión | Llamar a `commit()` o poner `autocommit=True` en `conn_params` (ver [Guía: Conexión § 6](connection_guide.md#6-parametros-especiales-de-mariadb-init_command-y-encoding_errors)) |
| `BULK_INCOMPLETE_PRIMARY_KEY` / `BULK_KEY_NOT_A_NUMBER` (10.1.0) | Al DataFrame le falta una columna de la clave primaria, o una clave no es un número y la PK sí | Añadir la columna o corregir el dato: antes se cambiaban o borraban filas que no se habían pedido (ver [BulkCrud](../api/bulk_crud.md#que-fila-corresponde-a-una-clave-1010)) |
| Aparece `<expresión>` en el DDL, la documentación, los avisos de `migrate` o el script de `comparar` con SQL Server (10.4.0) | El usuario no tiene permiso `VIEW DEFINITION`: se sabe que hay un `DEFAULT`, una columna calculada, un `CHECK` o un índice filtrado, pero no su texto. Hasta la 10.3.0 se perdían sin avisar | `GRANT VIEW DEFINITION ON SCHEMA::dbo TO usuario`. Un `DEFAULT` enlazado con `sp_bindefault` sale así con cualquier usuario |
| `comparar` da por eliminadas tablas, vistas o rutinas que existen (hasta 10.4.0), o las lista en `not_compared` como `OBJECTS_NOT_VISIBLE` (10.5.0) | El usuario de uno de los lados no tiene permisos para verlas, y el catálogo no avisa. No ejecutes un script generado así con una versión anterior: puede llevar su `DROP` | Actualizar a 10.5.0 y conceder los permisos de [Comparar esquemas](comparator.md#permisos-para-compararlo-todo) |
| `type "geometry" does not exist` al ejecutar en PostgreSQL un plan con origen SQL Server (10.4.0) | `geography` y `geometry` se crean como `GEOMETRY`, que es de PostGIS. Hasta la 10.3.0 se creaban como `TEXT` | `CREATE EXTENSION postgis` en el destino, o `column_overrides` con otro tipo |
| `DatabaseOperationError` en una consulta de Oracle que antes daba `""` (10.4.0) | No se pudo leer un LOB, p. ej. un `BFILE` cuyo fichero no existe. Antes la celda llegaba vacía, sin error | Corregir el origen del dato, o no pedir esa columna |
| `BULK_REPEATED_TARGET` o `BULK_AMBIGUOUS_COLUMN` en una carga que antes terminaba (10.6.0) | Varias columnas del `DataFrame` van a la misma de la tabla, o una coincide con varias que solo difieren en mayúsculas. Antes se perdía un valor sin avisar | Dejar una sola columna, con el nombre exacto de la tabla |
| `DUMP_COLUMN_COLLISION` al volcar (10.6.0) | Las columnas del origen y del destino solo difieren en mayúsculas y no se sabe cuál va a cuál. No se ha tocado el destino | Poner los mismos nombres en los dos lados. En Oracle, si la tabla tiene `"nombre"` y `NOMBRE`, cambiar uno o excluir la tabla (10.7.0) |
| `RuntimeError: Ya hay una bulk_session() abierta` (10.6.0) | Hay una sesión dentro de otra de la misma `BulkCrud`. Antes, parte de los datos se guardaba aunque la exterior fallara | Usar una sola sesión |
| `Server has gone away` MariaDB | Conexión ociosa cerrada por el servidor | Usar `SyncDatabaseManager.get_sqlalchemy_engine()` que incluye `pool_pre_ping=True` |
| `UnicodeDecodeError: 'latin1' codec can't decode...` MariaDB | Servidor configurado en `latin1` pero cliente intenta leer UTF-8 de `information_schema` | Verificar `init_command` (por defecto `SET NAMES utf8mb4`) en `conn_params` y, con charset mezclado, `catalog_charset_mode="convert"` (ver [Guía: Conexión § 6](connection_guide.md#6-parametros-especiales-de-mariadb-init_command-y-encoding_errors)); activo por defecto desde v0.35.0 |
| `PythonFinalizationError` al cerrar | Conexiones no cerradas explícitamente | Usar `with SyncDatabaseManager(...) as m:` o llamar `manager.close()` explícitamente |
| `InterfaceError: Lost connection` durante INSERT MariaDB | `chunk_size` demasiado alto para columnas TEXT/JSON extensas | Reducir el tamaño de lote a 100–500 para tablas con columnas `TEXT`, `BLOB` o `JSON` (`BatchOptions(chunk_size=…)` en `BulkCrud`; `DumpConfig(chunk_size=…)` en el volcado) |
| `graphviz.ExecutableNotFound` al generar grafos | Binarios de Graphviz (`dot`) no en el PATH | Instalar Graphviz del sistema (`apt install graphviz` / `brew install graphviz`) |
| `ImportError` al crear `GraphvizRelationshipGraphExt` | Falta el paquete `graphviz` de Python | Instalar el extra `analysis`. Para diagramas sin Graphviz, la documentación Markdown usa `MermaidRelationshipGraph` |
| El sitio de la documentación Markdown muestra el texto `erDiagram` en lugar del diagrama | Sin Internet: Zensical carga Mermaid de `unpkg.com` | `imprimir["markdown"]["mermaid_js"]` con un `mermaid.min.js` local (ver [Guía: Documentación Markdown](markdown_documentation_guide.md#33-publicar-con-zensical)) |
| `DocumentationConfigError: markdown.trace_map (...) no es válido` | Errata (`requirement`), sección o tipo incorrectos en el mapa de trazabilidad | El mensaje lista todos los errores con su ruta; campos admitidos: `code`, `functional`, `technical`, `requirements`, `tags`, `notes` y, en tablas, `columns` |
| `DocumentationConfigError: markdown.previous: la generación anterior es de otro motor` | `previous` apunta a la documentación de otro motor | Compara generaciones del mismo motor; entre motores, `SchemaComparator` |
| Aviso «`UTIL_BBDD_TYPE_ENGINE` se ignora» al crear `MigrationPlanner`, o un tipo de columna distinto desde 9.3.0 | La variable del motor de tipos anterior sigue definida (se retiró en 9.4.0); o un caso en el que el motor de tipos nuevo no da lo mismo que el anterior | Quitar la variable. Si un tipo difiere, informar del caso (origen, tipo y opciones); para el DDL de antes, fijar 9.2.1 (ver [Migración DDL § 5.1](ddl_migration_guide.md#51-motor-de-tipos)) |
| `ValueError` en `MigrationPlanner.plan(..., table_filter=...)` o `DumpError` con `DumpConfig.table_filter` | Ningún patrón casa con una tabla (ni vista, en la migración) del schema | Revisar los patrones *glob* (`*`, `?`, `[ABC]`; sin distinguir mayúsculas) contra los nombres reales; ver [Migración DDL](ddl_migration_guide.md) y [Volcado](dump_guide.md) |
| `ValueError` al crear `DumpConfig` con `tables` y `table_filter` | Las dos formas de elegir tablas son incompatibles | Usar solo una: lista explícita (`tables`) o patrones (`table_filter`) |
| `errno 150 "Foreign key constraint is incorrectly formed"` al ejecutar un plan en MariaDB | La tabla referenciada no está en el destino, o su columna tiene otro tipo o collation | `plan.check_target(target).missing_references` lo dice antes; `StatementFailure.detail`, después. `execute(skip_missing_references=True)` omite esas claves (10.0.0; ver [Migración DDL](ddl_migration_guide.md#claves-a-tablas-que-el-plan-no-crea-1000)) |
| Aviso `FK_OUTSIDE_FILTER` en el plan de migración y el `ALTER TABLE ... FOREIGN KEY` falla en el destino | La FK apunta a una tabla que el filtro deja fuera y que aún no existe en el destino | Crear antes esa tabla en el destino o incluirla en el filtro (`MigrationPlan.frontier` lista las candidatas) |
| `zensical build` falla con `TypeError: Highlight.__init__() missing 1 required positional argument: 'md'` | `mkdocstrings` antiguo (p. ej. 1.0.4) con `pymdown-extensions` 13 | Reinstalar el extra `docs`, que pide `mkdocstrings[python]>=1.0.8`, o `pip install -U "mkdocstrings[python]"` |

Catálogo completo de códigos de error (`code`, excepción, `params` y `category`): [Códigos de error](../api/error_codes.md).
