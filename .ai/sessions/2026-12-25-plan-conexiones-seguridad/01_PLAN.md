# Conexiones y seguridad: PLAN

Riesgos y decisiones: [02_AUDIT_PLAN.md](02_AUDIT_PLAN.md). Rutas bajo `src/util_bbdd/`. Base: `develop` en `d5be3efb` (10.1.0).

**Objetivo**: que una conexión no se dé por segura cuando no lo es, que el pool no entregue conexiones rotas o con cambios ajenos, y que ni las consultas de solo lectura escriban ni las salidas ejecuten o muestren lo que no deben.

## 1. Estado de los hallazgos en la 10.1.0

**Los 29 estaban abiertos** en la 10.1.0: 15 de `connection/` y 14 de otros módulos. Corregidos en la 10.2.0. Entre la 10.0.2 y la 10.1.0, en `connection/` solo cambió el pool de MariaDB (CON-6).

He reproducido 26: 9 con SQL Server 2022, PostgreSQL 17, MySQL 8.4, MariaDB 11.4 y Oracle 23 reales, y 17 ejecutando el código sin servidor. Los otros 3 los he comprobado leyéndolo.

### Lo que cambia respecto a la auditoría

| Hallazgo | La auditoría decía | Lo medido |
|---|---|---|
| CON-1 | Simulado; «async, igual» | Real con pymssql, pyodbc y mssql-python. Tras cortar las conexiones fallan 6 de 6 consultas. Un `UPDATE` sin confirmar deja la fila bloqueada, y **el `commit()` de quien recibe después esa conexión lo guarda**. En async falla 1 de 8 y se recupera; la transacción abierta sí queda igual |
| CON-2 | `dsn` con `verify-full` va sin cifrar | Real: Oracle responde `tcp` en el pool, la conexión directa, el Engine y async. Además, un `dsn` con TCPS puede **desactivar la comprobación del nombre** (`ssl_server_dn_match=false`) aunque se pida `verify-full` |
| CON-4 | MariaDB sin TLS | Real en MariaDB. En MySQL async, también en claro; en MySQL sync cifra, pero no valida la CA |
| CON-5 | Contraseña de `jdbc_url` | También la de `connection_properties` en el `repr`, y la de un `dsn` de Oracle `usuario/clave@…` en `redact_secrets` |
| CON-8 | Simulado | Real: `DPY-1005` y la sesión sigue viva. Con `pool.close(force=True)` se cierra |
| CON-10 | `None` y `""` | Además, en Oracle `host=None` pasa a ser el texto `"None"` |
| CON-15 | Leído | Real. Además, con `tls_ca` de otra CA y sin `tls_mode`, PostgreSQL sync **acaba en texto claro** sin avisar (lo hace libpq con `prefer`) |
| COR-03 | 5 de 189 puntos | 12 a 15 de unos 90 puntos de cancelación dejan el gestor colgado, solo con `read_only=True` |
| COR-04 | No comprobado en servidor | Real: un comentario ejecutable `/*!…*/` validado y con `read_only=True` **escribe un fichero** en MySQL y MariaDB |
| COR-08 | PostgreSQL; Oracle, hipótesis | PostgreSQL sync y SQL Server: varias sentencias en un mismo texto borran y confirman. **MySQL, MariaDB y Oracle: el DDL se ejecuta** (`DROP TABLE` borra la tabla). En Oracle, también un bloque PL/SQL. PostgreSQL async lo rechaza |

### Estado de cada uno

«Servidor»: reproducido con motor real. «Local»: reproducido ejecutando el código, sin servidor. «Lectura»: el código no ha cambiado y no lo he ejecutado.

| Prioridad | Servidor | Local | Lectura |
|---|---|---|---|
| Alta | CON-1, CON-2, COR-04 | COR-03 | — |
| Media | CON-3, CON-4, CON-8, COR-08 | CON-5, CON-7, CON-9, CON-10, COR-12, ANA-06/DC-3, DC-4, CMP-10 | — |
| Baja | CON-11, CON-15 | CON-12, CON-13, CON-14, CON-16, COR-15, COR-19 (cabeceras), CMP-13, DC-15 | DC-13, DC-16, N-1 |

N-1 agrupa dos notas de los anexos sin número: `dump/_audit_events.py:179` y `bulk/_support/pk_sync.py:123` registran el error del motor sin sanear. ANA-06 y DC-3 son el mismo fallo.

## 2. Solución por hallazgo

### Commit 1. `security(connection): rechazar en Oracle un dsn que no cumple tls_mode` — CON-2

En `connection/oracle/_dsn.py:23`, si hay `dsn` y `tls_mode` es `verify-ca` o `verify-full`:

