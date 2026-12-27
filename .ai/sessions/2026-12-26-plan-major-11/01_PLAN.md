# PLAN: versión MAJOR 11.0.0

- **Fecha**: 2026-12-26. **Base revisada**: `origin/develop` `71cde35a` (10.6.0 más el bloque 4).
- **Revisión**: [02_AUDIT_PLAN.md](02_AUDIT_PLAN.md).
- **Estado**: implementado y publicado en la [11.0.0](https://github.com/fmanza/util_bbdd/releases/tag/v11.0.0) (2026-12-27). «Hoy» se refiere a la 10.6.0. Los guiones de `scripts/` que cita no se
  publican.

## 1. Resumen

He buscado todo lo aplazado a una MAJOR en el `CHANGELOG`, la documentación, las sesiones, el código, la auditoría del 24 de diciembre y las notas de los
demás bloques.

- **Tres cambios ya estaban comprometidos**: claves foráneas en el Engine de SQLite, error con ficheros TLS que no protegen y huella de `dump`.
- **Uno nuevo merece entrar**: el error de conexión cambia de clase según se use pool o no.
- **El resto no compensa** o se puede hacer sin MAJOR (apartado 4).
- El usuario añadió después un quinto cambio, **M-5**.
- Propongo **una sola MAJOR, la 11.0.0, justo después de la 10.8.0**, que reúne las entregas 6B a 6F y lleva los avisos previos.

| Id | Cambio | Origen | Quién lo nota |
|---|---|---|---|
| **M-1** | El Engine de SQLite comprueba las claves foráneas, y `dump` se adapta | FAC-1; decisión D-3 de «Managers y pool» | Quien usa `BulkCrud` o `dump` con SQLite y un Engine de la librería |
| **M-2** | Error si `tls_ca`, `tls_cert` o `tls_key` no se usan o no bastan | CON-4; anunciado en la 10.2.0 | Quien ve hoy el aviso `tls_files` |
| **M-3** | La huella de `dump` cubre las columnas que se copian | Revisión de la 6A; D-6 del plan 6B a 6F | Quien guarda huellas entre versiones |
| **M-4** | `ConnectionError` siempre que no se pueda conectar | Pendiente desde el 2026-10-10 | Quien captura `DatabaseConfigurationError` |
| **M-5** | `execute_custom_*` y `execute_query_*` confirman lo que escriben | Decisión del usuario del 2026-12-26, después de aprobar el resto | Quien agrupa varias escrituras y las confirma o deshace después |

## 2. Los cinco cambios

### M-1. Claves foráneas en el Engine de SQLite

**Hoy** (reproducido): el manager las comprueba y el Engine no. `BulkCrud` guarda una fila huérfana que el manager rechaza.

**Cambio**
1. `factory/_pool_policy.py`: función que ejecuta `PRAGMA foreign_keys = ON` en cada conexión nueva. La llaman
   `sqlalchemy_engine_factory.py` y `async_sqlalchemy_engine_factory.py`.
2. `dump/_constraints.py`: SQLite pasa a ser un motor con constraints gestionadas, igual que MariaDB. Se apagan al sacar la conexión del pool y se encienden al
   devolverla, solo si estaban encendidas. Al final, `PRAGMA foreign_key_check` por tabla: las huérfanas salen en `constraint_results` como `failed`.
3. `dump/_cleanup.py`: el vaciado tiene que seguir protegiendo a las tablas que no se vuelcan (DP-1). Debe usar el estado **anterior** a apagarlas; si no, deja huérfanas
   en esas tablas sin avisar. El prototipo tiene ese defecto (ver AUDIT_PLAN).
4. `_planning.py`: `constraints_managed` pasa a `True` en SQLite y desaparece el aviso `CONSTRAINTS_NOT_MANAGED`.
5. `connection/_readiness_checks.py` y la matriz de capacidades: `foreign_keys` deja de ser una diferencia entre manager y Engine.

**Alcance**: solo los Engine que crea la librería (`get_sqlalchemy_engine()`, `SQLAlchemyEngineFactory` y su variante async). Un `create_engine()` del
usuario no cambia; `dump` respeta el estado que tenga.

**Qué cambia para el usuario**

| Operación en SQLite | 10.x | 11.0 |
|---|---|---|
| Insertar una fila huérfana con `BulkCrud` | Se guarda | `IntegrityError` |
| Borrar un padre con `ON DELETE CASCADE` | Las hijas quedan huérfanas | **Se borran también las hijas** |
| Volcar una tabla que se referencia a sí misma, o un ciclo | Funciona | Funciona, gracias al punto 2 |
| Volcar datos con huérfanas | `success`, sin decirlo | Se cargan y se informa en `constraint_results` |

**Volver al comportamiento anterior**: el mismo evento `connect` de la guía de conexión, con `OFF`. No se añade un parámetro.

**Pruebas que fallan antes y pasan después**: huérfana rechazada (sync, async y en memoria); cascada; volcado de autorreferencia, de ciclo y con huérfanas, con y
sin `truncate_target`; hija fuera del volcado, intacta; `foreign_keys` encendido al terminar, también si la carga falla o se cancela.

### M-2. Ficheros TLS que no protegen: error

**Hoy**: un aviso en el log y en el asesor. La conexión sigue, a veces sin cifrar.

**Cambio**: los mismos tres casos que ya avisan pasan a `InvalidArgumentError` antes de conectar. Código propuesto: `CONNECTION_TLS_FILES_UNUSED`, con el motor,
el modo y los ficheros en `params`.

| Caso | MariaDB | MySQL | Oracle | PostgreSQL |
|---|---|---|---|---|
| `tls_ca` sin `tls_mode` | Error | Error | Error | Error |
| Cualquier fichero con `disable` | Error | Error | Error | Error |
| `tls_ca` con `prefer` | — | Error | — | Error |
| `tls_ca` con `require` | Error | Error | — | Se acepta: valida la CA |
| `tls_key` sin `tls_cert` | Error | Error | — | Error |
| `verify-ca` o `verify-full` | Se acepta | Se acepta | Se acepta | Se acepta |

«—»: el motor no admite ese modo o ese fichero, y ya da error. `tls_cert` y `tls_key` con `require` siguen valiendo: es autenticación de cliente.

**Dónde**: `connection/_tls.py` (`warn_tls_files` pasa a lanzar) y sus cuatro llamadas en `connection/config.py`. Además:
- `SQLAlchemyEngineFactory` convierte hoy ese error en `ConnectionError` y **pierde el código** (reproducido). Debe dejarlo pasar.
- `build_conn_params()` no lo detecta (reproducido). Debe hacerlo, para que falle al guardar la configuración y no al conectar.
- El mensaje debe citar todos los problemas a la vez y decir la solución: `verify-ca` o `verify-full`, según lo que admita el driver, o quitar el fichero.

**Pruebas**: `test_tls_files_warning.py` pasa de aviso a error. Hay cinco pruebas más que hoy aceptan esas combinaciones.

### M-3. La huella de `dump` cubre las columnas que se copian

**Hoy** (reproducido): si el origen gana una columna que el destino ya tenía, la huella no cambia. `run(expected_fingerprint=…)` copia algo que nadie revisó.

**Por qué exige MAJOR**: `DumpPlan.fingerprint()` promete que «solo puede cambiar en una versión mayor».

**Cambio**: `DumpPlanTable.columns`, con las parejas `(origen, destino)`, dentro de la huella (`dump/_models.py` y `dump/_planning.py`). Cubre también que una columna
pase a emparejarse con otra.

- **Fuera de la huella**: los tipos. Su texto depende del driver y de la versión de SQLAlchemy, y la huella cambiaría sin motivo. `type_check` ya avisa.
- **Efecto**: una huella guardada con 10.x no coincide. `run()` lanza `DumpPlanChangedError` **sin escribir nada**, y basta con repetir la vista previa.
- `DumpPlanTable.columns` es un campo nuevo con valor por defecto: se puede añadir antes, en una MINOR.
- Conviene hacerlo junto con M-1, que también cambia la huella de los volcados a SQLite (`constraints_managed`).

`MigrationPlan.fingerprint()` y `BulkPreview.fingerprint()` no necesitan cambios.

### M-4. `ConnectionError` siempre que no se pueda conectar

**Hoy** (reproducido con un puerto cerrado):

| | Con pool (por defecto) | `use_pool=False` |
|---|---|---|
| `SyncDatabaseManager` (PostgreSQL, MySQL, MariaDB y Oracle) | **`DatabaseConfigurationError`** | `ConnectionError` |
| `AsyncDatabaseManager` (PostgreSQL, MySQL y MariaDB) | `ConnectionError` | `ConnectionError` |

El mismo fallo cambia de clase según el modo, y quien captura `ConnectionError` no ve el caso más habitual. Está documentado así, por eso cambiarlo exige MAJOR.
`AsyncDatabaseManager` de Oracle con pool no conecta en `init()`: no falla hasta el primer uso.

**Cambio en dos pasos**
1. **En una MINOR** (10.8.0): se lanza `PoolOpeningError`, pública y subclase de las dos clases (probada en la sesión de 6B a 6F). Los `except` actuales siguen funcionando y quien ya quiera puede capturar `ConnectionError`.
2. **En la 11.0.0**: a `PoolOpeningError` se le quita la base `DatabaseConfigurationError`; el nombre se conserva y sigue siendo un `ConnectionError`. `DatabaseConfigurationError` queda para la configuración incorrecta.

**Dónde**: `managers/sync_mgr.py:186`. Ese bloque recoge **cualquier** error imprevisto, no solo los de conexión: hay que distinguir el fallo al abrir el pool del
resto, que sigue siendo `DatabaseConfigurationError`. Documentación en `docs/api/managers_sync.md`, `exceptions.md`, `error_codes.md`, `connection_guide.md` y `troubleshooting.md`.

### M-5. `execute_custom_*` y `execute_query_*` confirman lo que escriben

**Hoy** (reproducido): un `INSERT` con `execute_custom_many` se pierde al cerrar el manager en PostgreSQL síncrono, MariaDB y MySQL. En MySQL y en MariaDB asíncrono no hay ni error.
En SQLite y en PostgreSQL asíncrono sí se guarda.

**Regla**: quien abre la transacción la cierra.

| Antes de la llamada | Si va bien | Si falla |
|---|---|---|
| No hay transacción abierta | `commit()` | `rollback()` |
| Hay una abierta por el usuario | No se toca | No se toca |
| `read_only=True` | `rollback()`, como hoy | `rollback()`, como hoy |
| La sentencia es `BEGIN`, `START TRANSACTION`, `SAVEPOINT` o `SET TRANSACTION` | No se toca: el usuario está abriendo la suya | No se toca |
| El driver no permite saberlo (SQL Server) y se usa pool | `commit()`: la conexión es solo de esta llamada | `rollback()` |
| El driver no permite saberlo y `use_pool=False` | No se confirma; aviso en el log | No se toca |

- **También se cierra tras un `SELECT`.** Si no, en PostgreSQL y MariaDB sin pool la lectura deja la transacción abierta, el `INSERT` siguiente parece del usuario y se vuelve a perder.
- **Si falla el `commit()`**, se lanza `DatabaseOperationError`: nunca se devuelve éxito sin haber guardado.
- **Si se agota el plazo o se cancela**, `rollback()`.

**Dónde**: `executors/sync_query_executor.py::_execute_custom` y `::_execute_resolved` (consultas con nombre, D-5), sus equivalentes async y `executors/_transaction.py` (la regla, en un solo sitio). Incluye MP-1 de 6B a 6F: una sentencia
sin filas devuelve `[]` o `None`. En las consultas con nombre hay que hacer lo mismo: `_execute_resolved` lee siempre filas, aunque no las haya (reproducido en la sesión de 6B a 6F: el `INSERT` se pierde igual).

**Qué cambia para el usuario**
- Varias escrituras seguidas ya no se deshacen juntas con un `rollback()` al final. Para agruparlas: `execute_custom_many("BEGIN")` con `use_pool=False`, o la conexión nativa.
- `SELECT … FOR UPDATE` sin transacción propia suelta el bloqueo al terminar la llamada.
- Quien ya llama a `commit()` después no nota nada.

**Pruebas que fallan antes y pasan después**: los ocho casos de `scripts/m5_caso.py` y los de `scripts/m5_begin.py`, en sync y async y en los siete motores; `commit()` que falla; plazo y
cancelación. Dos pruebas actuales (`test_read_only_pending_changes.py`) ya vigilan el caso de `BEGIN`.

**Documentación**: `query_execution.md`, `managers_sync.md`, `managers_async.md` y `connection_guide.md`.

## 3. Calendario

| Versión | Qué lleva de este plan |
|---|---|
| 10.7.0 | Nada: ya está cerrada en alcance |
| 10.8.0 (6B a 6F, entrega única) | Paso 1 de M-4. Para M-5: quitar el error y avisar en el log de lo que queda sin confirmar. Para M-3: corregir la documentación de la huella y añadir `DumpPlanTable.columns` sin que cuente en ella |
| **11.0.0** | M-1, M-2, M-3, paso 2 de M-4 y M-5, con la guía `docs/guides/api_11_0_migration.md` |

El usuario decidió el 2026-12-26 sacar 6B a 6F en una única entrega. Su sesión comunica que el plan de la 10.8.0 está aprobado y que lo implementará cuando salga la 10.7.0.

**Commits de la 11.0.0**

| Orden | Commit | Depende de |
|---|---|---|
| 1 | `feat(dump)!: gestionar las claves foráneas de SQLite durante el volcado` | — |
| 2 | `feat(factory)!: comprobar las claves foráneas en el Engine de SQLite` | 1 |
| 3 | `feat(dump)!: incluir las columnas copiadas en la huella` | 1, por la huella |
| 4 | `security(connection)!: rechazar los ficheros TLS que no protegen` | — |
| 5 | `feat(managers)!: ConnectionError en todos los fallos de conexión` | — |
| 6 | `feat(executors)!: confirmar lo que escriben execute_custom y execute_query` | — |
| 7 | `docs: guía de migración a la API 11.0` | Todos |

El 1 va antes que el 2 para que ningún commit intermedio rompa los volcados a SQLite.

## 4. Lo que he revisado y no propongo

| Candidato | Decisión | Motivo |
|---|---|---|
| Que un manager cerrado no se pueda volver a usar (COR-19) | **No** | Se reabren los dos: el async entero; el sync, para metadatos y Engine. Hay una prueba que lo fija en el sync, y usar el mismo manager async en dos `asyncio.run()` funciona hoy. Basta con documentarlo |
| `release_connection()` con `use_pool=False`: el sync cierra la conexión y el async no hace nada | **No** | Documentado y con poco uso. Igualarlo rompe a unos u otros sin corregir una pérdida de datos |
| Retirar `generar_sql`, alias de `dry_run` | **No** | Es el tercer parámetro posicional: quitarlo mueve los demás. 284 usos en 61 ficheros de pruebas y documentación. No molesta |
| Retirar opciones sin efecto (`tablas.charset_collation`, `mkdocs_yml: False`) | **No** | La web todavía envía la primera. Beneficio nulo |
| Retirar `native_table_ddl_sql()` | **No** | La usa la propia librería |
| Cambiar el `tls_mode` por defecto de MariaDB y Oracle (`disable`) | **No** | Nadie lo ha pedido y dejaría sin conectar servidores sin TLS. M-2 cubre a quien indica un certificado |
| Dejar de aceptar filas huérfanas en MySQL y MariaDB al cargar sin constraints | **No** | Ya se informan |
| `read_only=True` en MariaDB síncrono y SQL Server con cambios pendientes | **No** | Decidido el 25 de diciembre: rechazarlo haría fallar casos correctos |
| Formato del CSV de auditoría | **No** | Congelado a propósito (ADR-002); para lo nuevo están los eventos |
| `OSError` al crear la carpeta de la documentación | Ya resuelto | El hotfix del 2026-10-11 |
| Tipo de error de BK-07 | Sin MAJOR | Va en la 10.8.0, con el error original en `__cause__` |

## 5. Impacto en `util_bbdd_web` (3.18.10)

| Cambio | Efecto | Qué hacer |
|---|---|---|
| M-1 | Sus cargas y volcados a SQLite usan `SQLAlchemyEngineFactory`: rechazará huérfanas y borrará en cascada | Texto de ayuda en la carga; `constraints_managed` ya lo muestra |
| M-2 | **Una conexión guardada con `tls_ca` y sin `tls_mode` válido dejará de conectar** | Antes de desplegar, contar las afectadas sin mostrar sus datos; al editar una conexión, mostrar el error en el campo |
| M-3 | Una vista previa guardada con la versión anterior pide repetirse. Ya maneja `DumpPlanChangedError` | Nada; avisar en las notas |
| M-4 | Clasifica las dos clases como «fallo de conexión»; solo una prueba cita `DatabaseConfigurationError` | Nada |
| M-5 | Solo usa `execute_custom_result` con `read_only=True`, que no cambia | Nada |

No hace falta migrar datos de la web.

## 6. Documentación

- Nueva guía `docs/guides/api_11_0_migration.md`, con una tabla «antes y después» y cómo encontrar lo afectado: buscar el aviso `tls_files` en el log y ejecutar
  `PRAGMA foreign_key_check` en las bases SQLite.
- `connection_guide.md` (SQLite y TLS), `dump.md`, `bulk_crud.md`, `managers_sync.md`, `exceptions.md`, `error_codes.md`, `zensical.toml`, `roadmap.md`
  y `legacy_versions.md`.

## 7. Decisiones

**D-1 a D-6, aprobadas por el usuario el 2026-12-26 según lo recomendado** (D-5 y D-6 nacen de M-5). La 11.0.0 se implementa después de la 10.8.0; su publicación también está autorizada:
«Publicar la 11.0.0 cuando esté lista» (2026-12-26). Condiciones para publicar sin volver a preguntar: la 10.8.0 publicada, el vaciado de `dump` en SQLite resuelto (AUDIT_PLAN, 2.1),
M-5 probado también en async, MySQL, Oracle, SQL Server y HSQLDB, la suite y el CI en verde y la guía de migración escrita. Si algo falla o cambia lo aprobado, parar y contarlo.
La web con la 11.0.0 también está autorizada: «Desplegar la web con la 11.0.0 cuando esté publicada» (2026-12-26). Antes de desplegar, contar las conexiones guardadas que
M-2 dejaría sin conectar, sin mostrar sus datos. Si no hay ninguna, desplegar; si hay alguna, parar y decírselo al usuario antes de cortarla.

| Id | Pregunta | Recomiendo | Alternativa |
|---|---|---|---|
| D-1 | ¿Cuándo sale la 11.0.0? | **Después de 6B a 6F** (la 10.8.0), con los avisos en ella | Justo tras la 10.7.0: antes, pero 6B a 6F iría ya sobre la 11 |
| D-2 | ¿Entra M-4? | **Sí**, con el paso intermedio en la 10.8.0 | Quedarse en el paso intermedio y no romper nada |
| D-3 | Con M-1, ¿qué hace `dump` a SQLite si los datos traen huérfanas? | **Cargarlas e informar**, como en MySQL y MariaDB | Dejar la tabla en `error` |
| D-4 | ¿Se acepta la lista de lo que no entra (apartado 4)? | **Sí** | Indicar cuál añadir |
| D-5 | ¿Se aplica M-5 también a las consultas con nombre (`execute_query_many` y `execute_query_one`)? Tampoco confirman | **Sí**: el mismo `INSERT` no debe guardarse o perderse según el método | Solo `execute_custom_*`, que es lo pedido |
| D-6 | ¿Qué hace M-5 en SQL Server con `use_pool=False`, donde no se sabe si hay cambios del usuario? | **No confirmar y avisar en el log** | Confirmar siempre: podría confirmar cambios que el usuario pensaba deshacer |
