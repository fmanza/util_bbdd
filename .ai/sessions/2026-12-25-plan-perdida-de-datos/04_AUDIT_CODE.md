# AUDIT_CODE: pérdida de datos (10.1.0)

**Veredicto: APROBADO CON CONDICIONES.** Las condiciones son los límites conocidos y lo no verificado, al final.

## Revisión independiente

Un segundo agente, solo lectura, sobre `c586f4fa..HEAD`. Diez hallazgos, todos corregidos:

| # | Gravedad | Hallazgo | Corrección |
|---|---|---|---|
| 1 | Alta | DP-1 seguía abierto si el origen no tenía las FK del destino, o con ciclos: el `DELETE` del padre arrastraba a la hija del volcado y, con ella, a una ajena | Se vacían las hijas primero según las FK del **destino** y se sigue la cadena de `ON DELETE` |
| 2 | Media | Regresión: `ParallelOptions.partition_column` que no está en la tabla daba `KeyError` | `matching_keys` solo mira las columnas de la PK |
| 3 | Media | BK-16 en paralelo se comprobaba en cada partición, con otras ya confirmadas | `require_numbers` antes de repartir |
| 4 | Media | BK-16 no cubría PK `FLOAT` ni `DOUBLE` | `Float` no hereda de `Numeric` en SQLAlchemy 2.1: se añade |
| 5 | Baja | Un `NaN` junto a textos: psycopg rechazaba la lista | Pasa a nulo |
| 6 | Baja | Claves `float32` hacia `NUMERIC`: una que no cabía anulaba todas | Se usa su texto más corto |
| 7 | Baja | MySQL y MariaDB guardan con exponente desde `1e15`, no desde `1e16` | Límite corregido |
| 8 | Baja | En `AUTOCOMMIT`, PostgreSQL rechaza `SAVEPOINT` y las huérfanas salían `unverified` | SAVEPOINT solo dentro de una transacción de PostgreSQL |
| 9 | Baja | PK de tipo `DOMAIN` en PostgreSQL: BK-01 seguía abierto | Se mira el tipo base |
| 10 | Baja | Oracle: hija oculta con otra visible pero desactivada | ORA-02266 solo lo causa una FK activa: si ninguna visible lo está, no se vacía |

Al medir los drivers de SQL Server salió otro: `mssql-python` guarda `1234.0` como `1234`. Corregido.

## Comprobaciones

| Comprobación | Resultado |
|---|---|
| Suite completa | 10.443 correctas, 0 fallidas, 1.513 omitidas (casi todas, integración sin servidor) |
| `ruff check`, `ruff format`, `mypy` | Limpios |
| `gen_error_codes.py --check`, `gen_arquitectura_capas.py`, `zensical build --strict` | Correctos |
| Integración de claves y volcados | Correcta en PostgreSQL 17, MySQL 8.4, MariaDB 11.4, SQL Server 2022, Oracle 23 y Oracle 11 (thick) |
| Resto de `tests/integration` | Correcto. 80 pruebas fallaron al lanzar los motores a la vez (comparten nombres de base) o con otro usuario de Oracle. Repetidas en serie pasan todas salvo dos (`test_the_bench_user_can_only_create_some_names`, MySQL y MariaDB), que piden el usuario del banco y fallan igual en `develop` |

## Rendimiento

UPDATE y DELETE de 1 M de filas, PK entera, texto y decimal, PostgreSQL y MySQL, 4 pasadas por versión en orden alterno.

- Medianas entre −9,3 % y +4,1 %. Por encima del 2 % en PostgreSQL: DELETE con PK entera (+2,9 %; mínimo +0,4 %), UPDATE decimal (+3,5 %) y DELETE decimal (+4,1 %).
- Decimal, repetido con 6 pasadas tras aligerar el código: UPDATE +3,3 %, DELETE −1,2 %.
- UPDATE decimal con 300.000 filas, sin escritura diferida y separando cliente y servidor, 6 pasadas: total 0,0 %, CPU del cliente +1,3 %, servidor −0,8 %. Se atribuye el +3,3 % a la variación del servidor.

## Límites conocidos

- `float` hacia una PK de texto: algunos valores no corresponden a ninguna fila, según el driver (tabla en `docs/api/bulk_crud.md`).
- `bulk_delete_from_chunks`: BK-16 se comprueba por bloque; los anteriores pueden estar confirmados.
- Una hija que el usuario no ve junto a otra activa que sí ve: solo se protege la visible.

## No verificado

- HSQLDB.
- `pyodbc` y `mssql-python`: solo la ida y vuelta de claves numéricas en una PK de texto.
- La web (`util_bbdd_web`) con esta versión.