- Se analiza con `oracledb.ConnectParams().parse_connect_string()`, que no conecta.
- Todas las direcciones deben ser TCPS. Con `verify-full`, además, el `dsn` no puede desactivar la comprobación del nombre.
- Si no se cumple, o no se puede comprobar (alias de `tnsnames.ora`, LDAP), `InvalidArgumentError` con el código existente `CONNECTION_TLS_MODE_UNSUPPORTED`.

Un solo punto cubre las cuatro vías y el Engine. Probado con ocho formas de `dsn`.

- **Pruebas**: unitarias con esas ocho formas; integración con el puerto TCP y el TCPS (`test_oracle_tls_own_ca.py`).
- **Documentación**: `connection_guide.md`, apartado TLS de Oracle.
- **Deja de conectar**: `dsn` sin TCPS con `verify-*`, que hoy conecta sin cifrar, y los alias (D-1).

### Commit 2. `fix(connection): limpiar y validar las conexiones del pool de SQL Server` — CON-1

| Cambio | Dónde |
|---|---|
| `rollback()` al devolver. Si falla, la conexión se descarta y su hueco se repone en el siguiente préstamo | `connection/sqlserver/pool_connection_sqlserver.py:153` |
| Al prestar, `SELECT 1` solo si lleva 5 s o más sin usarse; si falla, se sustituye | `pool_connection_sqlserver.py:105` |
| Aplicar `pool_recycle`, que hoy se acepta y no se usa | el mismo, y `async_pool_connection_sqlserver.py:55` |
| `rollback()` en la devolución async | `async_pool_connection_sqlserver.py:79` |

Probado con los tres drivers: sin bloqueo, ningún cambio ajeno confirmado, el total de conexiones se mantiene y quien espera recibe la suya.

| Ida y vuelta con el servidor local | Hoy | Con el arreglo | Comprobando siempre |
|---|---|---|---|
| pymssql | 3,1 a 3,7 ms | 9,4 ms | 20,7 ms |
| pyodbc y mssql-python | 3,9 a 4,1 ms | sin medir | 12,5 a 13,7 ms |

- **Límite**: si el servidor corta una conexión usada hace menos de 5 s, falla una consulta (1 de 6 en la prueba) y la siguiente va bien. No se limpian tablas temporales ni opciones `SET`.
- **Pruebas**: unitarias con un driver simulado (rota, transacción abierta, hilo en espera, `pool_recycle`); integración con `KILL` y los tres drivers.
- **Documentación**: `connection_guide.md` (`pool_recycle`), `managers_sync.md`, `managers_async.md`.
- **Compatibilidad**: D-2.

### Commit 3. `security(query): cerrar las escrituras en las consultas de solo lectura` — COR-04, COR-08

| Id | Cambio | Dónde |
|---|---|---|
| COR-04 | MySQL y MariaDB: rechazar los comentarios ejecutables (`/*!`, `/*M!`), detectados con el tokenizador de sqlglot | `validators/read_only.py:79` |
| COR-04 | SQL Server: rechazar un alias sin comillas que sea una palabra reservada de sentencia (`SELECT 1 DELETE FROM t`). T-SQL tampoco lo admite como alias | el mismo |
| COR-04 | Texto sin cerrar: `SQL_READ_ONLY_PARSE_ERROR` en vez del error interno de sqlglot. `db_type` sin distinguir mayúsculas | el mismo |
| COR-08 | PostgreSQL sync: enviar como sentencia preparada, que solo admite una. Si la conexión tiene `prepare_threshold=None`, psycopg ignora la petición: se cambia durante la consulta y se restaura | `executors/sync_query_executor.py:285` |
| COR-08 | MySQL y MariaDB: solo lectura en la **sesión**, no solo en la transacción, y restaurarla al final | `executors/_read_only.py:24` |
| COR-08 | Oracle: rechazar lo que no empiece por `SELECT` o `WITH`, sin contar comentarios ni paréntesis. Código nuevo `READ_ONLY_NOT_A_QUERY` | `executors/_read_only.py` |
| COR-08 | SQL Server: no tiene solo lectura. Se documenta que hay que validar antes con `validate_read_only` (D-4) | docstring y `managers_*.md` |

