# Managers y pool: PLAN

Riesgos y decisiones: [02_AUDIT_PLAN.md](02_AUDIT_PLAN.md). Rutas bajo `src/util_bbdd/`. Base: la futura 10.4.0, rama `claude/resultados-falsos-3543c6`. Las líneas son de `dd505fde`; el último commit de la rama, `7d0b91cd`, no cambia ninguno de los ficheros de código de este plan.

**Objetivo**: que un gestor no deje conexiones abiertas, no mezcle conexiones entre hilos y no deshaga cambios del usuario sin avisar.

## 1. Estado de los hallazgos

**Los seis siguen abiertos** en la 10.3.0 (`d2352987`) y en la rama de la 10.4.0, con el mismo resultado en las dos. Los he reproducido con SQLite y un driver simulado, y COR-07 también con PostgreSQL 17, MySQL 8.4 y MariaDB 11.4 reales.

| Hallazgo | Reproducido | Lo que cambia respecto a la auditoría |
|---|---|---|
| COR-05 | 5 consultas a la vez: 5 pools y 4 sin cerrar. Con `:memory:`, 5 `CREATE TABLE` y solo se ve 1 tabla | Pasa también con `use_pool=False`. Dos casos más: `close()` durante el arranque deja el pool abierto, y `get_sqlalchemy_engine()` **síncrono** crea un Engine por hilo |
| COR-07 | Un `INSERT` sin confirmar desaparece tras un `SELECT` con `read_only=True` | Real en PostgreSQL, MySQL y MariaDB. En SQLite solo si el usuario abre la transacción con `BEGIN`. Hay dos casos más, abajo |
| COR-09 | Un hilo lee con la conexión de otro y recibe sus filas | Reproducido de forma determinista, sin repeticiones |
| COR-16 | `"disconnected"` con el pool funcionando | Igual |
| COR-17 | Si falla `engine.dispose()`, sale `RuntimeError` y el pool sigue abierto | Reproducido también en async. En sync, un segundo `close()` sí lo cierra |
| FAC-1 | Engine: `foreign_keys=0` y 5000 ms de espera, con `lock_timeout=1`. `BulkCrud` inserta la huérfana | También en el AsyncEngine |

**La 10.4.0** solo toca lo de COR-17: si el cierre del pool falla, el gestor síncrono lo conserva para repetir. No arregla el fallo del Engine, que ocurre antes.

### La misma causa en otros sitios

Se incluyen porque comparten función con los seis:

| Caso | Hallazgo | Dónde |
|---|---|---|
| `close()` durante `init()`, y Engine duplicado en sync y en async | COR-05 | `async_mgr.py:519,697`, `sync_mgr.py:917` |
| Si **falla una lectura del catálogo**, también se deshace la transacción del usuario. Cuando va bien, la respeta | COR-07 | `_catalog_executor.py:319,337` |
| `asyncpg`: dentro de un `conn.transaction()` del usuario, un `DELETE` con `read_only=True` **se acepta**. Se deshace al terminar, pero la documentación promete un error | COR-07 | `async_query_executor.py:304` |

## 2. Solución por hallazgo

Todo lo de este apartado está probado con un prototipo fuera del repositorio, salvo lo que se indica en «Sin probar» del AUDIT_PLAN.

### Commit 1. `fix(managers): crear un solo pool y un solo Engine aunque se pidan a la vez` — COR-05

| Cambio | Dónde |
|---|---|
| `init()`, `close()` y la creación del Engine se turnan con un `asyncio.Lock`. `close()` espera al arranque en curso y después cierra | `managers/async_mgr.py:148,519,697` |
| Si el arranque falla, quienes esperaban reciben **el mismo error**. La siguiente llamada lo intenta de nuevo | el mismo |
| Un cerrojo por bucle de eventos: hoy un gestor se puede reutilizar en otro `asyncio.run()` después de `close()`, y debe seguir valiendo | el mismo |
| `threading.Lock` al crear el Engine y al retirarlo en `close()` | `managers/sync_mgr.py:309,917` |

Sin el segundo punto, con el servidor caído cada operación agotaría su plazo detrás de la anterior. Medido con 10 a la vez y 0,2 s por intento: 0,2 s hoy, 2,0 s con un cerrojo simple y 0,2 s con el error compartido, con 1 intento en lugar de 10.

- **Pruebas**: `asyncio.gather` con una factoría que cuenta pools (con pool y sin él); `close()` durante `init()`, con un `asyncio.Event`; cancelar la primera tarea; fallo compartido y reintento; dos `asyncio.run()`; Engine async; Engine sync con hilos y un `threading.Barrier`.
- **Documentación**: `docs/api/managers_async.md`, `docs/functional/managers_async.md`.

