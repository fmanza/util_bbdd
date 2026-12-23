# ADR-007: Lectura consistente entre tablas en el volcado

## 1. Contexto y Problema

El volcado abre una conexión y una transacción por tabla. Cada tabla se ve en un momento distinto. Si el origen recibe escrituras mientras tanto, el destino puede quedar en un estado que nunca existió.

**Reproducido** en los seis motores que admite el volcado (`tests/integration/test_dump_read_consistency.py`): tras copiar `pedido`, otra conexión añade un pedido y su línea en una sola transacción. El volcado termina en `success`, con `row_difference = 0` en las dos tablas, y el destino tiene una línea sin pedido.

En los motores donde se comprueban las FK, el fallo aparece como FK `failed` (`docs/guides/dump_guide.md`, «No hay una foto única del origen»). Si la relación no está declarada como FK, nadie lo ve.

Con rangos de PK pasa incluso dentro de una tabla: el mínimo y el máximo, la muestra y cada rango usan conexiones distintas.

**Fuerzas en conflicto**: exactitud, paralelismo, permisos en el origen y coste para quien escribe en el origen mientras dura el volcado.

## 2. Decisión

Opción nueva, apagada por defecto: `DumpConfig.read_consistency: Literal["off", "snapshot"] = "off"`.

Con `"snapshot"`, **todas** las lecturas de datos del origen ven el mismo instante. Si no se puede garantizar, el volcado falla antes de tocar el destino.

Un único punto, `dump/_source_snapshot.py`, entrega las conexiones de lectura. Tiene dos modos, y el motor decide cuál:

| Modo | Motores | Cómo | Paralelo |
|---|---|---|---|
| **Compartido** | PostgreSQL | Una transacción `REPEATABLE READ` exporta su foto; cada lector la importa | Sí |
| **Conexión única** | MySQL, MariaDB, SQL Server, Oracle, SQLite | Una transacción lee todas las tablas, una tras otra | No |

La foto se toma tras planificar y antes de contar, vaciar o desactivar nada. Se cierra al terminar la carga, también si hay error o cancelación.

### Qué ofrece cada motor

| Motor | Mecanismo | Requisitos | Coste mientras dura | Qué lo rompe |
|---|---|---|---|---|
| PostgreSQL | `pg_export_snapshot()` y `SET TRANSACTION SNAPSHOT` [1, 2]. Es lo que usa `pg_dump -j` [3] | Misma base. La foto solo se puede importar mientras siga abierta la transacción que la exportó [2] | `VACUUM` no puede retirar las filas muertas que la foto aún ve [4] | `TRUNCATE` y los `ALTER TABLE` que reescriben: la tabla se ve **vacía** si aún no se había leído [5] |
| MySQL | `START TRANSACTION WITH CONSISTENT SNAPSHOT` en `REPEATABLE READ` [6] | Tablas InnoDB | Crece el *undo* [7]. Los `ALTER` del origen esperan al final [8] | `DROP` y algunos `ALTER`: `ER_TABLE_DEF_CHANGED` [9] |
| MariaDB | Igual que MySQL [10] | Tablas InnoDB | No confirmado en su documentación | Igual (`mariadb-dump` avisa de ese error [11]) |
| SQL Server | Aislamiento `SNAPSHOT` [12] | `ALLOW_SNAPSHOT_ISOLATION ON` en la base [12] | Versiones en `tempdb`, o en la propia base con ADR. Si se llena, la lectura falla (3958, 3966) [13] | Un DDL sobre un objeto que la transacción lee [13] |
| Oracle | `SET TRANSACTION READ ONLY` [14] | Ninguno especial. No vale para el usuario `SYS` [14] | Depende del *undo* | «Snapshot too old» (`ORA-01555`) [15] y cambio de estructura (`ORA-01466`) [16] |
| SQLite | Una transacción de lectura [17] | — | En modo WAL no bloquea. En modo clásico, quien escribe espera a que terminen los lectores [17] | — |

HSQLDB no entra: `dump/` no lo menciona.