- Los rechazos de COR-04 usan el código existente `SQL_READ_ONLY_FORBIDDEN_NODE`.
- Si no se puede restaurar la sesión, la conexión se cierra: si no, el pool entregaría una que rechaza escrituras.
- Oracle: lo que no es `SELECT` ni `WITH` ya termina hoy en error, pero después de ejecutarse.
- Probado en servidor: con los cambios de PostgreSQL, MySQL y MariaDB no se borra ni se crea nada, y las escrituras posteriores funcionan.
- **Pruebas**: unitarias con SQL aceptado y rechazado por motor (`AS [DELETE]`, `'/*!'` y `/*+ … */` siguen valiendo); integración con el mismo intento en los cinco motores.
- **Documentación**: `validators_system.md`, `docs/api/query_execution.md`, `docs/functional/query_execution.md`, `managers_sync.md:51`.

### Commit 4. `fix(query): devolver la conexión aunque se cancele la limpieza` — COR-03

En `executors/async_query_executor.py:207` y `:334`: cierre de la transacción, restauración y devolución pasan a una sola corrutina protegida con `asyncio.shield`. La cancelación se propaga cuando termina.

Probado: de 12 puntos colgados a 0, con y sin `read_only`.

- **Pruebas**: cancelar en cada paso con SQLite, en consultas con nombre y libres.
- **Compatibilidad**: cancelar puede tardar lo que tarde el `rollback()`. Hay que ponerle límite, y al agotarse cerrar la conexión.

### Commit 5. `security(connection): validar lo que se pide en TLS` — CON-3, CON-4, CON-15

| Id | Cambio | Dónde |
|---|---|---|
| CON-3 | Con `verify-full`, comprobar siempre el nombre del host; sin `tls_ca` se usan las CA del sistema | `connection/mysql/connection_mysql.py:49` |
| CON-4 | Aviso en el log y en el asesor cuando `tls_ca`, `tls_cert` o `tls_key` no se van a usar o no validan nada, y con `tls_key` sin `tls_cert` | `connection/config.py:292,437`, `_tls.py` |
| CON-15 | PostgreSQL async, `require` con `tls_ca`: validar la CA, como ya hace sync | `connection/postgresql/_server_settings.py:73` |

- **Pruebas**: unitarias del `SSLContext` y del aviso por motor; integración con CA propia y ajena.
- **Documentación**: tabla de `tls_mode` de `connection_guide.md`.
- **Deja de conectar**: MariaDB async con `verify-full` si el nombre no está en el certificado; PostgreSQL async con `require` y una CA que no es la del servidor (D-6).

### Commit 6. `security: no mostrar contraseñas ni valores de filas` — CON-5, COR-15, DC-13, DC-15, N-1

| Id | Cambio | Dónde |
|---|---|---|
| CON-5 | Ocultar la contraseña en el `repr`, el log, la excepción y `redact_secrets`, en `jdbc_url`, `connection_properties` y el `dsn` de Oracle con credenciales | `connection/config.py:945`, `params.py:122`, `hsqldb/connection_hsqldb.py:74` |
| COR-15 | Añadir los cinco mensajes de motor que faltan, `password=…` y `usuario/clave@…` | `_core/sanitize.py:15` |
| DC-13, N-1 | Pasar el error por `sanitize_error_message` | `doc/infrastructure/storage/engines.py:188`, `dump/_audit_events.py:179`, `bulk/_support/pk_sync.py:123` |
| DC-15 | SQLite: solo el nombre del fichero en los títulos | `doc/domain/services.py:34` |

- **Pruebas**: unitarias, con una contraseña conocida que no debe aparecer en ninguna salida.
- **Compatibilidad**: cambia el texto de algunos mensajes y títulos. DC-15: antes hay que comprobar que ese valor no forma parte de nombres de fichero.

### Commit 7. `security(doc): neutralizar los nombres del catálogo en las salidas` — ANA-06/DC-3, DC-4, DC-16, COR-19, CMP-10, CMP-13

Quien puede crear una tabla en la base documentada puede meter hoy un enlace `javascript:` en el HTML, atributos en el sitio Markdown o una sentencia suelta en el script SQL.

| Id | Cambio | Dónde |
|---|---|---|
| DC-3 | Quitar los saltos de línea del comentario DOT y usar el mismo identificador, sin `:`, en nodos y aristas | `analysis/graphviz_ext.py:598,684` |
| DC-4 | `{` y `}` como `&#123;` y `&#125;`. Probado: con la barra invertida no se crea el atributo, y con la entidad tampoco | `doc/infrastructure/renderers/markdown/_text.py:24` |
| DC-16 | Anteponer `'` a las celdas que empiezan por fórmula en el CSV y el TSV del HTML | `doc/templates/pages/collection.html.j2:367` |
| COR-19 | `safe_frame` neutraliza también las cabeceras | `_core/export_safety.py:49` |
| CMP-10 | Usar `commented()`, que ya existe, donde se escribe `-- {…}` con nombres o motivos | `comparar/reporters/_sql_tables.py:203,237`, `sql_reporter.py:236,282,359`, `_sql_definitions.py:67` |
| CMP-13 | Cerrar el bloque con más comillas invertidas que las del contenido, como `md_code_block` en `doc` | `comparar/reporters/markdown_reporter.py:316` |

