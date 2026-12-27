# Ejecución de Consultas (SyncQueryExecutor / AsyncQueryExecutor)

Proporciona ejecutores sync y async para lanzar consultas SQL registradas o libres sobre múltiples motores, junto con `ResultNormalizer` para convertir resultados crudos de drivers a contratos estables.

## 1. Arquitectura y Diseño

```mermaid
sequenceDiagram
    participant C as Consumidor
    participant E as Ejecutor (Sync/Async)
    participant R as QueryResolver
    participant CN as Conexión/Pool
    participant N as ResultNormalizer

    C->>E: execute_query_many(nombre, db_type, params, timeout)
    E->>R: _resolve_query(nombre, db_type, params)
    R-->>E: SQL validado
    E->>CN: provider() → obtener conexión
    CN-->>E: cursor
    E->>CN: ejecutar SQL con parámetros
    CN-->>E: resultado crudo del driver
    E->>N: normalize_many(resultado)
    N-->>E: Rows (list[tuple])
    E->>CN: releaser() → liberar conexión
    E-->>C: Rows
```

## 2. Modelo de Datos / Contratos

### API pública

#### SyncQueryExecutor

| Método | Firma simplificada | Descripción | Retorna |
|---|---|---|---|
| `execute_query_many` | `(query_name, db_type, params, timeout=None)` | Query registrada → múltiples filas | `Rows` |
| `execute_query_one` | `(query_name, db_type, params, timeout=None)` | Query registrada → una fila o `None` | `RowOrNone` |
| `execute_custom_many` | `(sql, params=None, timeout=None, *, read_only=False, max_rows=None, db_type=None)` | SQL libre → múltiples filas | `Rows` |
| `execute_custom_one` | `(sql, params=None, timeout=None, *, read_only=False, db_type=None)` | SQL libre → una fila o `None` | `RowOrNone` |
| `execute_custom_result` | `(sql, params=None, timeout=None, *, read_only=False, max_rows=None, db_type=None)` | SQL libre → columnas y filas (desde 5.0.0) | `CustomQueryResult` |

#### AsyncQueryExecutor

| Método | Firma simplificada | Descripción | Retorna |
|---|---|---|---|
| `execute_query_many` / `execute_query_one` | `async (query_name, db_type, params=None, deadline_seconds=None)` | Query registrada async → múltiples filas / una fila o `None` | `Rows` / `RowOrNone` |
| `execute_custom_many` | `async (sql, params=None, deadline_seconds=None, *, read_only=False, max_rows=None, db_type=None)` | SQL libre async → múltiples filas | `Rows` |
| `execute_custom_one` | `async (sql, params=None, deadline_seconds=None, *, read_only=False, db_type=None)` | SQL libre async → una fila o `None` | `RowOrNone` |
| `execute_custom_result` | `async (sql, params=None, deadline_seconds=None, *, read_only=False, max_rows=None, db_type=None)` | SQL libre async → columnas y filas (desde 5.0.0) | `CustomQueryResult` |

#### ResultNormalizer

| Método | Firma simplificada | Descripción | Retorna |
|---|---|---|---|
| `normalize_one` | `(result: Any)` | Normaliza `fetchone()` | `RowOrNone` |
| `normalize_many` | `(result: Any)` | Normaliza `fetchall()` | `Rows` |

### Contrato de entrada

#### Constructor de ejecutores

| Parámetro | Tipo | Descripción | Restricciones |
|---|---|---|---|
| `connection_provider` | `Callable[[], Any]` | Devuelve una conexión activa | Requerido |
| `connection_releaser` | `Callable[[Any], None]` | Libera la conexión | Requerido |
| `registry` | `QueryRegistry \| None` | Registro de queries nombradas | Crea uno por defecto si `None` |
| `resolver` | `QueryResolver \| None` | Resolución del SQL de las queries nombradas | Crea uno sobre `registry` si `None` |

En `AsyncQueryExecutor`, `connection_provider` y `connection_releaser` son corrutinas. Los managers construyen sus
ejecutores; normalmente se usan a través de `execute_query_*` / `execute_custom_*` del manager.

#### Métodos de ejecución

