# Manager Asíncrono (AsyncDatabaseManager)

Gestor asíncrono del ciclo de vida de conexiones de base de datos multi-motor: el constructor pre-configura el estado sin conectar; la conexión real se establece en `await init()` o al entrar en un bloque `async with`.

## 1. Arquitectura y Diseño

```mermaid
flowchart TD
    A[AsyncDatabaseManager] --> B[Pre-configurar estado sin conectar]
    B --> C{¿Inicializado via init o async with?}
    C -->|No| D[_ensure_initialized → await init]
    D --> C
    C -->|Sí| E{¿Pool soportado?}
    E -->|Sí| F[Pool async de conexiones]
    E -->|No| G[Conexión directa async]
    F & G --> H[Listo para operar]
    H --> I[await consultar metadatos o SQL]
    I --> J{¿En caché?}
    J -->|Sí| K[Resultado cacheado]
    J -->|No| L[BD → cachear → devolver]
    K & L --> H
    H --> M[await close / __aexit__ → liberar recursos]
```

## 2. Modelo de Datos / Contratos

### API pública

| Función/Clase | Firma simplificada | Descripción | Retorna |
|---|---|---|---|
| `AsyncDatabaseManager` | `(db_type, conn_params, use_pool?, connection_factory?, pool_factory?, queries_file?)` | Pre-configura sin conectar. `queries_file` (9.0.0): JSON de consultas con nombre, como en el manager síncrono; un fichero que no existe da `DatabaseConfigurationError` y uno inválido, `ValidationError` | `AsyncDatabaseManager` |
| `init` | `async ()` | Abre la conexión; idempotente; retorna `self` | `AsyncDatabaseManager` |
| `__aenter__` / `__aexit__` | `async` | Context manager async | `AsyncDatabaseManager` / `None` |
| `get_schema_metadata` | `async (schema=None, *, kinds=ALL_KINDS, tables=None)` | Metadatos del schema con una consulta por tipo de objeto (tablas, columnas, claves, índices, routines…) ([lectura de metadatos](metadata_manager.md)) | `SchemaSnapshot` |
| `ping` | `async ()` | Comprueba que la conexión responde con una consulta trivial del catálogo (también HSQLDB) y devuelve el tiempo de ida y vuelta en segundos; si no responde, lanza la excepción del driver (desde 4.6.0) | `float` |
| `get_server_version` | `async ()` | Versión del servidor tal como la informa (`16.4`, `11.4.2-MariaDB`, `23.26.3.0.0`; en SQLite, la de la biblioteca) (desde 4.6.0). En Oracle 18c o posterior, la completa (`VERSION_FULL`, desde 5.0.0; antes `23.0.0.0.0`) | `str \| None` |
| `get_server_version_info` | `async ()` | Los números del principio de `get_server_version()`, sin sufijos de distribución: `(11, 4, 2)` de `11.4.2-MariaDB-…`; `None` si no hay versión (desde 5.0.0) | `tuple[int, ...] \| None` |
| `get_schema_names` | `async ()` | Schemas visibles, ordenados, con el nombre del catálogo (Oracle `BENCH`, no `bench`; PostgreSQL sin `pg_*`) (desde 4.6.0) | `list[str]` |
| `get_databases` | `async ()` | Bases del servidor que ve la conexión: `name`, `current`, `system` y `can_create` (`None` si no se puede saber). Vacía en Oracle, SQLite y HSQLDB (desde 10.0.0) | `list[ServerDatabase]` |
| `get_tables`, `get_columns`, `get_primary_keys`, `get_foreign_keys`, `get_indices`… | `async`, mismas firmas que en `SyncDatabaseManager` | Lecturas del snapshot | Modelos de `util_bbdd.metadata.model` |
| `get_ddl`, `get_table_ddl` (9.9.0), `get_columns_charset_collation`, `get_storage_inventory`, `get_storage_rows` | `async`, mismas firmas que en `SyncDatabaseManager` | DDL de tabla, collations de columnas e inventario de almacenamiento | Ver `SyncDatabaseManager` |
| `get_database_version` | `async ()` | Versión del motor | `str` |
| `execute_query_many` / `execute_query_one` | `async (query_name, **params)` | Query registrada → varias filas / una fila (sin `timeout`, a diferencia del manager síncrono). Las consultas salen del `queries_file` del constructor (9.0.0); sin él, del `data/sql_queries.json` empaquetado, que no trae consultas, así que lanza `QueryNotFoundError`. Como en el manager síncrono, las filas son tuplas del driver | `Rows` / `RowOrNone` |
| `resolve_query` | `async (query_name, **params)` | SQL final y metadatos de una query registrada, sin ejecutarla | `ResolvedQuery` |
| `get_available_queries` / `get_query_info` | `async ()` | Nombres de las queries registradas del motor / detalle por query | `list[str]` / `dict[str, Any]` |
| `execute_custom_many` | `async (sql, params?, *, read_only=False, max_rows=None)` | SQL libre → varias filas. Con `read_only=True` (desde 4.6.0) va en una transacción de solo lectura del motor que termina siempre en `rollback`: una escritura falla. SQL Server no tiene transacciones de solo lectura: la escritura se deshace, salvo que el propio SQL la confirme (ver [Consultas de solo lectura](query_execution.md#consultas-de-solo-lectura-read_only)). `max_rows` (solo `_many`) trae como mucho esas filas (`fetchmany`); pide `n + 1` para saber si había más; con asyncpg, `conn.transaction(readonly=True)` | `Rows` |
| `execute_custom_one` | `async (sql, params?, *, read_only=False)` | SQL libre → una fila (`read_only` como en `execute_custom_many`) | `RowOrNone` |
| `execute_custom_result` | `async (sql, params=None, timeout=None, *, read_only=False, max_rows=None)` | Desde 5.0.0: columnas y filas, como en el manager síncrono. Con asyncpg las columnas salen de la sentencia preparada, también sin filas; con `read_only=True` y `timeout`, PostgreSQL, MySQL y MariaDB (8.1.0) cortan la consulta en el servidor | `CustomQueryResult(columns, rows)` (`util_bbdd.results`) |
| `get_sqlalchemy_engine` | `async ()` | AsyncEngine SQLAlchemy | `AsyncEngine` |
| `get_engine_readiness` | `async (*, locale="es", purpose=None)` | Verificación de condiciones del motor (`EngineReadinessAdvisor.assess_async`): estáticos con `conn_params`, dinámicos y hechos del catálogo con una conexión del `AsyncEngine` (vía `run_sync`); sin conexión, solo estáticos y el motivo en `error_code`. `locale` y `purpose` como en el manager sync (8.0.0) | `EngineReadinessReport` |
| `get_connection` / `release_connection` | `async ()` / `async (connection)` | Conexión nativa del pool (o la directa) y su devolución | `Any` / `None` |
| `clear_cache` | `(context_database=None, table=None, routine=None, routine_type=None)` | Descarta los metadatos leídos (todos o los del schema del contexto) | `None` |
| `close` | `async (mode="immediate")` | Cierra el AsyncEngine de `get_sqlalchemy_engine()`, el pool y la conexión | `None` |
| `get_supported_db_types` | `()` *(estático)* | Tipos de BD soportados | `list[str]` |

### Contrato de entrada

| Parámetro | Tipo | Descripción | Restricciones |
|---|---|---|---|
| `db_type` | `str` | Tipo de motor | Uno de los motores soportados |
| `conn_params` | `dict[str, Any]` | Parámetros de conexión | Debe incluir `database` |
| `use_pool` | `bool` | Activar pool async | Default `True`; cae a conexión directa si no soportado |
| `mode` en `close` | `str \| AsyncCloseMode` | Política de cierre | `"immediate"` (default) o `"graceful"`; otro valor lanza `InvalidArgumentError` (`CONNECTION_CLOSE_MODE_INVALID`) |
| `params` en `execute_custom_*` / `execute_query_*` | `Any \| None` (habitualmente `dict[str, Any]`) | Valores de los marcadores del SQL | Con el estilo del driver; en PostgreSQL (asyncpg), `%(nombre)s` como en sync o `:nombre`, que se envían como `$1`, `$2`… (desde v1.1.0; hasta v1.0.0 toda consulta async en PostgreSQL fallaba). asyncpg tipa los parámetros en el servidor: uno sin contexto de tipo (`SELECT %(n)s`, o las filas de un `VALUES` de varias filas) es `text` y rechaza un `int`; usa un cast (`%(n)s::int`) |

### Contrato de salida

- **`Rows`** — `list[tuple[Any, ...]]`; orden y tipos dependientes del motor.
- **Modelos de metadatos** (`TableMeta`, `ColumnMeta`, `ForeignKeyMeta`…) — dataclasses inmutables de `util_bbdd.metadata.model`, iguales en todos los motores.
- **`AsyncEngine`** — instancia async de SQLAlchemy lista para operaciones bulk async.
- **`init()`** — devuelve `self` para encadenamiento: `manager = await AsyncDatabaseManager(...).init()`.
- Los métodos de metadatos leen cada tipo de objeto una vez para todo el schema y lo sirven de caché (por instancia del manager) hasta `clear_cache()`.

### Errores y casos especiales

| Error | Cuándo ocurre |
|---|---|
| `ValidationError` | `db_type` no reconocido al construir |
| `ConnectionError` | No se puede establecer conexión en `init()` |
| `DatabaseOperationError` | Operación de metadatos fallida, executor no inicializado o fallo al cerrar el Engine, el pool o la conexión en `close()` (se intentan todos) |
| `DatabaseOperationError` (`READ_ONLY_PENDING_CHANGES`) | `read_only=True` con [cambios sin confirmar](query_execution.md#cambios-sin-confirmar-en-la-misma-conexion) en la misma conexión |
| `QueryNotFoundError` | `query_name` no existe para el motor activo |

**Diferencia crítica respecto a `SyncDatabaseManager`:** el constructor NO conecta. Olvidar el `await init()` no genera error inmediato, pero sí en la primera operación (inicialización perezosa automática).

**Varias tareas a la vez:** si varias piden la primera operación al mismo tiempo, se abre un solo pool y las demás esperan. Si la apertura
falla, todas reciben ese error y la siguiente llamada lo intenta de nuevo. `get_sqlalchemy_engine()` funciona igual: un solo Engine
por manager.

**`close()` durante una apertura:** espera a que termine y después cierra. No espera más de `close_timeout` (10 segundos si no tiene
límite); pasado ese plazo vuelve, y lo que se estaba abriendo se cierra en cuanto se abra. Quien lo pidió recibe `DatabaseOperationError`.

**Cancelar `close()`:** el pool y la conexión terminan de cerrarse antes de que salga la cancelación (10.8.0). Con `"graceful"` puede tardar
hasta `close_timeout`. El AsyncEngine no se espera: si queda a medias, lo cierra el siguiente `close()`.

**Usar el manager después de `close()`:** se vuelve a abrir solo con la primera operación, con los mismos parámetros. Es así a propósito, y
sirve para reutilizarlo en otro `asyncio.run()`. Si no quieres conexiones abiertas, no lo uses más o vuelve a llamar a `close()`. En
`SyncDatabaseManager`, en cambio, las consultas fallan tras `close()`, aunque `get_sqlalchemy_engine()` crea un Engine nuevo.

**Guardar cambios:** `execute_custom_*` y `execute_query_*` no confirman, salvo en PostgreSQL: ver
[Escribir con `execute_*`](query_execution.md#escribir-con-execute_).

## 3. Componentes y Clases

*No aplica para este módulo.* `AsyncDatabaseManager` es la única clase pública de este módulo; su descomposición interna está documentada en `managers_lifecycle`.

## 4. Dependencias y Requisitos

| Dependencia | Propósito | Requerida | Comportamiento sin ella |
|---|---|---|---|
| Driver async del motor | Conexión nativa async con la BD | Sí (motor-específico) | `ConnectionError` al inicializar |
| `asyncio` (stdlib) | Event loop para operaciones async | Sí | — (el paquete requiere Python ≥ 3.15) |
| `sqlalchemy[asyncio]` (greenlet) | `AsyncEngine` de `get_sqlalchemy_engine()` | Solo para `get_sqlalchemy_engine()` (el pool async es el del driver) | `get_sqlalchemy_engine()` falla; `get_engine_readiness()` hace solo los checks estáticos |

## 5. Ejemplos Relacionados

- [Ejemplo: Queries Concurrentes (Async)](../examples/async_concurrent_queries.md) — Uso de `AsyncDatabaseManager` con `asyncio.gather()`