### Commit 2. `fix(managers): cerrar el pool aunque falle el cierre del Engine` — COR-17

El Engine pasa a ser un recurso más de `close_resources` y `close_async_resources` (`managers/_manager_lifecycle.py:105,218`, `_manager_lifecycle_sync.py:71`): se intenta cerrar, se anota el fallo y se sigue con el resto. Al final sale un único `DatabaseOperationError` con todos los fallos, como ya promete la docstring. En sync se conserva `dispose(close=…)` durante la finalización del intérprete.

- **Pruebas**: un Engine cuyo `dispose()` falla, en sync y async: pool cerrado y `DatabaseOperationError`; con fallo también en el pool, los dos en el mensaje.
- **Depende del 1**: los dos cambian `close()`.

### Commit 3. `fix(executors): no deshacer cambios pendientes con read_only` — COR-07

Antes de empezar la consulta de solo lectura se comprueba si la conexión tiene cambios sin confirmar. Si los tiene, `DatabaseOperationError` con el código nuevo `READ_ONLY_PENDING_CHANGES`, y no se toca nada (D-1).

No basta con mirar si hay una transacción abierta: en PostgreSQL y MariaDB un simple `SELECT` ya abre una. Medido por motor:

| Motor | Cómo se sabe | Resultado |
|---|---|---|
| SQLite, Oracle, `asyncpg` | El estado que da el driver | Se rechaza |
| MySQL, y MariaDB async | El estado que da el driver, que solo cambia con una escritura o un `START TRANSACTION` | Se rechaza |
| PostgreSQL sync | `txid_current_if_assigned()`, que solo tiene valor si se ha escrito o bloqueado algo. Se pregunta solo si hay una transacción abierta | Se rechaza |
| MariaDB sync | El driver no distingue leer de escribir, y la tabla que lo dice exige el privilegio `PROCESS` | Sigue como hoy (D-2) |
| SQL Server | El driver siempre tiene una transacción abierta | Sigue como hoy (D-2) |
| HSQLDB | Confirma cada sentencia: no hay nada pendiente | No aplica |

| Cambio | Dónde |
|---|---|
| Función nueva `has_pending_changes`, junto a `_in_transaction`, que se mueve aquí. `_catalog_executor.py` la importa, así que las pruebas que la toman de ahí siguen valiendo | `executors/_transaction.py` (nuevo) |
| Comprobar antes de `_start_read_only` y de `conn.transaction()` | `sync_query_executor.py:399`, `async_query_executor.py:304,314` |
| Cerrar la transacción al terminar **solo si se llegó a empezar**. Hoy el `rollback()` del `finally` se ejecuta siempre: sin este cambio, el rechazo borraría lo que quiere proteger | `sync_query_executor.py:441`, `async_query_executor.py:344` |
| Si falla una lectura del catálogo, no deshacer una transacción del usuario que sigue siendo válida. En PostgreSQL el error ya la anula, así que ahí se sigue cerrando. En SQL Server no se puede saber y sigue como hoy | `managers/_catalog_executor.py:319,337` y su variante async |

- **Pruebas**: SQLite con y sin pool, sync y async: cambio pendiente, rechazo y fila intacta; `SELECT` previo sin rechazo; plazo agotado antes de empezar; catálogo que falla con una transacción abierta. Integración en PostgreSQL (sync y `asyncpg`), MySQL y MariaDB: tras `SELECT`, tras `INSERT`, tras `commit()` y dos seguidas.
- **Documentación**: `docs/api/query_execution.md` (§ `read_only`), `docs/functional/query_execution.md`, `managers_sync.md`, `managers_async.md`, `troubleshooting.md` y `error_codes.md` (se regenera).

### Commit 4. `fix(managers): no compartir la conexión del catálogo entre hilos` — COR-09

En `managers/_catalog_executor.py:281` se crea un ejecutor por conexión y solo se guarda el resultado del diagnóstico de charset, como ya hace la variante async. Si una lectura nativa falla y pasa a `CONVERT`, ese cambio también se guarda.

- **Pruebas**: dos hilos con dos conexiones simuladas, parados con `threading.Event` en mitad del diagnóstico: cada uno usa la suya. El diagnóstico no se repite en lecturas posteriores.
- **Límite**: con `use_pool=False` hay una sola conexión y los hilos la siguen compartiendo. Se documenta: para varios hilos, pool.

### Commit 5. `fix(factory): aplicar lock_timeout al Engine de SQLite` — FAC-1

