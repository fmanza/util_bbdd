# IMPLEMENT: pérdida de datos (10.1.0)

Rama `fix/perdida-de-datos-10-1-0`, desde `develop` (`c586f4fa`). Decisiones aprobadas: D-1 a D-4 con la opción recomendada.

| Commit | Hallazgos | Punto central |
|---|---|---|
| `fix(bulk): comparar la clave con el tipo de la PK` | BK-01, BK-04, BK-16, BK-17 | `bulk/_support/key_values.py` |
| `fix(bulk): rechazar UPDATE y DELETE con la clave primaria incompleta` | BK-02 | `bulk/_support/validation.py` |
| `fix(bulk): no perder la carga si falla la búsqueda de huérfanas` | BK-03 | `bulk/_execution/maintenance.py` |
| `fix(dump): no tocar tablas fuera del volcado ni vaciar el origen` | DP-1, DP-2, DP-3, DP-5 | `dump/_cleanup.py`, `metadata/facts.py` |
| `fix(connection): respetar autocommit en el pool de MariaDB` | CON-6 | `connection/mariadb/pool_connection_mariadb.py` |

## Cambios respecto al plan

- **BK-17**: el plan enviaba el lote fila a fila. No bastaba: en Oracle el UPDATE fila a fila también cambiaba la fila vecina con un `float`. La clave que no cabe exacta pasa a nulo, que no coincide con ninguna fila, y el lote sigue por su vía rápida.
- **BK-04**: un `float` con exponente no lanza error; no coincide con ninguna fila.
- **CON-6**: `conn.autocommit = False` no era fiable. Tras el reinicio de la sesión, el driver compara con un estado antiguo y no siempre envía la sentencia: en 4 usos seguidos quedaban 2 filas grabadas pese al `rollback()`. Se fija con SQL, en la misma sentencia que `SET NAMES`.

## Encontrado y fuera del plan

Fallos anteriores a este cambio, reproducidos también en 10.0.2. No pierden datos. Corregidos después, a petición del usuario
y en la misma versión:

- **PostgreSQL**: con las opciones por defecto, cargar o actualizar una tabla con una columna `CHAR(n)` fallaba (`cannot find a dumper for type bpchar`). psycopg no tiene conversor binario para `bpchar`; se usa el de `text`, que envía lo mismo (`PostgresCopyStrategy._DUMP_AS`).
- **Oracle**: con una PK `CHAR` y un texto más corto que la columna, `preview` contaba 0; el UPDATE y el DELETE sí encontraban la fila. La colección es `VARCHAR2` y Oracle la compara con `CHAR` contando el relleno; ahora cada elemento se convierte a `CHAR` (`_count_oracle`). 200.000 claves: 0,51 s, frente a 2,10 s por la vía de 7.1.0.
