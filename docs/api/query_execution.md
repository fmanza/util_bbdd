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
| `pooled` | `bool` | Si `connection_provider` da a cada llamada una conexión solo para ella, como un pool (11.0.0) | `False` por defecto. Sin él, SQL Server no confirma |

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
- Una sentencia que no devuelve filas, como un `INSERT`, da `[]` o `None`. Los cambios quedan guardados: ver
  [Transacciones y confirmación](#transacciones-y-confirmacion).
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
| `DatabaseOperationError` | Cualquier otro error de ejecución (conexión caída, SQL inválido, confirmación fallida), con el original en `__cause__` |
| `DatabaseOperationError` | También si no se puede leer un LOB del resultado (10.4.0); antes la celda llegaba como `""` |
| `DatabaseOperationError` (`READ_ONLY_PENDING_CHANGES`) | `read_only=True` con cambios sin confirmar en la misma conexión (ver [más abajo](#cambios-sin-confirmar-en-la-misma-conexion)) |

### Transacciones y confirmación

Desde 11.0.0, `execute_query_*` y `execute_custom_*` cierran la transacción que abren: confirman si la sentencia va bien y deshacen si
falla, si se agota el plazo o si se cancela. Lo que ya estuviera abierto en la conexión es de quien lo abrió y no se toca.

| Situación | Qué hace la llamada |
|---|---|
| No había transacción abierta | `commit()` al terminar; `rollback()` si hay un error |
| Había una transacción abierta (tuya) | Nada: la cierras tú con `commit()` o `rollback()` |
| La sentencia es `BEGIN`, `START TRANSACTION`, `SAVEPOINT`… | Con `use_pool=False`, nada: queda abierta para las llamadas siguientes. Con pool, la llamada siguiente puede usar otra conexión: si el texto no acaba en `COMMIT`, lo que haya escrito se pierde, con un aviso en el log. En SQLite el pool tiene una sola conexión y la transacción sigue abierta |
| `read_only=True` | `rollback()`, como antes |
| La conexión está en `autocommit`, y siempre en HSQLDB | Nada: ya confirma cada sentencia |
| SQL Server con pool | `commit()` al terminar, también si el texto lleva `SET TRANSACTION` o `BEGIN TRAN … COMMIT`. Si deja abierto un `BEGIN TRAN`, no confirma: se deshace y se avisa en el log. Lo que va detrás de un `COMMIT` tuyo se confirma, aunque empiece otro `BEGIN TRAN` (en async da error) |
| SQL Server con `use_pool=False` | **No confirma** y avisa en el log: su driver no dice si había una transacción tuya |

Una sentencia que no devuelve filas da `[]` (`_many`), `None` (`_one`) o un resultado sin columnas (`_result`).

Para agrupar varias escrituras hace falta la misma conexión, así que usa `use_pool=False` y abre tú la transacción:

```python
with SyncDatabaseManager("postgresql", conn_params, use_pool=False) as manager:
    manager.execute_custom_many("BEGIN")
    try:
        manager.execute_custom_many("INSERT INTO pedidos (id) VALUES (1)")
        manager.execute_custom_many("INSERT INTO lineas (pedido) VALUES (1)")
        manager.execute_custom_many("COMMIT")
    except Exception:
        manager.execute_custom_many("ROLLBACK")
        raise
```

`BEGIN` abre una transacción en PostgreSQL, MySQL, MariaDB y SQLite. En Oracle, `BEGIN … END` es un bloque PL/SQL: empieza con
`SET TRANSACTION READ WRITE`. En SQL Server sin pool, termina con `manager.get_connection().commit()`: el driver abre su propia transacción
y un `COMMIT` escrito en SQL no la cierra.

Casos que conviene conocer:

- **Si falla la confirmación**, por ejemplo por una clave foránea aplazada, se lanza `DatabaseOperationError` con «no se pudo confirmar la
  transacción», y los cambios no se guardan. Si lo que falla es la conexión, no se puede saber si el servidor llegó a confirmar.
- **Una lectura tuya con el cursor nativo también abre transacción** en PostgreSQL y en MariaDB síncrono. Con `use_pool=False`, lo que escribas
  después con `execute_custom_*` queda pendiente hasta tu `commit()`.
- **El plazo no cuenta durante la confirmación.** Si se cancela una llamada async mientras confirma, se espera a que termine (10 segundos como
  máximo): los cambios pueden quedar guardados.
- **`SELECT … FOR UPDATE` y `SET LOCAL`** solo duran lo que dura la llamada, salvo dentro de una transacción tuya.
- **MariaDB en sync, filas que no se pueden decodificar**: la consulta se repite para leerlas como bytes. Una escritura (`INSERT … RETURNING`)
  solo se repite si la primera se puede deshacer; en una transacción tuya, con autocommit, en tablas MyISAM o con `CALL`, da
  `DatabaseOperationError`. En ese caso ya se ha ejecutado una vez: comprueba sus cambios antes de volver a lanzarla.
- **MySQL, y MariaDB en async**: el driver no ve como pendiente una escritura tuya que devuelve filas (`INSERT … RETURNING`) hecha con el
  cursor nativo. La llamada siguiente en esa conexión la confirma o la deshace. Abre la transacción con `BEGIN`.
- **SQL Server en async**: cancelar una consulta, o agotar su plazo, la detiene en el servidor. Si este no responde, la cancelación puede tardar
  unos 30 segundos y esa conexión no vuelve al pool.
- **SQLite** confirma cada sentencia por su cuenta: en async, cancelar una escritura no garantiza que no se guarde.
- **`BEGIN` tras un comentario anidado** (`/* a /* b */ c */ BEGIN`) no se reconoce como tuyo: escribe `BEGIN` solo.
- **Varios hilos con una sola conexión** (`use_pool=False`): las llamadas van de una en una y cada una confirma lo suyo. Si un hilo abre una
  transacción con `BEGIN`, lo que escriban los demás entra en ella.
- **Varias tareas async con una sola conexión**: comparten la transacción, y una escritura puede quedar pendiente o deshacerse con el error de
  otra. Escribe de una en una, o usa el pool.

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

Afecta a quien escribe con el cursor nativo o dentro de una transacción propia y lanza la consulta en la misma conexión: con
`use_pool=False` o en SQLite. Lo escrito con `execute_custom_*` fuera de una transacción ya está confirmado, salvo en SQL Server sin pool.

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