Compartir la foto entre conexiones solo está descrito como función propia en PostgreSQL. En MySQL se consigue parando las escrituras un momento: es lo que hace MySQL Shell con `FLUSH TABLES WITH READ LOCK` y el permiso `RELOAD` [18]. En Oracle se puede fijar un número de cambio con `AS OF SCN`. En SQL Server, la documentación consultada no describe ninguna forma para transacciones `SNAPSHOT`.

## 3. Consecuencias

| Tipo | Descripción |
|---|---|
| Ventaja | El destino es una copia de un instante real del origen |
| Ventaja | El recuento del origen y la lectura coinciden: `row_difference` distinto de `0` ya no puede venir del origen |
| Ventaja | PostgreSQL conserva el paralelo |
| Compromiso | En los demás motores se lee una tabla cada vez |
| Compromiso | La transacción del origen dura todo el volcado |
| Compromiso | No se usa la copia dentro del servidor: lee por la conexión del destino, fuera de la foto |
| Riesgo aceptado | Un DDL en el origen durante el volcado puede hacer fallar tablas. En PostgreSQL, un `TRUNCATE` concurrente no da error: la tabla se vería vacía. Lo evita bloquear las tablas en `ACCESS SHARE`, como hace `pg_dump` [3], y hacerlo **antes** de la primera lectura, que es cuando se fija la foto [22]. A cambio, los `TRUNCATE` y `ALTER` del origen esperan al final |

### Detalles que hay que conservar

- **PostgreSQL**: la conexión que guarda la foto no hace nada durante la carga, así que se le quita el tiempo máximo de inactividad con
  `SET LOCAL idle_in_transaction_session_timeout = 0`. Ocupa una conexión del pool, que se descuenta al calcular los hilos.
- **SQL Server y SQLite** no fijan la foto al abrir la transacción, sino en la primera lectura: se lee una fila al abrir.
- **Oracle**: con un engine en `AUTOCOMMIT`, cada sentencia cerraría la transacción y la foto se perdería sin error. La conexión de la foto se
  pone siempre en `READ COMMITTED` antes de `SET TRANSACTION READ ONLY`.
- **Conexión perdida**: las tablas que faltan quedan en `error` (`DUMP_CONSISTENT_READ_LOST`). Nunca se abre otra foto a mitad.

### Coste medido (2026-12-23)

Ocho tablas independientes, 440.000 filas, origen y destino en el mismo servidor, mediana en segundos:

| Motor | `"off"`, 1 tabla | `"snapshot"` | `"off"`, 4 tablas | `"snapshot"` pidiendo 4 | `server_side_copy="auto"` |
|---|---|---|---|---|---|
| PostgreSQL | 2,32 | 2,12 | 1,74 | 1,87 | 1,81 |
| MySQL | 7,58 | 7,80 | 5,08 | 7,25 | 3,48 |
| MariaDB | 5,78 | 5,64 | 4,53 | 5,32 | 2,02 |
| SQL Server | 6,04 | 5,97 | 5,39 | 5,98 | 1,51 |
| Oracle | 4,05 | 3,72 | 3,67 | 3,89 | 3,00 |

La tabla mayor tenía el 45 % de las filas: con tablas más parejas, la pérdida del paralelo sería mayor. No se midió con los dos lados en
máquinas distintas.

## 4. Alternativas Consideradas

| Alternativa | Pros | Contras | Motivo de rechazo |
|---|---|---|---|
| No hacer nada y documentarlo | Sin coste | Es lo que hay; el fallo es silencioso sin FK | No resuelve el problema |
| Activarla por defecto | Más seguro | Más lenta en cinco motores, y falla en SQL Server sin la opción de base de datos | Rompería volcados que hoy funcionan |
| Seguir con un aviso si no se puede | Nunca falla | Quien pidió exactitud recibe otra cosa | Contradice la opción |
| Bloquear las tablas del origen | Vale en todos | Para las escrituras del origen durante todo el volcado | Coste inaceptable en producción |
| MySQL y MariaDB: `FLUSH TABLES WITH READ LOCK` para abrir varios lectores | Conserva el paralelo | Permiso alto y parada breve de **todo** el servidor | Demasiado invasivo para una herramienta web |
| Oracle: `AS OF SCN` | Conserva el paralelo | Permiso `FLASHBACK` por tabla [19]; hay que cambiar cada consulta; `UNDO_RETENTION` no garantiza que los datos sigan ahí [20] | La medida no lo justifica: la pérdida en Oracle fue del 6 % |
| SQL Server: *database snapshot* | Copia estable, admite paralelo | La crea un administrador; más E/S en el origen [21] | No necesita código: el usuario apunta la conexión de origen a esa base. Comprobado en el banco, también con cuatro tablas a la vez |
| Leer de una réplica parada | Sin carga en producción | No todos la tienen | Se mantiene como consejo en la guía |

