# Guía: Conexión y drivers por motor

## 1. Objetivo

Conectar `util_bbdd` a cada motor soportado: qué driver hace falta, qué claves espera el diccionario
`conn_params` de cada motor y cómo abrir un manager **síncrono** o **asíncrono**. Es un how-to
operativo que complementa la [Instalación](../installation.md) (centrada en instalar el paquete y los
drivers) y la guía profunda de [drivers PostgreSQL](postgresql_driver_guide.md).

Motores conectables mediante los managers: **PostgreSQL, MariaDB/MySQL, Oracle, SQL Server, SQLite y
HSQLDB**. HSQLDB solo dispone de modo **síncrono** (sus factorías async lanzan error explícito).

## 2. Requisitos Previos

- Python 3.15+ con `util_bbdd` instalado.
- El driver del motor instalado (ver tabla en §3.1 y [Instalación §3](../installation.md)).
- Datos de conexión del motor (host/puerto/servicio/fichero según el caso) y credenciales.
- El `conn_params` se aporta **externamente**: la librería valida `db_type` y los parámetros, pero
  no persiste secretos.

## 3. Pasos

### 3.1 Instalar el driver del motor

| Motor (`db_type`) | Driver sync | Driver async | Instalación |
|---|---|---|---|
| `postgresql` | `psycopg` (v3) + `psycopg-pool` | `asyncpg` | extra `postgresql` |
| `mariadb` | `mariadb` (MariaDB Connector/Python) | `aiomysql` | extra `mariadb` |
| `mysql` | `pymysql` | `aiomysql` | extra `mysql` |
| `oracle` | `oracledb` | `oracledb` | extra `oracle` |
| `sqlserver` | `pymssql` (por defecto) / `pyodbc` / `mssql_python` (9.3.0) | `aioodbc` | `pip install pymssql` o `pip install pyodbc`; `mssql_python`: extra `sqlserver-mssql-python`; async: `pip install aioodbc`. `pyodbc` y `aioodbc` necesitan el ODBC Driver de Microsoft; `mssql_python` trae el suyo |
| `sqlite` | `sqlite3` (stdlib) | `aiosqlite` | `pip install aiosqlite` |
| `hsqldb` | `jaydebeapi` | N/A (sin async) | `pip install jaydebeapi` + Java |

Un extra se instala desde el repositorio (no está en PyPI):
`pip install "util_bbdd[postgresql] @ git+https://github.com/fmanza/util_bbdd.git@v9.0.1"`.

Para saber qué drivers del motor hay en el entorno y qué operaciones admite (v4.6.0):

```python
from util_bbdd.connection import get_driver_status, get_engine_capabilities

print(get_driver_status("sqlserver"))  # (DriverStatus(name='pymssql', installed=True), ...)
print(get_engine_capabilities("hsqldb").bulk)  # False: sin dialecto de SQLAlchemy
```

La ficha del motor (`SyncDatabaseManager.get_db_type_info_static(db_type)`) trae `default_driver` desde v4.6.0: el
driver predeterminado con la misma forma en todos los motores (`name`, `pip_package`, `install_command`,
`system_requirements`…). `driver_info` no cambia: en SQL Server sigue siendo la lista de opciones (`pymssql`, `pyodbc` y, desde 9.3.0,
`mssql_python`).

Cada parámetro tiene una clase (`kind` de cada parámetro en `get_connection_spec`, 8.0.0): `secret` (`password`), `host`,
`port`, `path` (certificados, socket, JAR, el fichero de SQLite), `blocked` (`init_command`, que ejecuta SQL al
conectar) o `plain`. Una aplicación que deja a sus usuarios configurar conexiones puede usarla para cifrar los
secretos, confinar las rutas y filtrar los destinos de red:

```python
from util_bbdd.connection import ConnectionParamsManager

ConnectionParamsManager.param_kinds("oracle")  # {'user': 'plain', 'password': 'secret', 'dsn': 'host', ...}
```

`get_database_info()` de los dos managers devuelve `connection_params` con los secretos enmascarados (`"***"`) desde
v4.6.0; `ConnectionParamsManager.redact_secrets(db_type, conn_params)` hace lo mismo con cualquier `conn_params`.

### 3.2 Construir `conn_params` del motor

Cada motor exige un conjunto mínimo de claves (ver referencia completa en §5):

