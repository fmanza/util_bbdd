# Migración a la API 11.0

## 1. Objetivo

Adaptar el código que usa `util_bbdd` 10.x a 11.0.0. Afecta a quien:

- escribe con `execute_custom_*` o `execute_query_*`: **lo escrito queda guardado**;
- usa SQLite con un Engine de la librería (`BulkCrud`, `dump`): **borrar un padre puede borrar también sus hijas**;
- indica `tls_ca`, `tls_cert` o `tls_key` sin un `tls_mode` que los use: la conexión da error;
- captura `DatabaseConfigurationError` al crear un `SyncDatabaseManager`: **no poder conectar es ahora solo `ConnectionError`**;
- guarda huellas de `dump`: **las de 10.x ya no coinciden**.

## 2. Qué cambia

| Caso | 10.x | 11.0 |
|---|---|---|
| `execute_custom_many("INSERT …")` sin transacción abierta | Dependía del motor y del pool; en varios se perdía o daba error | Se guarda y devuelve `[]` |
| `execute_custom_*` que falla, agota el plazo o se cancela | La transacción podía quedar abierta | Se deshace |
| `SELECT … FOR UPDATE` o `SET LOCAL` sin transacción propia | Con `use_pool=False` duraban hasta el siguiente `commit()` | Acaban con la llamada |
| SQLite, borrar con `BulkCrud` un padre con `ON DELETE CASCADE` | Las hijas quedaban huérfanas | Se borran también las hijas |
| SQLite, insertar con `BulkCrud` una fila huérfana | Se guardaba | `IntegrityError` |
| SQLite, volcado con filas huérfanas | Se cargaban sin decirlo | Se cargan y salen como `failed` en `constraint_results` |
| SQLite, vaciar una tabla a la que apunta otra que no se vuelca, sin `ON DELETE` | Se vaciaba y la otra quedaba huérfana | La tabla queda en `error`, sin vaciar |
| `dump`, el origen gana una columna que el destino ya tenía | La huella no cambiaba | La huella cambia y `run(expected_fingerprint=…)` no escribe nada |
| `SyncDatabaseManager` con pool y el servidor inalcanzable o las credenciales mal | `PoolOpeningError`, a la vez `ConnectionError` y `DatabaseConfigurationError` | `PoolOpeningError`, solo `ConnectionError` |
| Certificado que el `tls_mode` no usa | Aviso en el log | `InvalidArgumentError` (`CONNECTION_TLS_FILES_UNUSED`) |

## 3. Antes de actualizar

1. **Busca escrituras con `execute_custom_*` y `execute_query_*`.** Las que antes no se guardaban, ahora sí. Si alguna era una prueba,
   usa `read_only=True` o una transacción propia (apartado 4).
2. **Busca filas huérfanas en tus bases SQLite.** Cada fila del resultado es una:

    ```python
    from util_bbdd import SyncDatabaseManager

    with SyncDatabaseManager("sqlite", {"database": "datos.db"}) as manager:
        for tabla, rowid, referida, _ in manager.execute_custom_many("PRAGMA foreign_key_check"):
            print(tabla, rowid, referida)
    ```

3. **Revisa las claves con `ON DELETE CASCADE`, `SET NULL` y `SET DEFAULT` en SQLite**: ahora actúan también con `BulkCrud`.
4. **Busca en el log los avisos de `tls_ca`, `tls_cert` y `tls_key`** (desde 10.2.0). Cada uno será un error.

## 4. Agrupar varias escrituras

Cada llamada se confirma por separado. Para que se guarden todas o ninguna, usa una sola conexión y abre la transacción:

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

- Una transacción que hayas abierto tú, con SQL o con el cursor nativo, no se confirma ni se deshace.
- En PostgreSQL y MariaDB basta un `SELECT` con el cursor nativo para abrirla. Ciérrala con `commit()` o `rollback()` antes de escribir con
  `execute_custom_*` en la misma conexión.
- Con `use_pool=False`, no escribas desde varias tareas async a la vez: comparten la transacción, y una escritura puede quedar pendiente. En sync,
  los hilos van de uno en uno, pero lo que escriban entra en la transacción que otro haya abierto con `BEGIN`.
- Con pool, un texto que abre una transacción tiene que terminarla él mismo con `COMMIT`. Si no, lo que haya escrito se pierde y se avisa en el
  log, también en SQL Server. En SQLite sigue abierta, porque su pool tiene una sola conexión.