## 5. Estado y Revisión

**Estado:** ACEPTADO (9.10.0). Sesión `2026-12-23-plan-ficheros-consistencia-listados-excel`

Fecha de última revisión: 2026-12-23

## Fuentes

Consultadas el 2026-12-23.

1. [PostgreSQL: SET TRANSACTION](https://www.postgresql.org/docs/current/sql-set-transaction.html)
2. [PostgreSQL: funciones de sincronización de fotos](https://www.postgresql.org/docs/current/functions-admin.html)
3. [PostgreSQL: pg_dump](https://www.postgresql.org/docs/current/app-pgdump.html)
4. [PostgreSQL: VACUUM](https://www.postgresql.org/docs/current/routine-vacuuming.html) y [tiempos máximos](https://www.postgresql.org/docs/current/runtime-config-client.html)
5. [PostgreSQL: limitaciones de MVCC](https://www.postgresql.org/docs/current/mvcc-caveats.html)
6. [MySQL: START TRANSACTION](https://dev.mysql.com/doc/refman/8.4/en/commit.html)
7. [MySQL: InnoDB Multi-Versioning](https://dev.mysql.com/doc/refman/8.4/en/innodb-multi-versioning.html)
8. [MySQL: Metadata Locking](https://dev.mysql.com/doc/refman/8.4/en/metadata-locking.html)
9. [MySQL: Consistent Nonlocking Reads](https://dev.mysql.com/doc/refman/8.4/en/innodb-consistent-read.html)
10. [MariaDB: START TRANSACTION WITH CONSISTENT SNAPSHOT](https://mariadb.com/kb/en/enhancements-for-start-transaction-with-consistent-snapshot/)
11. [MariaDB: mariadb-dump](https://mariadb.com/kb/en/mariadb-dump/)
12. [SQL Server: SET TRANSACTION ISOLATION LEVEL](https://learn.microsoft.com/en-us/sql/t-sql/statements/set-transaction-isolation-level-transact-sql?view=sql-server-ver17)
13. [SQL Server: bloqueos y versiones de fila](https://learn.microsoft.com/en-us/sql/relational-databases/sql-server-transaction-locking-and-row-versioning-guide?view=sql-server-ver17)
14. [Oracle 19c: SET TRANSACTION](https://docs.oracle.com/en/database/oracle/oracle-database/19/sqlrf/SET-TRANSACTION.html)
15. [Oracle: ORA-01555](https://docs.oracle.com/en/error-help/db/ora-01555/)
16. [Oracle: ORA-01466](https://docs.oracle.com/en/error-help/db/ora-01466/)
17. [SQLite: aislamiento](https://www.sqlite.org/isolation.html)
18. [MySQL Shell: utilidades de volcado](https://dev.mysql.com/doc/mysql-shell/8.4/en/mysql-shell-utilities-dump-instance-schema.html)
19. [Oracle 19c: SELECT, `flashback_query_clause`](https://docs.oracle.com/en/database/oracle/oracle-database/19/sqlrf/SELECT.html)
20. [Oracle 19c: Flashback](https://docs.oracle.com/en/database/oracle/oracle-database/19/adfns/flashback.html)
21. [SQL Server: database snapshots](https://learn.microsoft.com/en-us/sql/relational-databases/databases/database-snapshots-sql-server?view=sql-server-ver17)
22. [PostgreSQL: LOCK](https://www.postgresql.org/docs/current/sql-lock.html)