```python
# PostgreSQL
pg = {"host": "localhost", "port": 5432, "user": "app",
      "password": "<reemplazar>", "database": "ventas"}

# MariaDB (db_type="mariadb") y MySQL (db_type="mysql"): mismas claves
maria = {"host": "localhost", "port": 3306, "user": "app",
         "password": "<reemplazar>", "database": "ventas"}
my = {"host": "localhost", "port": 3306, "user": "app",
      "password": "<reemplazar>", "database": "ventas"}

# Oracle  (user + password + UNO de: service_name | sid | dsn)
ora = {"host": "ora-host", "port": 1521, "service_name": "ORCLPDB1",
       "user": "hr", "password": "<reemplazar>"}

# SQL Server  (driver pymssql por defecto; con pyodbc, sin odbc_driver, el ODBC Driver más reciente instalado)
ss = {"host": "localhost", "port": 1433, "user": "sa",
      "password": "<reemplazar>", "database": "ventas",
      "driver": "pymssql"}

# SQLite  (solo ruta al fichero)
lite = {"database": "data/app.db"}
```

### 3.3 Abrir el manager (sync o async)

Usa el manager como **context manager** para garantizar el cierre. Pasa `db_type` y `conn_params`:

```python
from util_bbdd.managers import SyncDatabaseManager

with SyncDatabaseManager(db_type="postgresql", conn_params=pg) as db:
    row = db.execute_custom_one("SELECT 1")
    print(row)
```

Equivalente asíncrono (no aplicable a HSQLDB):

```python
from util_bbdd.managers import AsyncDatabaseManager

async with AsyncDatabaseManager(db_type="postgresql", conn_params=pg) as db:
    row = await db.execute_custom_one("SELECT 1")
```

## 4. Verificación

Una conexión correcta ejecuta una consulta trivial sin lanzar excepción:

```python
with SyncDatabaseManager(db_type="oracle", conn_params=ora) as db:
    # Oracle requiere FROM DUAL; el resto de motores aceptan "SELECT 1"
    assert db.execute_custom_one("SELECT 1 FROM DUAL") is not None
print("Conexión OK")
```

Si `db_type` no es válido, la librería lanza `InvalidDatabaseType` **antes** de conectar. Si el
driver no está instalado, el manager síncrono lanza `DriverError` (ver §5); el asíncrono falla al conectar. Un fallo de credenciales o red aparece al
abrir el manager, y se captura con `ConnectionError`. Con pool (lo habitual, `use_pool=True`) la clase concreta es `PoolOpeningError`
(10.8.0). Desde 11.0.0 ya no es `DatabaseConfigurationError`.

## Saber si dos conexiones van a la misma base (9.5.0)

`target_identity(db_type, conn_params)` da el motor, el servidor, el puerto y la base de una conexión, normalizados y sin
usuario ni contraseña. No conecta. Dos conexiones a la misma base con distinto usuario dan la misma identidad.

```python
from util_bbdd.connection import target_identity

first = target_identity("postgresql", {"host": "DB", "database": "ventas", "user": "ana"})
second = target_identity("postgresql", {"host": "db", "port": 5432, "database": "ventas", "user": "luis"})
assert first == second
print(first.fingerprint())  # SHA-256: para compararla o guardarla sin mostrar el servidor
```

Compara los parámetros, no los servidores: una IP y su nombre, o dos nombres DNS de la misma máquina, dan identidades
distintas.

## 5. Variantes y Solución de Problemas

### Referencia de `conn_params` por motor

Desde 8.0.0 los nombres son comunes a todos los motores (`tls_mode`, `tls_ca`, `connect_timeout`, `query_timeout`,
`lock_timeout`, `pool_recycle`…) y un nombre desconocido o de 7.x se rechaza con `InvalidArgumentError`
(`CONNECTION_PARAM_UNKNOWN`, `CONNECTION_PARAM_RENAMED` o `CONNECTION_PARAM_REMOVED`). El catálogo completo, con tipo,
valor por defecto, `kind` y textos en español o inglés, lo da `get_connection_spec(db_type, locale=...)`; para traducir
un diccionario de 7.x, `migrate_conn_params` ([Migración a la API 8.0](api_8_0_migration.md)).