| Parámetro | Tipo | Descripción | Restricciones |
|---|---|---|---|
| `query_name` | `str` | Nombre de la query registrada | Debe existir en `QueryRegistry` |
| `db_type` | `str` | Motor cuya sección del JSON de queries se usa | — |
| `params` | `dict[str, Any]` | Parámetros nombrados | Claves deben coincidir con `:param` en el SQL (ver [Parámetros con nombre](#parametros-con-nombre)) |
| `timeout` / `deadline_seconds` | `float \| None` | Máximo en segundos | `None` = sin límite |
| `sql` | `str` | SQL libre | No vacío |

### Contrato de salida

- `execute_*_many`: siempre `list[tuple]`, nunca `None`; lista vacía si no hay filas.
- `execute_*_one`: `tuple` con valores de la primera fila, o `None` si no hay resultado.
- Una sentencia que no devuelve filas, como un `INSERT`, da `[]` o `None`. **No confirma los cambios**: ver
  [Escribir con `execute_*`](#escribir-con-execute_).
- Los valores de columna son tipos nativos del driver, sin conversión adicional, salvo en Oracle (desde 5.1.0): un
  `NUMBER` con escala da `Decimal`, y uno sin restricción da `int` si es entero y `Decimal` si no, en lugar de
  `float`. `FLOAT` y `BINARY_*` siguen como `float`. El conversor va en el cursor de la consulta (síncrono y
  asíncrono), no en la conexión ([migración](../guides/api_5_0_migration.md#7-51-number-de-oracle-como-decimal)).

### Errores y casos especiales

| Error | Cuándo ocurre |
|---|---|
| `QueryNotFoundError` | Query no registrada en `QueryRegistry` |
| `QueryValidationError` / `QueryParameterError` | Parámetros que no pasan la validación o placeholders sin valor (desde `QueryResolver`) |
| `QueryTimeoutError` | Se supera el timeout o `deadline_seconds` configurado |
| `DatabaseOperationError` | Cualquier otro error de ejecución (conexión caída, SQL inválido), con el original en `__cause__` |
| `DatabaseOperationError` | También si no se puede leer un LOB del resultado (10.4.0); antes la celda llegaba como `""` |
| `DatabaseOperationError` (`READ_ONLY_PENDING_CHANGES`) | `read_only=True` con cambios sin confirmar en la misma conexión (ver [más abajo](#cambios-sin-confirmar-en-la-misma-conexion)) |

### Parámetros con nombre

Desde 10.8.0, `:nombre` funciona igual en sync y en async con PostgreSQL, MySQL y MariaDB. En sync daba error de sintaxis.

| Motor | Estilos que admite |
|---|---|
| PostgreSQL, MySQL, MariaDB | `:nombre` y `%(nombre)s` |
| Oracle, SQLite | `:nombre` |
| SQL Server | El del driver: `%(nombre)s` con `pymssql` y `mssql_python` |

- Un `:nombre` dentro de un texto, un nombre entre comillas o un comentario no es un parámetro: `TO_CHAR(d, 'HH24:MI')`.
- Con `:nombre`, un `%` literal se escribe tal cual: `LIKE 'a%'`. Si el texto usa `%(nombre)s` en `execute_custom_*`, con PostgreSQL y MySQL hay
  que duplicarlo.
- Las consultas con nombre (`execute_query_*`) solo envían los parámetros que el SQL usa. Con `%s` o `?`, los envían todos.

### Escribir con `execute_*`

`execute_custom_*` y `execute_query_*` son para consultar. Un `INSERT`, `UPDATE` o `DELETE` se ejecuta, pero nadie lo confirma:

| Motor | Qué pasa con el cambio si no haces `commit()` |
|---|---|
| PostgreSQL, MySQL, MariaDB, Oracle, SQL Server | **Se pierde** al devolver la conexión al pool o cerrar el manager |
| PostgreSQL en async, HSQLDB | Se guarda: cada sentencia se confirma sola |
| Con `autocommit=True` en `conn_params` (MySQL, MariaDB) | Se guarda |

Desde 10.8.0, un aviso en el log lo dice, una vez por transacción y sin mostrar el SQL. Hasta 10.7.0, en sync con PostgreSQL y MariaDB
la llamada daba además un error.

Para guardar los cambios:

- Usa [`BulkCrud`](bulk.md) o `get_sqlalchemy_engine()`.
- O abre el manager con `use_pool=False` y confirma en su conexión:

```python
with SyncDatabaseManager("postgresql", conn_params, use_pool=False) as manager:
    manager.execute_custom_many("INSERT INTO clientes (id) VALUES (:id)", {"id": 7})
    manager.get_connection().commit()
```

No hay aviso en estos casos:

- Has abierto tú la transacción con `execute_custom_many("BEGIN")` y `use_pool=False`. Al cerrarla con `COMMIT` o `ROLLBACK`, vuelve a haberlo.
- MySQL, y MariaDB en async: un `INSERT … RETURNING`. El driver no dice que haya escrito.
- PostgreSQL: un `SELECT` que llama a una función que escribe.
- SQL Server: un DDL, que ahí también hay que confirmar. Además, tras el primer aviso no se repite, aunque hagas `commit()` en la conexión.

### Consultas de solo lectura (`read_only`)

`read_only=True` ejecuta la consulta en una transacción que termina siempre en `rollback`. Lo que impide cada motor:

| Motor | Cómo se protege |
|---|---|
| PostgreSQL | Transacción de solo lectura. Solo admite una sentencia por llamada (10.2.0 en sync; asyncpg ya lo hacía) |
| MySQL, MariaDB | Transacción y sesión de solo lectura: también falla el DDL (10.2.0). No impide `SELECT … INTO OUTFILE` |
| Oracle | Transacción de solo lectura. Lo que no sea `SELECT` o `WITH` se rechaza sin enviarlo, con `READ_ONLY_NOT_A_QUERY` (10.2.0) |
| SQLite | `PRAGMA query_only` |
| HSQLDB | Sesión de solo lectura |
| SQL Server | **No tiene solo lectura.** Los cambios se deshacen al terminar, pero un texto con `COMMIT` puede confirmarlos |

#### Cambios sin confirmar en la misma conexión

Una consulta con `read_only=True` empieza y termina con un `rollback`. Si la conexión tiene cambios tuyos sin confirmar, no se ejecuta:
lanza `DatabaseOperationError` con el código `READ_ONLY_PENDING_CHANGES` y no toca nada. Haz antes `commit()` o `rollback()`, o lanza la
consulta con otro manager. Haber hecho solo un `SELECT` no cuenta como cambio.

| Motor | Qué se detecta |
|---|---|
| PostgreSQL | Que se haya escrito algo o bloqueado filas (`SELECT … FOR UPDATE`). En async, cualquier `conn.transaction()` abierta |
| Oracle | Que se haya escrito algo |
| SQLite | Una transacción abierta con `BEGIN`, aunque no se haya escrito nada |
| MySQL, y MariaDB en async | Una escritura, o una transacción abierta a mano. También un `SELECT` seguido de un `SET`. **No** se detecta una escritura que devuelve filas, como `INSERT … RETURNING` |
| MariaDB en sync, SQL Server | **Nada**: su driver no lo dice |
| HSQLDB | No aplica: confirma cada sentencia |

**Lo que no se detecta se sigue deshaciendo sin aviso.** También en el manager síncrono con PostgreSQL 9.6, y con PostgreSQL si un error ya ha anulado la
transacción, aunque se pudiera volver a un `SAVEPOINT`.

Afecta sobre todo a quien conserva la conexión entre una escritura y la consulta: con `use_pool=False` o en SQLite.

#### SQL escrito por otras personas

`read_only=True` protege de un error, no de quien quiera saltárselo. Para ejecutar SQL escrito por otras personas:

1. Usa un usuario de base de datos **sin permisos de escritura**. Es la única garantía completa, sobre todo en SQL Server
   y frente a las funciones que `validate_read_only` no conoce (la lista está en `validators_system.md`).
2. Pasa antes el SQL por [`validate_read_only`](validators_system.md).
3. Ejecútalo con `read_only=True`.

## 3. Componentes y Clases

| Clase | Responsabilidad |
|---|---|
| `SyncQueryExecutor` | Ejecución sync de queries registradas y libres |
| `AsyncQueryExecutor` | Ejecución async de queries registradas y libres |
| `ResultNormalizer` | Conversión de resultados crudos de driver a tipos estables (`Row`, `Rows`, `RowOrNone`) |

## 4. Dependencias y Requisitos

| Dependencia | Propósito | Requerida | Comportamiento sin ella |
|---|---|---|---|
| `QueryRegistry` (interno) | Almacenamiento de queries nombradas | Solo para `execute_query_*` | `QueryNotFoundError` en toda query por nombre |
| `QueryResolver` (interno) | Validación e interpolación del SQL | Solo para `execute_query_*` | Idem |
| Conexión BD (vía provider) | Ejecución de sentencias SQL | Sí | Sin conexión no hay ejecución |

## 5. Ejemplos Relacionados

- [Ejemplo: Ejecución de Consultas](../examples/query_execution_example.md) — Queries libres y registradas con `SyncQueryExecutor`