- Si llamabas a `manager.get_connection().commit()` después de escribir, puedes dejarlo: no hace nada.
- **SQL Server con `use_pool=False` es la excepción**: su driver no dice si hay una transacción abierta. La llamada no confirma, avisa en el
  log y hay que terminar con `manager.get_connection().commit()`.
- Oracle, y los demás casos: [Transacciones y confirmación](../api/query_execution.md#transacciones-y-confirmacion).

## 5. SQLite

Los Engine de `get_sqlalchemy_engine()`, `SQLAlchemyEngineFactory` y `AsyncSQLAlchemyEngineFactory` comprueban las claves foráneas, como ya
hacía el manager. Un `create_engine()` propio no cambia.

- **`BulkCrud`**: carga antes las tablas referenciadas. En una tabla que se referencia a sí misma, ordena las filas con los padres primero o
  declara la clave `DEFERRABLE INITIALLY DEFERRED`.
- **`dump`**: apaga las claves durante la carga, así que los ciclos y las autorreferencias se siguen cargando en cualquier orden.
  Después las enciende y busca huérfanas. Si una tabla que no se vuelca apunta a otra que se vacía, inclúyela en el volcado.
  Las tablas de un ciclo que no se puede vaciar quedan en `error` y sin cambios.
- **`dump` con una clave mal definida** (la columna referenciada no es clave primaria ni `UNIQUE`): con `truncate_target=True`, SQLite no deja
  vaciar la tabla referenciada, que queda en `error` (`foreign key mismatch`). Añade el índice único.
- **`dump` hacia `:memory:`**: no lo lances con una conexión del mismo Engine abierta en ese hilo. Las claves no se podrían apagar, y se avisa en el log.

Para volver al comportamiento anterior, desactiva las claves en cada conexión nueva:

```python
from sqlalchemy import event

engine = manager.get_sqlalchemy_engine()


@event.listens_for(engine, "connect")
def disable_foreign_keys(connection, _record):
    connection.execute("PRAGMA foreign_keys = OFF")


engine.dispose()  # las conexiones ya abiertas las tienen activadas
```

## 6. Huellas de `dump`

`DumpPlan.fingerprint()` cubre también las columnas que se copian, así que cambia en todos los volcados. Con una huella guardada,
`run(expected_fingerprint=…)` lanza `DumpPlanChangedError` sin escribir nada. Repite `plan()`, revísalo y guarda la huella nueva.
Si comparabas `DumpPlanTable.columns` aparte, ya no hace falta.

## 7. TLS

| Si indicas | Haz |
|---|---|
| `tls_ca` para validar el servidor | Añade `tls_mode="verify-full"`, o `"verify-ca"` si el nombre del servidor no figura en el certificado |
| Un certificado que no necesitas | Quítalo |
| `tls_key` sin `tls_cert` | Añade `tls_cert` |

`migrate_conn_params()` traduce `ssl_ca` con `ssl_verify_cert=False` (MySQL y MariaDB) a `tls_ca` con `tls_mode="require"`, que ahora se rechaza:
quita `tls_ca` o pide `verify-ca`.

No todos los drivers admiten los dos modos: [TLS por motor](connection_guide.md#tls-tls_mode). `build_conn_params()` da el mismo error sin
conectar, así que sirve para comprobar la configuración.

## 8. Errores al conectar

`PoolOpeningError` deja de heredar de `DatabaseConfigurationError`. Un fallo de conexión se captura igual con y sin pool, en sync y en async:

```python
from util_bbdd import SyncDatabaseManager
from util_bbdd.exceptions import ConnectionError

try:
    manager = SyncDatabaseManager("postgresql", conn_params)
except ConnectionError as error:  # antes, DatabaseConfigurationError
    print("No se puede conectar:", error)
```

- `DatabaseConfigurationError` queda para otros fallos, como un `queries_file` que no existe. Si capturabas los dos casos con ella, captura las
  dos clases.
- El código del error (`code`) no cambia: `DATABASE_CONFIGURATION_ERROR`, o `CONNECTION_ERROR` en SQL Server.
- En async, Oracle con pool no conecta en `init()`: el error aparece en la primera consulta, como `DatabaseOperationError`. No ha cambiado.

## 9. Verificación

- Escribe con `execute_custom_many` y lee el resultado con otro manager.
- En SQLite, `PRAGMA foreign_key_check` no devuelve filas y `result.constraint_results` no tiene ningún `failed`.
- Las conexiones con certificados abren sin `CONNECTION_TLS_FILES_UNUSED`.