`connect_args={"timeout": lock_timeout}` en `factory/sqlalchemy_engine_factory.py:112` y `async_sqlalchemy_engine_factory.py:132`, desde `SQLiteConnectionConfig`. Sin `lock_timeout` no cambia nada: el valor por defecto ya es 5 s.

Las claves foráneas **no se activan** en este bloque; se documenta la diferencia y cómo activarlas en un Engine propio (D-3).

- **No usar** `SQLiteConnection.connect` como `creator`, que es lo que hacen los demás motores: abre en autocommit y `engine.begin()` dejaría de poder deshacer.
- **Pruebas**: `PRAGMA busy_timeout` en los dos Engine.
- **Documentación**: `docs/guides/connection_guide.md`, `docs/api/bulk_crud.md`, `docs/guides/troubleshooting.md`.

### Commit 6. `fix(managers): connection_status correcto con pool` — COR-16

`managers/sync_mgr.py:805`: mirar también el pool, como en async. **Prueba**: con pool, sin él y tras `close()`.

### Commit 7. `docs: gestores y pool` y cierre de versión

`CHANGELOG.md`, versión y sesión.

## 3. Pruebas

Cada corrección empieza por la prueba que falla. Las de concurrencia usan `Event` y `Barrier`, sin esperas por tiempo.

**Pruebas actuales que cambian** (con el prototipo fallan 4 de las del área):

| Prueba | Motivo |
|---|---|
| `tests/managers/test_catalog_executor.py::test_adaptive_executor_cached_across_calls` | **Da por bueno COR-09**: exige un único ejecutor. Pasa a exigir un único diagnóstico |
| `tests/unit/test_catalog_executor_charset.py::test_charset_is_not_rediagnosed_after_a_system_error` | Igual: comprueba `_adaptive` |
| `test_mariadb_uses_adaptive_executor` y `test_pymysql_uses_adaptive_executor` | Sustituyen la clase por un simulacro; dependen de cómo se escriba el arreglo |

**Cierre**: `ruff check`, `ruff format`, `mypy`, suite completa, integración de los tres motores, `gen_error_codes.py`, `gen_arquitectura_capas.py` y `zensical build --strict`.

## 4. Cambios de comportamiento (CHANGELOG)

| Cambio | Qué hacer |
|---|---|
| `read_only=True` con cambios sin confirmar en la misma conexión: `READ_ONLY_PENDING_CHANGES`. Antes los deshacía en silencio | `commit()` o `rollback()` antes, o consultar con otro gestor |
| Lo mismo sin haber escrito nada, si hay una transacción abierta a mano en SQLite, MySQL, MariaDB async o `asyncpg`, o un `SELECT … FOR UPDATE` en PostgreSQL | Igual |
| `close()` async espera al `init()` en curso | Nada |
| `close()` con un fallo del Engine: `DatabaseOperationError` en lugar del error original, que queda en `__cause__` | Revisar si se capturaba otro tipo |
| Operaciones simultáneas con el servidor caído: todas reciben el error del mismo intento | Nada |
| El Engine de SQLite respeta `lock_timeout` | Nada |
| `connection_status` pasa a `"connected"` con pool | Nada |

## 5. Impacto en util_bbdd_web

Leído en la versión 3.18.8, que fija util_bbdd 10.3.0. **No necesita cambios.**

- Abre un gestor nuevo por consulta con `use_pool=False`, y `read_only=True` es lo primero que ejecuta: no puede tener cambios pendientes.
- No usa el gestor async ni `connection_status`.
- Crea su Engine con `SQLAlchemyEngineFactory`: en conexiones SQLite aplicaría `lock_timeout`. Si D-3 fuera activar las claves foráneas, sus cargas y volcados a SQLite sí cambiarían.

## 6. Fuera de alcance

Los hallazgos que quedan fuera están en la auditoría interna.

## 7. Orden y versión

- **Depende de** la 10.4.0, que cambia los dos ejecutores, `_catalog_executor.py` y `close()`.
- **No comparte código** con los planes de los bloques 4 (`comparar`) y 5 (`migrate`): solo `CHANGELOG.md`, la versión y quizá `troubleshooting.md` y `error_codes.md`. Puede salir antes que ellos o a la vez.
- **Bloque 6** (borrador del 25 de diciembre): su entrega 6E toca `managers/` y `executors/` y no puede hacerse a la vez. Este bloque va antes. Con la 6A (`dump` y `bulk`) no comparte código.
- **Versión**: MINOR, porque hay un código de error nuevo y llamadas que se rechazan. El borrador del bloque 6 ya usa la 10.7.0 para la 6A: ver D-4.