| Motor | Claves requeridas | Opcionales habituales |
|---|---|---|
| `postgresql` | `host`, `user`, `password`, `database` | `port`=5432, `schema` (→ `search_path`; nombres sin comillas separados por comas), `tls_mode`=`prefer` + `tls_ca`/`tls_cert`/`tls_key`, `connect_timeout`, `query_timeout`, `lock_timeout`, `application_name`, `keepalives`, pool (`pool_size`, `max_overflow`, `pool_timeout`, `pool_recycle`, `max_idle`) |
| `mariadb` | `host`, `user`, `password`, `database` | `port`=3306, `unix_socket`, `charset`=utf8mb4, `init_command`=`"SET NAMES utf8mb4"`, `catalog_charset_mode`=`"auto"`, `autocommit`, `connect_timeout`, `read_timeout`, `write_timeout`, `query_timeout`, `lock_timeout` (ver [tiempos](#mysql-y-mariadb-query_timeout-y-lock_timeout)), pool, `tls_mode`=`disable` + `tls_ca`/`tls_cert`/`tls_key` (ver [TLS](#tls-tls_mode)) |
| `mysql` | `host`, `user`, `password`, `database` | `port`=3306, `unix_socket`, `charset`, `autocommit`, `connect_timeout`, `read_timeout`, `write_timeout`, `query_timeout`, `lock_timeout` (ver [tiempos](#mysql-y-mariadb-query_timeout-y-lock_timeout)), pool, `tls_mode`=`prefer` + `tls_ca`/`tls_cert`/`tls_key` (`verify-full` exige `tls_ca`) |
| `oracle` | `user`, `password` + **uno de** `service_name` / `sid` / `dsn` | `host`=localhost, `port`=1521, `tls_mode`=`disable` (TCPS), `tls_ca` (thin; 8.1.0), `connect_timeout`, `query_timeout`, `oracle_client_mode` (`thin`/`thick`), `oracle_client_path` (con `thick`), pool, `schema` (owner por defecto de los metadatos; sin él, el usuario; no cambia `CURRENT_SCHEMA`) |
| `sqlserver` | `host`, `user`, `password`, `database` | `port`=1433, `schema`=`dbo`, `driver` (`pymssql`/`pyodbc`/`mssql_python`), `odbc_driver` (pyodbc; sin indicarlo, el «ODBC Driver NN for SQL Server» más reciente instalado y, si no hay ninguno, el 17), `tls_mode`=`prefer`, `connect_timeout`, `query_timeout`, `charset`, `use_mars` (pyodbc/aioodbc), pool |
| `sqlite` | `database` (ruta al fichero) | `lock_timeout`=5, `isolation_level` (`""`/`DEFERRED`/`IMMEDIATE`/`EXCLUSIVE`) |
| `hsqldb` | `user`, `jdbc_url`, `jdbc_jar` | `password`, `jdbc_driver`, `connection_properties` (propiedades JDBC). Sin Engine de SQLAlchemy ni pool: conexión nativa única |

Detalles comunes (10.2.0):

- Un parámetro opcional con `None` o texto en blanco toma su valor por defecto.
- La contraseña se envía tal cual, con sus espacios. Solo se quitan los saltos de línea finales, habituales en los ficheros
  de secretos.
- `connect_timeout` limita la conexión con el servidor y `pool_timeout`, la espera de una conexión libre del pool. En
  PostgreSQL, `connect_timeout=0` es «sin límite».
- En MySQL y MariaDB async, `connect_timeout` cubre la conexión completa, incluida la autenticación. Al crear
  un pool, que abre sus conexiones una detrás de otra, el límite es `connect_timeout` × `pool_size`.
  En Oracle async solo cubre la conexión de red con cada dirección: si el servidor la acepta y no contesta, la espera no tiene límite.
- En PostgreSQL sync, con pool o sin él, `host` admite varios servidores separados por comas (`"h1,h2"`, con el mismo
  `port`) y la ruta de un socket.

### Problemas frecuentes

| Escenario / Error | Causa probable | Solución |
|---|---|---|
| `No module named 'psycopg'` / `'mariadb'` / `'pymysql'` | Driver no instalado | Instalar el extra `postgresql` / `mariadb` / `mysql` (ver §3.1) |
| MySQL 8 contra servidor MySQL con `db_type="mariadb"` | Funciona: el conector de MariaDB también conecta con MySQL | Para usar PyMySQL y el catálogo de MySQL, `db_type="mysql"` |
| `pyodbc.Error: ('IM002'...)` | ODBC driver de SQL Server no instalado en el SO | Instalar el [Microsoft ODBC Driver](https://learn.microsoft.com/en-us/sql/connect/odbc/download-odbc-driver-for-sql-server); usar `pymssql` si no es posible |
| `DPI-1047: Cannot locate a 64-bit Oracle Client library` | Modo thick (`oracle_client_mode="thick"`) sin Oracle Instant Client localizable | Indicar `oracle_client_path`, o usar el modo thin (por defecto), que no necesita Instant Client |
| MySQL async con TLS en Windows: `Can't connect to MySQL server` (`SSLWantReadError`) | aiomysql no negocia TLS con el `ProactorEventLoop` por defecto de Windows (también sin util_bbdd) | `asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())` antes de crear el loop |
| `tls_mode='require' pero la sesión pymssql no va cifrada` | El FreeTDS de pymssql (p. ej. el wheel de Windows) acepta `require` y no cifra | `driver="pyodbc"` con ODBC Driver 17/18 (`Encrypt=yes`) |
| `InvalidArgumentError` con `code="CONNECTION_PARAM_RENAMED"` | Nombre de parámetro de 7.x (`sslmode`, `sql_server_driver`, `encryption`…) | Usar el nombre que indica `replacement` o pasar el diccionario por `migrate_conn_params` |
| `InvalidArgumentError` con `code="CONNECTION_PARAMS_ONE_OF"` (Oracle) | Falta el identificador de servicio | Añadir `dsn`, `service_name` o `sid` |
| `InvalidArgumentError` con `code="CONNECTION_TLS_MODE_UNSUPPORTED"` | El driver no cumple ese `tls_mode` (p. ej. `verify-full` con MariaDB sync o pymssql) | Elegir uno de los modos de `supported` (ver [TLS](#tls-tls_mode)) |
| `InvalidArgumentError` con `code="CONNECTION_TLS_FILES_UNUSED"` (11.0.0) | Se indica un certificado que el `tls_mode` no usa | Pedir `verify-ca` o `verify-full`, o quitar el certificado (ver [TLS](#tls-tls_mode)) |
| Error async con HSQLDB | HSQLDB no soporta async | Usar `SyncDatabaseManager` (HSQLDB es solo síncrono) |
| `Server has gone away` (MariaDB/MySQL) | Conexión caducada en cargas largas | Obtener el engine con `get_sqlalchemy_engine()` (incluye `pool_pre_ping`) |
| El `schema` PostgreSQL parece ignorado | `schema` no es un parámetro libpq | La librería lo traduce a `options=-c search_path=<schema>` automáticamente |
| `UnicodeDecodeError` en MariaDB al generar documentación | Encoding mismatch: servidor `latin1` vs. cliente `utf8mb4` | Usar `init_command` y `catalog_charset_mode="convert"` (ver §6; `encoding_errors` nunca tuvo efecto y se retiró en 5.0.0) |
| `MetadataError: … SystemError del driver mariadb … fetchrows` con `use_pool=True` y servidor en `latin1` (hasta v0.40.2; el diagnóstico dice `utf8mb4_clean`) | El reset de sesión del pool nativo deshacía `init_command` | Actualizar a v0.40.3 o, en versiones anteriores, `use_pool=False` (ver §6) |
| `ValidationError: … init_command admite una sola sentencia` (o, hasta v0.40.1, `You have an error in your SQL syntax … near 'SET NAMES utf8mb4'`) | `init_command` con varias sentencias separadas por `;` | Un solo `SET` con comas: `SET SESSION character_set_server = utf8mb4, NAMES utf8mb4` (ver §6) |
| `CERT_E_CN_NO_MATCH` (MariaDB sync) con `tls_mode="verify-ca"` | El nombre o la IP de `host` no figura en el certificado del servidor; el conector de MariaDB comprueba también el host salvo con `localhost` | Conectar con un nombre que esté en el certificado (ver [TLS](#tls-tls_mode)) |

### TLS: `tls_mode`

Desde 8.0.0 el cifrado se pide igual en todos los motores: `tls_mode` (`disable`, `prefer`, `require`, `verify-ca`,
`verify-full`) y, para validar, `tls_ca`; `tls_cert` + `tls_key` son el certificado de cliente. `require` cifra sin
validar el certificado; `verify-ca` lo valida contra `tls_ca`; `verify-full` además comprueba el nombre del host. Si el
TLS falla, la conexión falla: no se reintenta sin cifrar. Un modo que el driver no puede cumplir se rechaza al conectar
con `CONNECTION_TLS_MODE_UNSUPPORTED`, que lista los admitidos en `supported`.

| Motor (driver) | Por defecto | Modos | Notas |
|---|---|---|---|
| PostgreSQL (psycopg, asyncpg) | `prefer` | los cinco | Los modos de libpq. `require` con `tls_ca` valida la CA, como `verify-ca` (en async, desde 10.2.0) |
| MySQL (PyMySQL, aiomysql) | `prefer` | los cinco | `verify-full` exige `tls_ca`. `prefer` es lo que hacía PyMySQL 2.x sin opciones: cifra si el servidor lo ofrece, sin validar; `disable` lo apaga |
| MariaDB sync (Connector/Python) | `disable` | `disable`, `require`, `verify-ca` | `verify-ca` comprueba también el host (salvo conectando como `localhost`): el conector no tiene `ssl_verify_identity` |
| MariaDB async (aiomysql) | `disable` | `disable`, `require`, `verify-ca`, `verify-full` | `verify-full` comprueba siempre el nombre del host; sin `tls_ca`, valida con las CA del sistema (10.2.0) |
| SQL Server (pyodbc, aioodbc, mssql_python) | `prefer` | `disable`, `prefer`, `require`, `verify-full` | `require` → `Encrypt=yes;TrustServerCertificate=yes`; `verify-full` → `Encrypt=yes;TrustServerCertificate=no` |
| SQL Server (pymssql) | `prefer` | `disable`, `prefer`, `require` | La validación del certificado la decide FreeTDS (`freetds.conf`); con `require` la librería comprueba que la sesión va cifrada (requiere `VIEW SERVER STATE`; sin él solo avisa) |
| Oracle (python-oracledb) | `disable` | `disable`, `verify-ca` (solo thin), `verify-full` | TCPS. Con `dsn`, todas sus direcciones tienen que usar TCPS y, con `verify-full`, sin `SSL_SERVER_DN_MATCH=OFF`; si no, o si es un alias de `tnsnames.ora` que no se puede comprobar, `CONNECTION_TLS_MODE_UNSUPPORTED` (10.2.0). `tls_ca` (8.1.0) solo en thin; en thick, error: la CA va en el wallet de `sqlnet.ora`. `verify-full` compara el host con el CN y los SAN de tipo DNS del certificado, no con los de IP: conectar por nombre |

```python
conn_params = {"host": "sql.example", "user": "app", "password": "pwd", "database": "ventas",
               "driver": "pyodbc", "odbc_driver": "ODBC Driver 18 for SQL Server", "tls_mode": "verify-full"}
mariadb = {"host": "db.example", "user": "app", "password": "pwd", "database": "ventas",
           "tls_mode": "verify-ca", "tls_ca": "/etc/ssl/mariadb-ca.pem"}
oracle = {"host": "ora.example", "port": 2484, "service_name": "VENTAS", "user": "app", "password": "pwd",
          "tls_mode": "verify-full", "tls_ca": "/etc/ssl/oracle-ca.pem"}  # 8.1.0, modo thin
```

Las rutas de `tls_ca`, `tls_cert` y `tls_key` pueden ser relativas al directorio de trabajo.

**Indicar `tls_ca` no basta para validar el servidor**: hace falta un `tls_mode` que la use. Si no, desde 11.0.0 la
librería da `InvalidArgumentError` con `code="CONNECTION_TLS_FILES_UNUSED"` antes de conectar. El error cita en `files`
todos los ficheros afectados y salta igual en `build_conn_params()`, los managers y los Engine. Entre 10.2.0 y 11.0.0 era
un aviso en el log; el [asesor de motor](performance_readiness_guide.md) lo sigue explicando (comprobación `tls_files`).
Son tres casos:

| Caso | Por qué se rechaza | Solución |
|---|---|---|
| Certificados con `disable`, que es el valor por defecto en MariaDB y Oracle, o con `prefer` en MySQL | No se usarían. La conexión podría ir sin cifrar | `verify-ca` o `verify-full`, según el driver, o quitar los certificados |
| `tls_ca` con `require` en MySQL y MariaDB, o con `prefer` en PostgreSQL | El servidor podría no ser el que dice ser | Lo mismo. En PostgreSQL vale también `require`, que valida la CA |
| `tls_key` sin `tls_cert` | La clave no se usaría | Indicar `tls_cert` o quitar `tls_key` |

`tls_cert` y `tls_key` con `require` se aceptan: identifican al cliente, no al servidor.

### Contraseñas en logs y errores

La librería no registra contraseñas. Desde 10.2.0 las oculta también dentro de la `jdbc_url` (`;password=…`,
`;crypt_key=…`) y de un `dsn` de Oracle (`usuario/clave@…`): en los mensajes de error, en `get_database_info()` y en
`ConnectionParamsManager.redact_secrets()`. Aun así, es preferible pasar la contraseña en `password`: el driver o el
servidor pueden registrar la cadena de conexión por su cuenta.

### MySQL y MariaDB: `query_timeout` y `lock_timeout`

Desde 8.1.0, los dos motores admiten los mismos nombres que PostgreSQL, en segundos y con 0 (por defecto) sin límite.
La librería los fija en la sesión con el `init_command` de la conexión: un solo `SET` con enteros validados, también
en cada conexión nueva del pool y en async.

| Parámetro | MariaDB | MySQL |
|---|---|---|
| `query_timeout` | `max_statement_time`: corta **cualquier** sentencia, también las escrituras (error 1969) | `max_execution_time`: corta solo los `SELECT` (también `FOR UPDATE`); `INSERT`, `UPDATE` y `DELETE` siguen (error 3024) |
| `lock_timeout` | `lock_wait_timeout` (bloqueos de metadatos) e `innodb_lock_wait_timeout` (filas) | Igual que MariaDB (error 1205 en los dos) |

- Un `SLEEP` o `BENCHMARK` cortado por el plazo no da error: devuelve un valor (1 o 0). Para probar el plazo hace falta
  una consulta que trabaje de verdad.
- En MariaDB, un `query_timeout` corto en una conexión que carga o vuelca datos corta la operación a mitad, como
  `statement_timeout` en PostgreSQL: la carga atómica se deshace y la no atómica deja lo ya confirmado.
- En MariaDB no se combina con un `init_command` propio: los dos a la vez dan `InvalidArgumentError` con
  `code="CONNECTION_INIT_COMMAND_CONFLICT"`. Quite uno de los dos o ponga los tiempos en su propio `SET`.
- `execute_custom_result(..., timeout=N, read_only=True)` corta la consulta en el servidor en los dos motores (como en
  PostgreSQL) y lanza `QueryTimeoutError`; al terminar, la sesión vuelve al `query_timeout` de la conexión.
- El informe de readiness lee `innodb_lock_wait_timeout` de la sesión: con `lock_timeout` en la conexión, el aviso
  pide subirlo en la conexión, no en el servidor.

```python
conn_params = {"host": "db", "user": "app", "password": "…", "database": "ventas",
               "query_timeout": 30, "lock_timeout": 10}
# MariaDB: init_command = "SET NAMES utf8mb4, SESSION max_statement_time = 30,
#          SESSION lock_wait_timeout = 10, SESSION innodb_lock_wait_timeout = 10"
```

### 6. Parámetros especiales de MariaDB: `init_command` y `encoding_errors`

A partir de **v0.35.0**, `MariaDBConnectionConfig` incluye dos parámetros que mitigan conflictos de charset
común cuando el servidor está configurado en `latin1` pero queremos usar `utf8mb4`:

#### **`init_command`** (string, default `"SET NAMES utf8mb4"`)

SQL ejecutado en cada conexión sync y de pool (MariaDB Connector/Python). Es siempre `SET NAMES utf8mb4` por
defecto: el conector solo trabaja en utf8mb4 y rechaza otras sesiones (`ProgrammingError: Character set 'latin1' is
not supported`, comprobado con 1.1.14). El conector tampoco admite el parámetro `charset`: la librería no se lo envía;
`charset` (solo letras, dígitos y `_`) lo usa la conexión async (aiomysql). v0.35.6 hacía el valor por defecto
`SET NAMES <charset>`, que impedía conectar con `charset="latin1"`; v0.35.7 lo revierte. En async (aiomysql) el valor
por defecto no se envía (pisaría `charset`), pero desde v0.39.2 uno propio sí: p. ej.
`init_command="SET time_zone = '+00:00'"` se aplica en sync, async y pools.

`init_command` admite **una sola sentencia**: MariaDB no ejecuta varias separadas por `;`. Para fijar varias
variables, usa un solo `SET` con comas:

```python
conn_params = {"host": "localhost", "user": "app", "password": "pwd", "database": "ventas",
               # no: "SET SESSION character_set_server = utf8mb4; SET NAMES utf8mb4;"
               "init_command": "SET SESSION character_set_server = utf8mb4, NAMES utf8mb4"}
```

Desde v0.40.2, varias sentencias lanzan `ValidationError` al crear el manager. Antes fallaban al conectar con un error
de sintaxis del servidor («near 'SET NAMES utf8mb4'») que no nombraba el parámetro. Se admiten un `;` final y los `;`
dentro de comillas.

Con `use_pool=True` (pool nativo `mariadb.ConnectionPool`), desde v0.40.3 `init_command` se ejecuta en **cada**
`get_connection()`: el pool reinicia la sesión al reutilizar una conexión y la devuelve al charset del servidor. Hasta
v0.40.2, con el servidor en `latin1`, la segunda lectura del catálogo por la misma conexión fallaba con
`SystemError … fetchrows`.

Desde 10.1.0 fija también `autocommit` en cada `get_connection()`. Ese reinicio lo devolvía al valor del servidor (`1`): desde
el segundo uso de una conexión, lo escrito se guardaba sin `commit()` y `rollback()` no deshacía nada. El valor por defecto es
`False`, como en los demás motores: para guardar sin `commit()` lo escrito con la conexión nativa, `autocommit=True` en
`conn_params`. `execute_custom_*` y `execute_query_*` confirman solos (11.0.0).

Replica el comportamiento de PyMySQL/SQLAlchemy:

- **Sin `init_command`**: El handshake fija `charset='utf8mb4'`, pero solo en `character_set_client` y
  `character_set_connection`. El servidor no sabe que debe convertir los datos a utf8mb4 **antes** de
  enviarlos; devuelve bytes en su charset nativo (p. ej. `latin1`).
- **Con `init_command`**: Ejecuta `SET NAMES utf8mb4`, que fija simultáneamente:
  - `character_set_client = utf8mb4`
  - `character_set_connection = utf8mb4`
  - **`character_set_results = utf8mb4`** ← esto es lo importante: le dice al servidor que convierta
    los datos antes de enviarlos.

**Cambio visible**: Elimina `UnicodeDecodeError: 'latin1' codec can't decode...` al leer `information_schema`
con caracteres no-ASCII (comentarios en tablas, etc.).

**Personalización:**

```python
conn_params = {
    "host": "localhost",
    "user": "app",
    "password": "secret",
    "database": "mydb",
    "charset": "utf8mb4",                    # default
    "init_command": "SET NAMES utf8mb4",     # personalizar si es necesario
}

from util_bbdd.managers import SyncDatabaseManager
with SyncDatabaseManager(db_type="mariadb", conn_params=conn_params) as db:
    snapshot = db.get_schema_metadata()  # Sin errores de encoding
```

#### **`catalog_charset_mode`** (MariaDB y MySQL, default `"auto"`, desde v0.38.0)

Cómo leen los managers el catálogo (`information_schema`) en MariaDB y MySQL, sync y async:

| Valor | Qué hace | Cuándo usarlo |
|---|---|---|
| `"auto"` | Diagnostica el charset del servidor (una consulta, una vez por manager; desde v0.39.3) y lee sin `CONVERT` si todo está en utf8mb4, o con `CONVERT` si detecta mezcla o servidores antiguos | Por defecto |
| `"native"` | Lee sin `CONVERT` y sin diagnóstico | Servidores en utf8mb4: ahorra el diagnóstico. Con comentarios guardados en latin1 puede fallar con `UnicodeDecodeError` |
| `"convert"` | Aplica siempre `CONVERT(CAST(... AS BINARY) USING utf8mb4)` a los campos de texto del catálogo, sin diagnóstico | Servidores con charset mezclado o heredado |

Otro valor lanza `ValidationError` al crear el manager. No afecta a la conexión ni a los datos, solo a las consultas de
metadatos de los managers (el Engine de SQLAlchemy de bulk/dump no lo usa). Hasta v0.39.2, con un schema sin tablas
`"auto"` diagnosticaba mezcla y usaba `CONVERT` aunque el servidor estuviera en utf8mb4 (mismo resultado).

```python
conn_params = {"host": "localhost", "user": "app", "password": "pwd", "database": "ventas",
               "catalog_charset_mode": "native"}
```

El cifrado de MariaDB se configura con `tls_mode` (ver [TLS](#tls-tls_mode)).

Desde 9.3.0 las conexiones MariaDB (sync, pool y async) se abren siempre con `local_infile=False`, y `conn_params` no
puede cambiarlo: con la capacidad activa, durante un `LOAD DATA LOCAL INFILE` el servidor puede pedir cualquier otro
fichero del cliente. Un `LOAD DATA LOCAL INFILE` propio a través de la librería falla con «local infile capability».
MySQL (PyMySQL y aiomysql) ya lo dejaba desactivado.

#### **`encoding_errors`** (retirado en 5.0.0)

Ningún driver de MariaDB lo admite: MariaDB Connector/Python 1.1.14 (la última versión) rechaza `encoding_errors`
con `TypeError`, igual que `mariadb.ConnectionPool`, y aiomysql no tiene ese parámetro. Hasta v0.35.6 la librería lo
enviaba por defecto (`"replace"`) y el reintento defensivo lo quitaba en cada conexión nueva, así que **nunca llegó a
aplicarse** (ni como red de seguridad ni sustituyendo bytes). Desde v0.35.7 no se envía y hasta 4.x se aceptaba con
un `FutureWarning`. En 5.0.0 deja de ser un parámetro del motor: no está en `database_types.json` ni en
`MariaDBConnectionConfig`. Desde 8.0.0, si aparece en `conn_params` se rechaza con `CONNECTION_PARAM_UNKNOWN`, como
cualquier parámetro que el motor no tiene (en 5.x-7.x se descartaba sin aviso).

### 7. Pools: `pool_size`, `close_timeout` y el pool del Engine

#### Qué significa `pool_size` en cada motor

Cada motor envuelve un pool nativo distinto, así que `pool_size` no se comporta igual en todos:

| Motor | Pool sync | Qué hace `pool_size` |
|---|---|---|
| MariaDB | `mariadb.ConnectionPool` | tamaño fijo del pool |
| MySQL | `QueuePool` de SQLAlchemy sobre PyMySQL | conexiones base; se suman hasta `max_overflow` (10) |
| Oracle | `oracledb.create_pool` | crece de 1 en 1 desde 1 conexión hasta `pool_size + max_overflow` (9.0.0; antes `pool_size`); las sesiones inactivas más de 300 s se cierran |
| PostgreSQL | `psycopg_pool.ConnectionPool` | mínimo: abre las `pool_size` conexiones al crearse; crece hasta `pool_size + max_overflow` (9.0.0) y cierra las extra tras `max_idle` |
| SQL Server | pool propio | abre `pool_size` conexiones al crearse; se suman hasta `max_overflow` |
| SQLite | conexión única | se ignora (siempre 1) |

#### Qué pasa al devolver una conexión de SQL Server

Desde 10.2.0, el pool de SQL Server (sync y async) hace `rollback()` al devolver la conexión, como los demás motores:

- **Lo que no se haya confirmado se deshace.** Antes la transacción seguía abierta, con sus bloqueos, y la confirmaba el
  `commit()` de quien recibiera después esa conexión. Con una conexión de `get_connection()`, para guardar un cambio hay que
  llamar a `commit()` antes de devolverla; `execute_custom_*` y `execute_query_*` confirman solos (11.0.0).
- **Una conexión rota se sustituye.** En sync se detecta al devolverla y, si lleva 5 segundos o más sin usarse, también
  antes de prestarla. Si el servidor cortó una conexión usada hace menos, falla esa consulta y la siguiente va bien.
- **La sesión no se limpia**: las opciones `SET` y las tablas temporales siguen en la conexión.

#### `close_timeout`

Segundos que espera el cierre del pool (por defecto `10`). Un valor `<= 0` lo desactiva (espera sin límite) y un valor
no numérico vale `10`. Desde v0.36.0 forma parte de la config de pool de cada motor (`<Motor>PoolConfig.close_timeout`)
y lo usan igual los pools sync y async.

#### El Engine tiene su propio pool

`get_sqlalchemy_engine()` (lo usan bulk, dump y comparar) devuelve un Engine cuyo pool es **independiente** del pool
nativo del manager: abre sus conexiones con el driver nativo, pero no las toma del pool del manager. Un manager con
`pool_size=N` que entrega su Engine puede llegar a mantener `N` conexiones nativas más `N + max_overflow` del Engine.
Tenlo en cuenta al dimensionar `max_connections` del servidor.

Desde v0.36.0 los Engine sync y async siguen la misma política, tomada de `conn_params`:

| Parámetro | Por defecto | Notas |
|---|---|---|
| `pool_size` | 5 | |
| `max_overflow` | 10 | |
| `pool_timeout` | 30 | segundos de espera por una conexión libre |
| `pool_recycle` | 3600 | segundos de vida máxima de una conexión; -1, sin límite (en Oracle desde 11.2.0). Antes: solo MariaDB/MySQL en sync (3600) y 1800 en async. Desde 10.2.0 también lo aplican los pools nativos de SQL Server (en async, desde el último uso) |

SQLite no usa estos parámetros (SQLAlchemy le asigna su propio pool). Con `use_pool=False`, el AsyncEngine no usa pool
(`NullPool`); el Engine sync sigue usando el suyo.

#### SQLite: claves foráneas

El manager y el Engine comprueban las claves foráneas y respetan `lock_timeout`. El Engine las comprueba desde la 11.0.0
(`get_sqlalchemy_engine()`, `SQLAlchemyEngineFactory` y `AsyncSQLAlchemyEngineFactory`):

- `BulkCrud` da `IntegrityError` al insertar una fila huérfana.
- Borrar un padre con `ON DELETE CASCADE` **borra también sus hijas**.
- `dump` las gestiona durante el volcado: ver [Destino SQLite](../api/dump.md#destino-sqlite-1100).

Para no comprobarlas, desactívalas en cada conexión nueva antes de usar el Engine:

```python
from sqlalchemy import event

engine = manager.get_sqlalchemy_engine()


@event.listens_for(engine, "connect")
def disable_foreign_keys(connection, _record):
    connection.execute("PRAGMA foreign_keys = OFF")


engine.dispose()  # las conexiones ya abiertas las tienen activadas
```

Un `create_engine()` propio no cambia: SQLite no las comprueba si no se le pide.

Para el detalle de drivers PostgreSQL (psycopg 3 y asyncpg, pooling), ver la
[guía de drivers PostgreSQL](postgresql_driver_guide.md). Para el contrato completo de los managers,
ver [Gestión de Conexiones (Sync)](../functional/managers_sync.md) y
[(Async)](../functional/managers_async.md).