- **Pruebas**: unitarias con nombres hostiles en cada formato. El HTML no debe contener `javascript:` ni atributos `on…`, y en el SQL todas las líneas del bloque deben empezar por `--`.
- **Compatibilidad**: con nombres normales, las salidas no cambian.

### Commit 8. `fix(connection): pools y parámetros` — CON-7 a CON-14 y CON-16

| Id | Cambio | Dónde |
|---|---|---|
| CON-7 | Al cerrar el pool de SQLite async, despertar a quien espera con un error de pool cerrado | `connection/sqlite/async_pool_connection_sqlite.py:41` |
| CON-8 | Pasar `force` a `pool.close()` | `connection/oracle/pool_connection_oracle.py:209` |
| CON-9 | Construir la cadena con `psycopg.conninfo.make_conninfo` en vez de a mano | `connection/postgresql/pool_connection_postgresql.py:97` |
| CON-10 | `None` y `""` valen como «sin valor» también en `from_params` | `connection/config.py` |
| CON-11 | Async con `oracle_client_mode="thick"`: error, porque python-oracledb no lo admite en async | `connection/oracle/async_pool_connection_oracle.py:75`, `async_connection_oracle.py:51` |
| CON-12 | No quitar espacios de la contraseña, solo los saltos de línea finales (D-5) | `connection/config.py:33` |
| CON-13 | Usar `connect_timeout` al conectar y `pool_timeout` al esperar | `postgresql/async_pool_connection_postgresql.py:69`, `sqlserver/async_pool_connection_sqlserver.py:59` |
| CON-13 | `0` como «sin límite» en PostgreSQL async, igual que en sync | `postgresql/async_connection_postgresql.py:35` |
| CON-14 | Leer `TB` y `B`; no recomendar `use_mars` con pymssql; no dar por bueno un `lock_timeout` no indicado | `postgresql/_variables.py:49`, `sqlserver/_variables.py:32`, `sqlite/_variables.py:44` |
| CON-16 | Validar `mode` antes de marcar el pool como cerrado | `*/async_pool_connection_*.py` (`close`) |

- **Pruebas**: unitarias por parámetro y motor (`test_connection_spec.py`, `test_pools_b3.py`, `test_pool_acquire_timeout.py`); integración de CON-8 con una conexión prestada y de CON-9 con dos hosts.
- **Deja de conectar**: async con `thick`, que hoy usa thin sin decirlo; y servidores PostgreSQL async o SQL Server async que tarden más que `connect_timeout` (10 y 20 s por defecto; hoy, 30).

### Commit 9. `fix(validators): separar un número negativo del signo que lo precede` — COR-12

Si la plantilla tiene un `-` justo antes de `{n}` y el valor es negativo, se escribe un espacio: `10- -5`. Hoy sale `10--5`, que en PostgreSQL, Oracle, SQL Server y SQLite comenta el resto de la línea; en MySQL y MariaDB da 15, que es correcto. En `query/resolver.py:126` (`_interpolate_sql`).

## 3. Pruebas

Cada corrección empieza por el test que falla. Las unitarias usan SQLite y conexiones simuladas; las de integración, los contenedores de `docker-compose.bench*.yml`.

- **Test que cambia**: `test_oracle_tls_ca_is_ignored_without_tls` fija CON-4 en Oracle; pasa a exigir también el aviso.
- **Rendimiento**: medir antes y después 1.000 préstamos del pool de SQL Server con los tres drivers, y 1.000 consultas `read_only` en PostgreSQL y MySQL.
- **Cierre**: `ruff check`, `ruff format`, `mypy`, suite completa, `gen_error_codes.py`, `gen_arquitectura_capas.py` y `zensical build --strict`.

## 4. Documentación

- `CHANGELOG.md`: «Cambios de comportamiento» con CON-1, CON-2, CON-3, CON-11, CON-13, CON-15, COR-04 y COR-08, cada uno con su salida.
- `docs/guides/troubleshooting.md`: los rechazos nuevos y cómo resolverlos.
- `docs/api/error_codes.md`: se regenera.
- El resto, en cada commit.

## 5. Fuera de alcance

- Lo que no sea conexión o seguridad: va en otros bloques (D-8).
- Fórmulas en el CSV de auditoría heredado: aceptado en ADR-002.
- util_bbdd_web: subir la versión que fija es un cambio aparte.
