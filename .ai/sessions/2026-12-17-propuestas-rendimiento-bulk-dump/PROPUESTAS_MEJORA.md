# Propuestas de mejora: rendimiento de `bulk` y `dump`, util_bbdd_web y tipos entre motores

- Fecha: 2026-12-17 · util_bbdd 9.0.1 (`develop`, `e6916aa9`) · util_bbdd_web en solo lectura.
- Alcance: **solo propuestas**. Cada una se implementa después con su flujo (`/hotfix`, `/refactor`, `/new-feature`;
  commit `perf:` si es de rendimiento) y se mide antes de darla por buena.
- Etiquetas de evidencia: **medido** (cifra de esta sesión o de una sesión anterior, con su ruta) · **documentado**
  (fabricante o docs del proyecto) · **estimado** (razonamiento, sin medición) · **sin verificar**.

---

## 0. Resumen

En el volcado, la escritura se lleva el 45–75 % del tiempo, la lectura el 18–41 % y la preparación de filas el 6–18 %
(`.ai/sessions/2026-09-25b-performance-audit-dump-delta/audit_report_dump_delta_20260925.md:86`). Las palancas grandes
que quedan están en **cómo escribe cada motor** y en **no mover datos por el cliente cuando no hace falta**. La
preparación en Python ya se midió y se aparcó (Q8: ≈ 15 % en PostgreSQL, 3–7 % en el resto).

Las 10 propuestas con más retorno:

| # | Propuesta | Ámbito | Ganancia esperada | Evidencia | Esfuerzo | Riesgo |
|---|---|---|---|---|---|---|
| 1 | **P-00** Copia en el servidor (`INSERT … SELECT`) cuando origen y destino están en el mismo servidor | dump | Muy alta: ningún dato pasa por Python ni por la red | estimado | Medio | Medio |
| 2 | **P-02** INSERT por OPENJSON en SQL Server con pymssql (driver por defecto y el de la imagen Docker de la web) | bulk, dump, web | Alta: el UPDATE equivalente bajó de 163,1 a 4,8 s (200K filas) | medido (UPDATE) | Medio | Bajo-medio |
| 3 | **W-01** No repetir los `COUNT(*)` de la vista previa al aplicar el volcado | web | Alta en tablas grandes: 9–30 s por `COUNT(*)` de 23M filas | medido en la web | Bajo | Nulo |
| 4 | **P-01** `direct_path_load` de python-oracledb (≥ 3.4, modo thin) para escribir en Oracle | dump (bulk opt-in) | Alta (menos redo y CPU de servidor) | documentado, sin cifras | Medio | Medio |
| 5 | **TY-02** Oracle `NUMBER` sin precisión y `NUMBER(*,0)`: hoy → `DOUBLE PRECISION` (y PK → `INTEGER` de 32 bits) | migrate → dump | Fidelidad: pérdida de exactitud y desbordamiento | verificado en código | Bajo-medio | Bajo |
| 6 | **D-01** Adaptador por columna resuelto una vez: BLOB sin decodificar/recodificar, UUID, `time`, `timedelta`, NaN | bulk, dump | 1,1 ms/MB y 2 copias menos por valor LOB; fidelidad | medido | Medio | Bajo |
| 7 | **P-05** PostgreSQL: COPY binario con `set_types` y, en PG→PG, bloques COPY binarios sin decodificar | bulk, dump | Media (bytea viaja en hexadecimal: ×2 bytes) / alta en PG→PG | documentado | Medio | Medio |
| 8 | **TY-01** Validación previa de tipos en `DumpOrchestrator.plan()` (estrechamiento, LOB → VARCHAR, zona horaria, `''` → NULL en Oracle) | dump | Fidelidad; evita tablas en error a mitad del volcado | estimado | Medio | Bajo |
| 9 | **P-07** Lotes acotados por bytes además de por filas (lectura y escritura) | bulk, dump | Estabilidad con LOB (paquetes, buffers de 2 GB, memoria) | documentado | Medio | Bajo |
| 10 | **W-04 / W-05** Exponer `parallel_pk_ranges="auto"` y `manage_indexes="all"` en la web y subir el límite de 1 h de `dump_apply`/`bulk_apply` | web | SQL Server −37 % con rangos; sin volcados cortados a la hora | documentado / verificado | Bajo | Bajo |

Qué tipos se podrían elegir desde la web, y cuáles no deben poder elegirse: §4.1 (TY-13). Bug encontrado en esa
revisión: W-13 (la opción «IDENTITY» del plan de migración hacia Oracle falla siempre).

---

## 1. Fuentes y método

- **Código revisado** (lectura directa): `dump/orchestrator.py`, `dump/_source_reader.py`, `dump/_models.py`,
  `bulk/_execution/{insert_strategies,executors,_driver_quirks}.py`, `bulk/normalize.py`, `bulk/_support/sql_helpers.py`,
  `bulk/crud.py`, `_core/batching`, `migrate/_compat/type_map_*.py` y transformers; SQLAlchemy 2.1.10 instalado
  (`dialects/oracle/cx_oracle.py`: `auto_convert_lobs=True` por defecto, LOB → `str`/`bytes` con un búfer de 128 KB).
- **Sesiones previas** (para no repetir): roadmaps de bulk (`2026-10-01h`) y dump (`2026-09-25b`), Q8 (`2026-09-26z`),
  P-17 (`2026-09-24-refactor-p17-…`), ola 13 (`2026-12-11-ola13-carga-bulk`).
- **Tres revisiones en paralelo**: util_bbdd_web (bulk/dump), matriz de tipos de `migrate`/ruta de datos e investigación
  en internet sobre los drivers. Sus afirmaciones clave se han contrastado en el código o en el entorno; las que no,
  van marcadas.
- **Comprobado en el entorno** (`venv`): oracledb 26.2.0 tiene `Connection.direct_path_load(schema_name, table_name,
  column_names, data, *, batch_size)` y `Cursor.execute(..., fetch_lobs=, fetch_decimals=)`; pymssql 2.4.8 tiene
  `Connection.bulk_copy` y su docstring dice que **conserva la identidad** (`BCPKEEPIDENTITY`); `mssql-python` y `pyarrow`
  no están instalados.
- **Micro-mediciones** de esta sesión (sin BD, pandas 3.1.2, mejor de 3):

  | Caso | Resultado |
  |---|---|
  | BLOB de 1 MB × 2000 con UTF-8 válido: `dataframe_to_sql_columns` + `restore_binary_values` | 2,22 s (≈ 1,1 ms/MB); paso directo ≈ 0 |
  | Ídem con bytes aleatorios | 0,85 s (≈ 0,4 ms/MB) |
  | DELETE por lotes: `df[pk][a:b]` en cada lote frente a proyectar una vez (1M filas, lotes de 10K) | 0,015 s frente a 0,001 s → **descartado**, irrelevante |

---

## 2. Escritura por motor (`bulk` y `dump`)

Estado actual de la resolución (`bulk/_execution/insert_strategies.py:461-477`): PostgreSQL+psycopg → COPY en texto;
MySQL/MariaDB → `executemany` del driver; **Oracle, SQL Server, SQLite → `DefaultInsertStrategy`** (SQLAlchemy
`executemany` con un `dict` por fila, `:36-46`); SQL Server+pyodbc con `fast_executemany`.

### P-00 · Copia en el servidor cuando origen y destino comparten servidor (dump)

- **Hoy**: el dump siempre lee al cliente, construye DataFrames y vuelve a enviar las filas
  (`dump/orchestrator.py:971-989`), aunque origen y destino estén en el mismo servidor (es el caso del propio banco:
  `dump_src` → `dump_dst`). No hay ninguna propuesta previa de este tipo en `.ai/sessions/`.
- **Propuesta**: `DumpConfig.server_side_copy: Literal["off", "auto", "force"] = "off"` (opt-in al principio). Con
  `"auto"`, si las dos URL apuntan a la misma instancia y el usuario de destino puede leer el origen (sonda
  `SELECT … WHERE 1=0`), cada tabla se copia con una sentencia en el servidor:

  | Motor | Sentencia | Notas |
  |---|---|---|
  | PostgreSQL | `INSERT INTO dst (cols) OVERRIDING SYSTEM VALUE SELECT cols FROM src` | Solo misma base de datos (esquemas distintos) |
  | SQL Server | `SET IDENTITY_INSERT dst ON; INSERT INTO dst WITH (TABLOCK) (cols) SELECT … FROM [db].[esq].[src]` | `TABLOCK` en heap/tabla vacía: logging mínimo según el modelo de recuperación |
  | Oracle | `INSERT /*+ APPEND */ INTO dst (cols) SELECT … FROM esq.src` + `COMMIT` por tabla | Distinto de `APPEND_VALUES` (descartado): una sentencia por tabla, no por lote |
  | MySQL/MariaDB | `INSERT INTO db2.dst (cols) SELECT … FROM db1.src` | |

  Para tablas grandes, partir por rangos de PK reutilizando `_load_in_pk_ranges` (progreso, commit y paralelismo por
  rango). El renombrado de columnas (`col_name_map`) va en la lista del `SELECT`.
- **Limitaciones**: sin `on_error="isolate"` (se cae a la ruta actual), auditoría por tabla/rango en lugar de por
  lote, conversión de tipos implícita del motor (solo mismo motor).
- **Ganancia**: estimada muy alta (sin red ni Python). **Ojo**: el banco actual es justo este caso; medir también con
  origen y destino en servidores distintos para no sobrevalorar las otras palancas.
- **Esfuerzo** medio · **Riesgo** medio (privilegios, transacciones largas y undo en Oracle: commit por rango).

### P-01 · Oracle: `direct_path_load` (python-oracledb ≥ 3.4, solo thin)

- **Hoy**: `DefaultInsertStrategy`; INSERT de 1M filas ≈ 10,3 s en Oracle 23 Free (`docs/guides/benchmarks.md:145`).
  `APPEND_VALUES` se descartó (sesión `2026-09-26zc`).
- **Propuesta**: `OracleDirectPathInsertStrategy` (`supports_columns=True`, recibe tuplas) que llame a
  `raw_conn.direct_path_load(esquema, tabla, columnas, filas, batch_size=…)`. Opt-in: `ExecutionOptions` en `bulk` y
  `DumpConfig.oracle_write_mode="direct"` en el dump, activable solo si las constraints y triggers están desactivados
  (`dump/_constraints.py` ya lo hace), `on_error="raise"` y conexión thin; si no, `executemany`.
- **Restricciones** (documentadas): commit implícito (incompatible con `bulk_session` atómica y con `isolate`); sin
  triggers ni FK activas; una CHECK activa sobre un LOB da OCI-26065; LOB como `str`/`bytes`; columnas identity **sin
  verificar**.
- **Ganancia**: Oracle no publica cifras; reduce redo y CPU del servidor. Spike obligatorio con 1M filas y con una
  tabla con LOB.
- **Esfuerzo** medio · **Riesgo** medio (semántica de commit: la auditoría debe registrarlo como «commit por lote»).
- Fuente: <https://python-oracledb.readthedocs.io/en/latest/user_guide/batch_statement.html>

### P-02 · SQL Server + pymssql: INSERT por OPENJSON

- **Hoy**: con pymssql (driver por defecto de la librería y el de la imagen Docker de la web, `docker/Dockerfile:27`)
  el INSERT va por `insertmanyvalues` de SQLAlchemy a ~2.700 filas/s (`docs/guides/benchmarks.md:68`); pyodbc con
  `fast_executemany` va a ~49.000 (`bulk/crud.py:376-383`). La web midió el INSERT con pymssql 6,2× más lento.
- **Propuesta**: `MSSQLOpenJsonInsertStrategy` que reutilice la maquinaria de `bulk/_execution/mssql_update.py`
  (payload JSON, `CAST` por tipo, reglas de exactitud, nivel de compatibilidad ≥ 130, vuelta a la ruta actual para los
  lotes con valores que OPENJSON no convierte exactos):
  `INSERT INTO t (c1, …) SELECT c1, … FROM OPENJSON(:payload) WITH (c1 tipo '$[0]', …)`, con
  `SET IDENTITY_INSERT` cuando se conserva la identidad.
- **Evidencia**: el UPDATE por OPENJSON con pymssql bajó de 163,1 a 4,8 s con 200K filas (−97 %,
  `.ai/sessions/2026-12-11-ola13-carga-bulk/TRACEABILITY.md`). Para el INSERT se estima un orden de magnitud. Medir
  también con pyodbc (el UPDATE ganó −27 % a −36 %).
- **Por qué es la primera de SQL Server**: acelera la web sin cambiar su imagen Docker (W-07) y beneficia a dump y bulk.
- **Esfuerzo** medio (reutiliza U-13.6) · **Riesgo** bajo-medio (mismas reglas de tipos que el UPDATE: `DATETIME`
  truncado a ms, `Decimal` de pymssql; binarios por la ruta actual o en base64, **sin verificar**).

### P-03 · SQL Server + pymssql: reabrir `bulk_copy` solo para el dump

- **Hecho nuevo**: P-17 se descartó con pymssql 2.3.13 porque no conservaba la identidad ni aplicaba CHECK/FK. En
  pymssql 2.4.8 (instalado) el docstring de `Connection.bulk_copy` dice que conserva los valores de identidad
  (`BCPKEEPIDENTITY`). En el dump las constraints ya se desactivan y se validan después, así que la objeción de CHECK/FK
  no aplica.
- **Pendiente de comprobar**: sigue sin `KEEPNULLS` (un NULL explícito en una columna con DEFAULT recibe el DEFAULT:
  usar solo si ninguna columna insertada tiene DEFAULT); commit cada `batch_size`; el fallo con `DATE` de P-17;
  `decimal`, `datetime2`, `datetimeoffset` y `(max)` (los tests de pymssql no los cubren).
- **Propuesta**: spike que compare P-02 y P-03 en el mismo banco; quedarse con el que gane y sea exacto.
- **Esfuerzo** bajo-medio · **Riesgo** medio.

### P-04 · SQL Server: backend opcional `mssql-python` (largo plazo)

- Driver oficial de Microsoft (1.19.0, nov-2026): `cursor.bulkcopy()` con `keep_identity`, `keep_nulls`, `table_lock`,
  `check_constraints` (1.4.0) y `bulkcopy_arrow()` (1.13.0); lectura Arrow (1.5.0). Usa una **conexión dedicada**: sirve
  para el INSERT del dump, no para staging ni para la transacción del manager.
- Soporte de un dialecto SQLAlchemy para `mssql-python`: **sin verificar**. Esfuerzo medio-alto; tras P-02/P-03.
- Fuente: <https://learn.microsoft.com/sql/connect/python/mssql-python/python-sql-driver-mssql-python-bulk-copy-quickstart>

### P-05 · PostgreSQL: COPY binario y paso directo PG→PG

- **Hoy**: `COPY … FROM STDIN` en texto con `write_row` (`insert_strategies.py:200-213`); los `bytea` viajan en
  hexadecimal (el doble de bytes y el servidor los analiza).
- **a) COPY binario** con `copy.set_types()` derivado de los tipos reflejados; al principio solo en tablas con `bytea`
  o con tipos idénticos, y vuelta al texto si falla. Fijar psycopg ≥ 3.3.10 (corrige COPY binario con listas vacías
  anidadas).
- **b) PG→PG**: `COPY (SELECT cols FROM src) TO STDOUT (FORMAT BINARY)` → `COPY dst (cols) FROM STDIN (FORMAT BINARY)`
  pasando los bloques sin crear objetos Python (patrón documentado por psycopg), si los tipos coinciden columna a
  columna. Si P-00 aplica (mismo servidor), P-00 gana; esto es para PG→PG entre servidores.
- **Ganancia**: COPY binario «somewhat faster» según la documentación de PostgreSQL; el paso directo es alto (sin
  decodificar). **Esfuerzo** medio · **Riesgo** medio (el formato binario exige tipos exactos).
- Fuentes: <https://www.psycopg.org/psycopg3/docs/basic/copy.html> · <https://www.postgresql.org/docs/current/sql-copy.html>

### P-06 · MySQL/MariaDB: `LOAD DATA LOCAL INFILE` como opción con detección de capacidad

- Se descartó en el diseño de `MySQLMultiRowInsertStrategy` (seguridad de `local_infile` y fichero intermedio). Solo
  se propone como **opt-in** si cliente y servidor lo permiten (`@@local_infile`; en MySQL 8.4 viene OFF), con
  varias conexiones en paralelo como `util.importTable` de MySQL Shell.
- MySQL documenta «usually 20 times faster» frente a INSERT de una fila; frente al `executemany` multi-fila actual la
  ganancia será menor (**sin medir**). Si PyMySQL acepta un flujo en memoria o necesita fichero temporal: **sin
  verificar**. Prioridad baja.
- Vigilar MariaDB Connector/Python 2.0 (rc2): su benchmark de INSERT por lotes da 5.876 ops/s frente a 1.784 de PyMySQL.

### P-07 · Lotes acotados por bytes (lectura y escritura)

- **Hoy**: los lotes son de N filas; con LOB solo hay un aviso para destino MySQL/MariaDB
  (`dump/orchestrator.py:1721-1752`). En lectura Oracle, `arraysize = chunk_size` (`_source_reader.py:59-63`) con el
  búfer de 128 KB por LOB de SQLAlchemy (≈ 640 MB por columna LOB con 5.000 filas en modo thick, **sin verificar**).
- **Propuesta**: `BatchOptions(max_batch_bytes=…)` y `DumpConfig.max_chunk_bytes`: estimar los bytes por fila con el
  primer bloque (longitud de `str`/`bytes` + tamaño fijo por tipo) y recortar el lote. Evita `max_allowed_packet`
  (MySQL/MariaDB, también por parámetro), DPI-1015 (buffers de bind > 2 GB en oracledb) y la memoria de
  `fast_executemany`; permite lotes **más grandes** en tablas estrechas. Sustituye al aviso actual por un ajuste
  automático.
- **Esfuerzo** medio · **Riesgo** bajo.

### P-08 · pyodbc + columnas `(max)`: `setinputsizes` automático

- Con `fast_executemany`, SQLAlchemy omite `setinputsizes` (`_driver_quirks.py:28-45`); con `nvarchar(max)` y
  `varbinary(max)` pyodbc usa data-at-execution, con más memoria y peor rendimiento (issues #617 y #867 de pyodbc).
- **Propuesta**: en tablas con `(max)`, `cursor.setinputsizes` con `(SQL_WVARCHAR, 0, 0)` / `(SQL_VARBINARY, 0, 0)` en
  esas columnas. Spike con una tabla con LOB. **Esfuerzo** bajo · **Riesgo** bajo.

### P-09 · Oracle: `executemany` con tuplas posicionales (baja prioridad)

- Estrategia `supports_columns` con `cursor.executemany(sql, tuplas)` y `setinputsizes` por columna desde los tipos
  reflejados: evita un `dict` por fila y el procesado de parámetros de SQLAlchemy. Ganancia esperada pequeña (Oracle
  parece limitado por el servidor: el prefetch solo dio 1,16×, `benchmarks.md:109`). Útil como ruta de respaldo de P-01.

---

## 3. Canal del dump: lectura, preparación, recuentos y plan

### D-01 · Adaptador de valores por columna, resuelto una vez por tabla

- **Hoy**: `normalize_sql_literal` decodifica a `str` todo `bytes` que sea UTF-8 válido (`bulk/normalize.py:312-318`,
  `:375-376`) y `restore_binary_values` lo vuelve a codificar si el destino es binario (`bulk/_support/sql_helpers.py:109-135`).
  Además, NaN y `Decimal('NaN')` pasan a NULL sin aviso, y `uuid.UUID`, `time`, `timedelta` y los valores con zona
  llegan al driver sin convertir según el destino.
- **Medido**: la doble pasada cuesta ≈ 1,1 ms/MB (UTF-8 válido) u ≈ 0,4 ms/MB (binario) y dos copias transitorias de
  cada valor LOB.
- **Propuesta**: un `ColumnAdapter` por columna calculado con el tipo de destino reflejado y el primer valor no nulo:
  `bytes` tal cual si el destino es binario; `UUID` → `str` (o `.bytes` hacia `RAW(16)`); `time` → texto ISO si el
  destino es texto; `timedelta` → microsegundos si el destino es entero (lo que ya promete el DDL «BIGINT
  microsegundos»); lista → array de PG o JSON; NaN conservado donde el destino lo admite y rechazado explícitamente
  donde no. El bucle por celda queda solo en las columnas que lo necesitan.
- **Esfuerzo** medio · **Riesgo** bajo (equivalencia comprobable con los tests de fidelidad).

### D-02 · Registro de «proyección de origen» (conversión en el servidor)

- Tipos que el driver entrega y el destino no puede enlazar: BFILE (objeto `LOB`), `SDO_GEOMETRY`, `IntervalYM`,
  VECTOR; `sql_variant` y UDT (-150/-151) en pyodbc; `money` de PG (`str` con símbolo); fechas cero de MariaDB (`str`);
  `BIT` de MariaDB (`bytes`).
- **Propuesta**: tabla `(motor, tipo) → expresión` aplicada al construir el `SELECT` (`orchestrator.py:971-973` y la
  ruta por rangos): `SDO_UTIL.TO_WKBGEOMETRY(c)`, `TO_CHAR(c)` para INTERVAL YM, `c::numeric` para `money`,
  `c.STAsBinary()`, `c.ToString()` para `hierarchyid`, `CAST(c AS nvarchar(4000))` para `sql_variant`, `c+0` para BIT,
  `ST_AsBinary(c)`, `NULLIF` de fechas cero, y `SYS_EXTRACT_UTC(c)` / `TO_CHAR(c, '… TZH:TZM')` para zonas (TY-03).
  Coste cero por fila en Python.
- **Esfuerzo** medio · **Riesgo** bajo.

### D-03 · Recuentos: estimados, en paralelo y sin repetir

- **Hoy**: con `collect_row_counts=True` (por defecto) hay 3 `COUNT(*)` por tabla y en serie: origen, destino antes y
  destino después (`orchestrator.py:891-893`, `:931-932`, `:1658-1666`). Que el valor por defecto deje de ser `True` ya
  se descartó (CB5); no se propone cambiarlo.
- **Propuesta**: `row_counts: Literal["exact", "estimate", "none"]`. Con `"estimate"`, del catálogo:
  `pg_class.reltuples`, `ALL_TABLES.NUM_ROWS`, `sys.partitions.rows`, `information_schema.TABLES.TABLE_ROWS`. Lanzar el
  recuento de origen y destino en paralelo. Exponer una función pública de recuento estimado (la pide la web, W-03).
- **Esfuerzo** bajo-medio · **Riesgo** bajo (el progreso pasa a ser aproximado solo si se elige `"estimate"`).

### D-04 · `run(plan=…)` / `run(expected_fingerprint=…)`

- `DumpOrchestrator.plan()` refleja todas las tablas y `run()` vuelve a planificar por dentro
  (`orchestrator.py:177`). La web llama a los dos en cada volcado (W-02).
- **Propuesta**: aceptar el plan ya calculado (o su huella, fallando si cambió). Evita la segunda reflexión, que en
  esquemas Oracle grandes cuesta decenas de segundos (**estimado**). **Esfuerzo** bajo · **Riesgo** bajo.

### D-05 · `bulk_*_from_chunks(parallel=…)`

- `*_from_chunks` no reparte en hilos y `ParallelOptions.disable_indexes` solo vale en `ParallelBulkLoader`; por eso la
  web junta el fichero entero con `pd.concat` para ir en paralelo (W-06).
- **Propuesta**: cola acotada de bloques hacia N hilos, cada uno con su `BulkCrud`, con `disable_indexes`. La librería
  documenta −82 % en Oracle y −33 % en SQL Server con 4 hilos (en el `ParallelBulkLoader`). **Esfuerzo** medio ·
  **Riesgo** medio (carga no atómica, como el paralelo actual).

### D-06 · Ruta sin pandas (Q8): no reabrir todavía

Se midió y se aparcó (`.ai/sessions/2026-09-26z-q8-medicion/NOTAS.md`: ≈ 15 % en PostgreSQL y 3–7 % en el resto). Volver
a medirla solo cuando P-00, P-01, P-02 y P-05 hayan desplazado el cuello de botella al cliente. D-01 resuelve el caso
LOB, que es el único en el que la preparación pesa de verdad.

---

## 4. Selección de tipos entre motores

**Cómo funciona hoy.** El dump **no crea tablas**: exige que existan (las crea antes `MigrationPlanner`; si falta,
`missing_target`). Las columnas se emparejan solo por nombre sin distinguir mayúsculas
(`orchestrator.py:1632-1646`) y **no se compara ningún tipo** de origen con el de destino. Por eso la «selección de
tipos» del dump tiene dos capas: el DDL de `migrate` (que decide el tipo de destino) y la adaptación de valores en la ruta
de datos (D-01, D-02). La matriz completa de tipos especiales está en el Anexo A.

**BLOB y CLOB de Oracle.** El mapeo es correcto (BLOB → `bytea`/`varbinary(max)`/`LONGBLOB`; CLOB → `text`/`nvarchar(max)`/
`LONGTEXT`) y la lectura ya trae los valores como `bytes`/`str` sin localizadores (SQLAlchemy `auto_convert_lobs=True`:
equivale a `fetch_lobs=False`, así que esa palanca ya está aplicada). Lo mejorable es el coste por valor (D-01), la
memoria por lote (P-07), el `bytea` en hexadecimal (P-05) y la escritura hacia Oracle (P-01).

| ID | Hallazgo | Dónde | Propuesta | Prioridad |
|---|---|---|---|---|
| **TY-01** | Sin validación previa de tipos; las incompatibilidades salen al escribir (ORA-12899, ORA-01438…) | `orchestrator.py:1632-1646`, `dump/_models.py:325-334` | Avisos nuevos en `plan()`/`run()` con los tipos que ya están en memoria: `TYPE_NARROWING` (longitud, precisión, rango, sin signo → con signo), `TYPE_LOB_TO_VARCHAR`, `TYPE_TZ_LOSS`, `TYPE_UNSUPPORTED_SOURCE`, `COMPUTED_TARGET_COLUMN`, `ORACLE_EMPTY_STRING`. Opcional: perfilado `MAX(LENGTH)`/`MAX(ABS)` | Alta |
| **TY-02** | Oracle `NUMBER` sin precisión → `DOUBLE PRECISION`/`FLOAT`/`DOUBLE`, también `NUMBER(*,0)`; si es PK → `INTEGER` de 32 bits; escala negativa desborda | `migrate/_compat/type_map_oracle_to_postgresql.py:162-179`, `transformers/oracle_to_postgresql.py:125-130` (**verificado**) | Escala 0 → `NUMERIC(38,0)` (PK/FK → `BIGINT` con aviso); sin restricción → `NUMERIC` (PG), `DECIMAL(65,30)` (MariaDB), `DECIMAL(38,s)` por perfilado (SQL Server); escala negativa: dígitos = p − s. `number_fallback` sigue sirviendo para el comportamiento anterior | Alta (fidelidad) |
| **TY-03** | python-oracledb entrega `TIMESTAMP WITH (LOCAL) TIME ZONE` sin zona; PyMySQL quita la zona al escribir; `TIMESTAMPTZ` de PG llega a MariaDB en la hora de la sesión | ruta de datos | Proyectar `SYS_EXTRACT_UTC(c)` (o el offset con `TO_CHAR`) vía D-02 y `DumpConfig.timezone_policy = "utc" \| "keep"` | Alta |
| **TY-04** | `VARCHAR2(n)` se emite en bytes: con multibyte da ORA-12899 en el dump | `postgresql_to_oracle.py:133`, `mariadb_to_oracle.py:156` | `VARCHAR2(n CHAR)` y paso a CLOB por bytes (n × 4 > 4000, o 32.767 con `MAX_STRING_SIZE=EXTENDED`) | Media |
| **TY-05** | El IR de MariaDB pierde `UNSIGNED`, `TINYINT(1)` y el tipo completo; `BIGINT UNSIGNED` → `BIGINT` desborda | `migrate/extractors/mariadb.py:61-62`, `:92` | Campos `unsigned`/`display_width` en el IR; `INT UNSIGNED` → `BIGINT`; `BIGINT UNSIGNED` → `NUMERIC(20,0)`/`NUMBER(20)`; opción `tinyint1_as_bool` | Media |
| **TY-06** | `NUMERIC` sin precisión de PG → `(38,10)` en los tres destinos | `postgresql_to_oracle.py:139-142`, `_mariadb.py:165-168`, `_sqlserver.py:168-171` | Hacia Oracle `NUMBER` sin más (exacto); hacia MariaDB `DECIMAL(65,30)`; aviso de NaN/±Infinity | Media |
| **TY-07** | Tipos sin mapeo o con valores por defecto incoherentes: Oracle JSON/BOOLEAN/VECTOR; SQL Server `rowversion` (no es fecha), `sql_variant`, `hierarchyid`; PG `USER-DEFINED` (citext, enum, PostGIS) sin `udt_name`; Oracle→MariaDB desconocido → `TEXT` de 64 KB (el resto, `LONGTEXT`) | `transformers/oracle_to_mariadb.py:165` y mapas | Mapeos según la versión del motor (`core/capabilities.py` + versión): JSON en Oracle 21c+ (antes `CLOB` + `CHECK (c IS JSON)`), BOOLEAN en 23ai, `rowversion` → `binary(8)`/`bytea`/`RAW(8)`; leer `udt_name` | Media |
| **TY-08** | El dump intenta escribir en columnas calculadas y `rowversion` del destino: la tabla entera falla | `bulk/_support/validation.py:102-116` (filtra solo por nombre, **verificado**); `orchestrator.py:351-359` ya sabe qué es `computed` | Excluir esas columnas en `get_insert_columns` y avisar en `plan()` | **Alta: es un bug** (`/hotfix`) |
| **TY-09** | Oracle trata `''` como NULL: filas de PG/SQL Server/MySQL con `''` en columnas NOT NULL fallan | ruta de datos | Aviso `ORACLE_EMPTY_STRING` (TY-01) y política `empty_string_policy = "null" \| "space" \| "error"` | Media |
| **TY-10** | BFILE → `VARCHAR(512)`/`TEXT` pero llega un objeto `LOB` (falla); LONG/LONG RAW obsoletos; XMLTYPE de más de 4000 en thick **sin verificar** | mapas Oracle → * | BFILE: opción `content` (bytes con `DBMS_LOB`, como ora2pg) o `path`; XMLTYPE con `XMLSERIALIZE` en la proyección | Baja-media |
| **TY-11** | 12 mapas (2.746 líneas) y 12 transformers (2.437) con el esqueleto repetido; límites y valores por defecto contradictorios entre pares | `migrate/_compat/`, `migrate/transformers/` | `CanonicalType` inmutable + lector y escritor por motor + tabla de capacidades por motor y versión (2N módulos en lugar de N(N−1) pares); la misma pareja de tipos canónicos alimenta el DDL, TY-01 (`is_lossless(src, dst)`) y D-01/D-02. Migración tras `type_engine="v2"` comparando con `tests/fixtures/migrate_type_maps.json` | Estructural (largo plazo) |
| **TY-12** | Los tests de fidelidad del dump solo cubren `Integer`, `BigInteger`, `Numeric` y `String` | `tests/integration/test_dump_engines.py:70-75`, `:171-180` | Test de integración con la matriz del Anexo A (valores de referencia por par de motores, hash de LOB) | Alta (prerrequisito de TY-02…TY-10) |
| **TY-13** | La web solo deja elegir 36 tipos (fechas, zonas, JSON/XML, MONEY, TINYINT); la clave sin parámetros impide ofrecer `TINYINT(1)`, `RAW(16)` o `NUMBER` sin precisión; una elección solo cambia el DDL aunque el valor necesite conversión | `migrate/_compat/type_choices.py:23`, `:92-228` (**verificado**) | Ampliar el catálogo y el mecanismo por niveles: ver §4.1 | Media (A: baja-media; B–D: estructural) |

### 4.1 Qué tipos se podrían elegir desde util_bbdd_web

En la web hay **dos sitios** donde se toman decisiones sobre tipos, y son de naturaleza distinta:

- **Plan de migración (`migrate_plan`)**: decide el **tipo DDL** de cada columna en el destino. Aquí van las elecciones
  de tipo.
- **Volcado (`dump_apply`)**: no crea tablas. Decide **qué hacer con valores** que el destino no puede guardar tal cual.
  Aquí van políticas de valores, no tipos.

**Hoy (verificado en el código de los dos repositorios).**

- `migrate_plan` tiene el grupo «Tipos de datos» (web 2.8.0, util_bbdd 6.0.0):
  - Un selector por tipo origen con las alternativas de `MigrationPlanner.type_choices(origen, destino)`
    (`GET /api/v1/engines/migration/type-choices`; `frontend/src/features/runs/migrate/TypeChoices.tsx`).
  - Se guarda en `type_overrides` y se aplica a **todas** las columnas de ese tipo.
  - El catálogo tiene **36 elecciones en 17 de los 20 pares** (MySQL comparte las de MariaDB).
  - Ni MariaDB↔MySQL ni PostgreSQL→SQL Server tienen ninguna.
  - Cubre fechas y fracciones de segundo, hora hacia Oracle, zona horaria, JSON/XML nativo o como texto, `MONEY` y
    `TINYINT` de SQL Server.
- `number_fallback` (`DOUBLE`, `DECIMAL(38,10)` o `DECIMAL(18,4)`) se aplica a todo `NUMBER` de Oracle sin precisión.
- `oracle_identity_mode` está **roto** en la web (W-13).
- El formulario del volcado no tiene ninguna opción de tipos ni de valores (`integrations/util_bbdd/dump.py:98-131`).

**Dos límites del mecanismo actual.**

1. La clave es el tipo origen **sin parámetros** (`normalize_type`), así que no distingue:
   - `TINYINT(1)` de `TINYINT`;
   - `RAW(16)` de `RAW(2000)`;
   - `NUMBER` sin precisión de `NUMBER(10,2)`.

   Por eso `NUMBER` necesita una opción aparte y los dos primeros casos no se pueden ofrecer.
2. La elección **solo cambia el DDL**. Si la alternativa exige convertir el valor (`RAW(16)` → UUID, `BOOLEAN` →
   `'Y'/'N'`), el volcado no lo sabe y falla. Además, algunas elecciones del catálogo actual ya fallan en la ruta de
   datos aunque se deje el tipo por defecto (Anexo A: `TIME` → Oracle, `DATETIMEOFFSET` → `VARCHAR(35)` en MariaDB).

**Propuesta por niveles.**

**A. Ampliar el catálogo (solo librería: la web los pinta sin cambios).** Criterio para entrar:

- las dos opciones son correctas;
- difieren en fidelidad, espacio, compatibilidad o rendimiento;
- el valor llega en un formato que el driver ya acepta.

| Par | Tipo origen | Hoy (por defecto) | Alternativas | Por qué elegir | Condición |
|---|---|---|---|---|---|
| PG, MariaDB, SQL Server → Oracle | `TEXT`, `MEDIUMTEXT`, `LONGTEXT`, `NTEXT` | `CLOB` | `VARCHAR2(4000 CHAR)`, `VARCHAR2(32767 CHAR)` | Un `CLOB` no admite `=`, `GROUP BY`, `DISTINCT` ni índice B-tree (documentado). Además, escribir y leer LOB es más lento que una columna en línea (estimado) | Los datos tienen que caber: perfilado de TY-01. `32767` solo con `MAX_STRING_SIZE=EXTENDED` |
| Oracle, PG, MariaDB → SQL Server | `CLOB`, `NCLOB`, `TEXT`, `LONGTEXT` | `NVARCHAR(MAX)` | `VARCHAR(MAX)` | Con collation `*_UTF8` (SQL Server 2019+) ocupa la mitad en texto latino | Collation UTF-8 en la BD o en `sql_server_collation`; si no, se pierden caracteres |
| SQL Server, PG → MariaDB | `UNIQUEIDENTIFIER`, `UUID` | `CHAR(36)` | `UUID` | 16 bytes en lugar de 36; acepta el texto tal cual | MariaDB 10.7+ |
| PG → MariaDB | `JSONB` | `LONGTEXT` | `JSON` | Hoy solo `JSON` tiene elección: `JSONB` es un hueco del catálogo | MariaDB 10.2+ / MySQL 5.7+ |
| PG, MariaDB → SQL Server | `JSON`, `JSONB` | `NVARCHAR(MAX)` | `JSON` | Tipo nativo con validación | SQL Server 2025 / Azure SQL |
| MariaDB → SQL Server | `TINYINT` | `TINYINT` (0–255: **falla con negativos**, solo avisa) | `SMALLINT` | Lo seguro es `SMALLINT`: debería ser el valor por defecto y `TINYINT` la alternativa (simétrico a SQL Server → MariaDB, que ya existe) | Cambia el DDL por defecto: versión MINOR |
| PG, SQL Server → Oracle | `BOOLEAN`, `BIT` | `NUMBER(1,0)` | `BOOLEAN` | Tipo nativo | Oracle 23ai |
| Oracle → PG, SQL Server; PG → Oracle, MariaDB; SQL Server → Oracle | `TIMESTAMP WITH [LOCAL] TIME ZONE`, `TIMESTAMPTZ`, `DATETIMEOFFSET` | `TIMESTAMP`/`DATETIME2`/`DATETIME(6)`/`TIMESTAMP WITH TIME ZONE` según el par | Con zona ↔ en UTC sin zona ↔ texto ISO 8601 (`VARCHAR(35)`) ↔ `TIMESTAMP(6)` en MariaDB (rango hasta 2038) | Completa la elección de zona que ya existe en 6 pares | **Después de TY-03**: hoy el valor de Oracle llega sin zona |

**B. Extender el mecanismo (librería y cambios pequeños en la web).**

| ID | Extensión | Qué se podrá elegir | Web |
|---|---|---|---|
| B1 | Claves con parámetros; gana la más específica (`TINYINT(1)`, `BIT(1)`, `RAW(16)`, `NVARCHAR(MAX)`) | MariaDB `TINYINT(1)`/`BIT(1)` → `BOOLEAN` o `SMALLINT` (PG), `BIT` o `TINYINT` (SQL Server), `NUMBER(1)` o `BOOLEAN` (Oracle 23ai); SQL Server `NVARCHAR(MAX)` → `CLOB` o `VARCHAR2(32767 CHAR)`. Requiere TY-05: hoy el IR de MariaDB pierde `TINYINT(1)` | Nada: el selector muestra la clave |
| B2 | `NUMBER` dividido en tres casos (TY-02), con valores válidos por destino | (1) `NUMBER` sin restricción: añadir los exactos (`NUMERIC` en PG, `DECIMAL(65,30)` en MariaDB, `DECIMAL(38,s)` por perfilado). (2) Enteros (`NUMBER(*,0)`, PK y FK): solo `BIGINT` o `NUMERIC(38,0)`, nunca `DOUBLE`. (3) PG `NUMERIC` sin precisión (TY-06): `numeric_fallback` equivalente | Hoy el `Literal` está copiado en la web (`operations.py:422`, `migrate.py:74`) y es el mismo para los 4 destinos. Mejor leer los valores de la librería (W-14) |
| B3 | Opciones globales del destino Oracle (TY-04) | `oracle_length_semantics`: `CHAR` (propuesto por defecto) o `BYTE`. `oracle_max_string_size`: `4000` o `32767` | Grupo «Oracle» del formulario, junto a `oracle_identity_mode` |
| B4 | Versión del destino en el catálogo (`TypeChoice.min_version`, `type_choices(…, target_version=None)`) | Marca o filtra las alternativas que exigen versión: JSON en Oracle 21c, BOOLEAN en 23ai, UUID en MariaDB 10.7, JSON en SQL Server 2025. Hoy la condición solo va en el texto del motivo, y elegir JSON con un Oracle 19c falla en `migrate_apply` | `migrate_plan` no tiene conexión destino: campo opcional «Versión del destino», o comprobación en el modo seco de `migrate_apply` (que sí la tiene) con aviso claro |
| B5 | Por columna (M-D, ya previsto en la web): `column_overrides={"TABLA.COLUMNA": "TIPO"}`, validado contra el mismo catálogo, y aviso `INFO` `TYPE_CHOICE_AVAILABLE` en cada columna elegible (hoy solo existe `TYPE_OVERRIDDEN` cuando ya se cambió) | El caso típico: `TEXT` → `VARCHAR2(4000 CHAR)` solo en las columnas que caben, o `DATE` → `DATE` solo donde no hay hora | Selector junto a la columna en el visor del plan y botón «Replanificar». Panel «Tipos elegibles en este esquema» con el número de columnas: hoy el formulario muestra todo el catálogo del par aunque el esquema no tenga esos tipos |
| B6 | `ENUM`/`SET` de MariaDB con objetos DDL extra (el emitter tiene que generarlos) | `TEXT`, `VARCHAR(n)` + `CHECK` o tipo `ENUM` de PG (`CREATE TYPE`). Hoy solo como `proposals` de texto en el aviso | Nada |

**C. Alternativas que exigen convertir valores (dependen de D-01).**

- **Cuándo ofrecerlas:** solo cuando el adaptador por columna del volcado (D-01) sepa convertir el par.
- **No depende del plan:** el volcado lee el tipo real del destino, así que también funciona si la tabla se creó a mano.
- **Regla en la librería:** cada alternativa lleva su adaptador, y `type_choices` no la devuelve mientras el volcado no
  lo tenga. Así la web nunca ofrece algo que el volcado no sabe copiar.

| Origen → destino | Alternativa | Conversión |
|---|---|---|
| Oracle `RAW(16)` → PG, SQL Server, MariaDB | `UUID` / `UNIQUEIDENTIFIER` / `UUID` | `bytes` → `uuid.UUID` (el orden de bytes de `SYS_GUID` frente a RFC 4122, sin verificar) |
| PG `UUID`, SQL Server `UNIQUEIDENTIFIER` → Oracle, MariaDB | `RAW(16)` / `BINARY(16)` | `uuid.UUID` → 16 bytes |
| PG `BOOLEAN` → Oracle | `CHAR(1)` `'Y'/'N'` (ya figura en las `proposals` del mapa) | `bool` → `'Y'/'N'` |
| Oracle `INTERVAL DAY TO SECOND`, PG `INTERVAL` → SQL Server, MariaDB | `VARCHAR(30)` ISO 8601, `BIGINT` en µs o `TIME` (< 24 h) | `timedelta` → texto o número (hoy `BIGINT` sin conversor falla: Anexo A) |
| Oracle `INTERVAL YEAR TO MONTH` → * | `INT` (meses) o `VARCHAR` | `IntervalYM` → número o texto |
| SQL Server `GEOGRAPHY`/`GEOMETRY` → * | Texto WKT, binario WKB u omitir la columna | Proyección en origen (D-02: `.STAsText()`) |
| Oracle `BFILE` → * | Contenido (`BLOB`), ruta (`VARCHAR`) u omitir | TY-10 |

**D. Políticas de valores en el volcado (formulario de `dump_apply`, grupo nuevo «Datos»).**

| Opción (`DumpConfig`) | Valores | Por defecto | Se muestra si | Base |
|---|---|---|---|---|
| `type_check` + `profile_data` | `warn` / `strict` (no empieza si hay estrechamiento) / `off`; perfilar sí/no | `warn`, sin perfilar | Siempre | TY-01. El perfilado recorre cada tabla (`MAX(LENGTH)`, `MAX(ABS)`): la vista previa debe avisar del coste |
| `timezone_policy` | `utc` / `keep` | `utc` | El origen tiene tipos con zona | TY-03 |
| `empty_string_policy` | `null` / `space` / `error` | `null` (lo que hace Oracle hoy), con aviso previo si la columna es NOT NULL | Destino Oracle | TY-09 |
| `nan_policy` | `null` / `error` | `null` (como hoy), contado en el informe | Origen con flotantes; destino SQL Server o MariaDB | Anexo A |
| `zero_date_policy` | `null` / `error` | `error` (hoy falla), con mensaje claro | Origen MariaDB/MySQL | Anexo A |
| `unsupported_columns` | `error` / `skip` / `as_text` | `error` | El origen tiene tipos sin mapeo | TY-07, TY-10, D-02 |
| `max_batch_mb` | número (avanzado) | sin límite | Siempre | P-07 |

**E. Lo que no debe ser seleccionable (se corrige siempre).**

| Caso | Por qué |
|---|---|
| `NUMBER(*,0)`, PK y FK → `DOUBLE` o `INTEGER` de 32 bits | Elegirlo sería elegir perder datos (TY-02); además PK y FK deben quedar iguales (G28 de la web) |
| `UNSIGNED` → el mismo tipo con signo | Desborda: siempre el tipo mayor (TY-05) |
| Columnas calculadas y `rowversion` del destino | Siempre se excluyen (TY-08) |
| `NUMBER(p, s<0)` | Siempre p − s dígitos |
| `BLOB`/`CLOB` básicos (`bytea`, `varbinary(max)`, `LONGBLOB`, `text`…) | Hay un único destino correcto; `MEDIUMBLOB` o `TEXT` solo añadirían un límite de tamaño |
| SQL Server `DATETIME2(7)` → Oracle `TIMESTAMP(7)` | El valor pasa por `datetime` de Python (µs): no conservaría nada más |
| PG `infinity`, `MONEY` como texto con símbolo, fecha cero | Son errores de lectura o conversión, no de tipo: van en D-01/D-02 o en una política de D |

---

## 5. util_bbdd_web

La web ya tiene muy trabajado el bulk (sesión `.ai/sessions/2026-12-11-rendimiento-carga/` del repo web: Excel con
calamine, `*_from_chunks`, `performance_hints`, `disable_indexes`). En su medición se descartaron tres cosas que no hay que
volver a proponer: la pasada de decodificación del CSV, la lectura del CSV por bloques y `reflect_foreign_keys`. El dump
está mucho menos trabajado: no tiene banco de rendimiento.

Rutas relativas a `C:\Desarrollo\python\libs\util_bbdd_web\backend\app\`. **Verificado** = contrastado en el código en
esta sesión; el resto procede de la revisión y no se ha contrastado línea a línea.

| ID | Hallazgo | Dónde | Propuesta | Impacto | Depende de la librería |
|---|---|---|---|---|---|
| **W-01** | `run_dump` vuelve a llamar a `build_preview`, que hace `COUNT(*)` de origen y destino por tabla en serie, solo para comparar la huella (que no usa los recuentos). Con los de la librería: 2 del origen y 3 del destino por tabla (**verificado**) | `integrations/util_bbdd/dump.py:180-198`, `:307-309` | Separar el plan con su huella de los recuentos; `run_dump` solo necesita el plan | Alto: 9 s en caliente y ~30 s en frío por `COUNT(*)` de 23M filas en MariaDB | — |
| **W-02** | El plan se calcula dos veces (`plan()` y dentro de `run()`) | `dump.py:180` | Pasar el plan o la huella de la vista previa | Medio | D-04 |
| **W-03** | Recuentos de la vista previa en serie | `dump.py:184-198` | `ThreadPoolExecutor` sobre el pool, o recuentos estimados; exponer `collect_row_counts` en el formulario (tratar el `-1` en `jobs/operations/dump.py:188`) | Medio | D-03 |
| **W-04** | Opciones de rendimiento del volcado sin exponer: `parallel_pk_ranges`, `manage_indexes="all"`, `commit_every_n_chunks`; `max_parallel_tables` limitado a 4 | `dump.py:98-131` | Campo avanzado `parallel_pk_ranges` (`1` o `"auto"`); `"all"` solo con truncate y `on_error="raise"` | Alto en SQL Server (−37 % con rangos, documentado) | — |
| **W-05** | `dump_apply` y `bulk_apply` sin `timeout_seconds`: se cortan a los 3600 s; la tabla en curso se deshace y quedan constraints por restaurar (**verificado**) | `domain/runs/operations.py:777-783`, `:798-804`; `core/config.py:87` | `LONG_JOB_TIMEOUT` (como `documentation`/`compare`) y aviso en la vista previa si filas ÷ ritmo medido supera el límite; sin `idle_timeout` (reconstrucción de índices y validación de FK no emiten progreso) | Medio-alto | — |
| **W-06** | El modo paralelo de bulk junta el fichero entero (`pd.concat`, ~2,3× el CSV) y prohíbe `disable_indexes` | `integrations/util_bbdd/bulk.py:749-752`, `domain/runs/operations.py:614` | Usar `*_from_chunks(parallel=…)` | Medio | D-05 |
| **W-07** | La imagen Docker por defecto no lleva ODBC → pymssql (INSERT 6,2× más lento) (**verificado**) | `docker/Dockerfile:27`, `:58` | A corto plazo, P-02 en la librería (sin tocar la imagen); además, publicar una variante ODBC (decisión D13-6) | Alto en SQL Server | P-02 |
| **W-08** | `SyncDatabaseManager(use_pool=False)` abre una conexión directa que la web no usa (4 de más en `dump_apply`) | `bulk.py:228`, `dump.py:167-168`, `:340-341` | Crear el engine con `util_bbdd.factory` y cerrarlo con `dispose()` | Bajo | — |
| **W-09** | Reflexión de FK innecesaria y tabla destino reflejada dos veces | `bulk.py:236`, `:429`, `:706` | `ExecutionOptions(reflect_foreign_keys=False)`; reutilizar la `BulkCrud` | Bajo (Oracle con muchas FK) | — |
| **W-10** | SHA-256 de los artefactos calculado dos veces, la segunda con la transacción de escritura de SQLite abierta | `jobs/runner.py:175`, `:185` | Calcular los hashes una vez y antes de tocar el ORM | Bajo-medio | — |
| **W-11** | `upload_max_mb=50` ≈ 350K filas, muy por debajo de `bulk_max_rows=1M`; sin `.csv.gz` ni Parquet | `core/config.py:100`, `:103`; `domain/uploads/files.py:250` | Aceptar `.csv.gz` leído por bloques (con tope de tamaño descomprimido) y Parquet con `iter_batches` (tipos dados, sin inferir por bloque) | Medio | — |
| **W-12** | Un subproceso `spawn` por job: reimporta pandas, SQLAlchemy y util_bbdd; `worker_concurrency=2` | `jobs/worker.py:85`, `:276`; `config.py:85` | `forkserver` con `set_forkserver_preload` en Linux | Bajo | — |
| **W-13** | **Bug.** «Autoincrementales: IDENTITY» en `migrate_plan` con destino Oracle falla siempre. La web envía `oracle_identity_mode="identity"`, pero la librería solo acepta `sequence_trigger` o `identity_by_default_on_null` (`migrate/emitters/oracle.py:49-51`; ninguna versión aceptó `identity`). Reproducido con util_bbdd 9.0.1, la fijada en la web: `InvalidArgumentError MIGRATE_ORACLE_IDENTITY_MODE_INVALID` (**verificado**) | `domain/runs/operations.py:437`; `integrations/util_bbdd/migrate.py:79`, `:97` | Traducir `identity` → `identity_by_default_on_null` en `PlannerOptions.kwargs()`: así los parámetros ya guardados siguen valiendo. Test que construya el `MigrationPlanner` real con cada valor del `Literal` | Funcional: una opción del formulario inutilizable | — |
| **W-14** | Las enumeraciones de opciones de la librería están copiadas como `Literal` en la web (`number_fallback`, `oracle_identity_mode`): W-13 es consecuencia de eso, y un valor nuevo de la librería (B2 de §4.1) no llegaría al formulario | `operations.py:422`, `:437`; `migrate.py:74`, `:79` | Test de contrato que compare cada `Literal` con la librería (`typing.get_args(NumberFallback)`). Mejor aún, que la librería publique los valores válidos por par, como ya hace `type_choices` | Bajo (evita regresiones) | B2 de §4.1 |

Sin problemas en la web: progreso como mucho una vez por segundo, cancelación cada 2 s, SSE cada segundo, auditoría
JSONL de una línea por evento.

---

## 6. Qué no proponer de nuevo (ya descartado con evidencia)

| Idea | Motivo | Fuente |
|---|---|---|
| Ruta sin pandas en el dump (Q8) | ≈ 15 % en PG, 3–7 % en el resto; aparcada (ver D-06) | `.ai/sessions/2026-09-26z-q8-medicion/` |
| Oracle `APPEND_VALUES` en INSERT por arrays | +20 % sin commit por lote; con commit por lote, segmento de 80 MB a 10 GB | `.ai/sessions/2026-09-26zc-oracle-append-values/` |
| UPDATE por staging en SQL Server/Oracle; `JSON_TABLE`/tabla temporal privada en Oracle | No mejoran la vía actual | roadmap de bulk 2026-10-01h; ola 13 (U-13.4) |
| `collect_row_counts=False` por defecto, saltarse la validación de constraints, paralelizar PK sync | CB5, CB4, CB7 | roadmap de dump 2026-09-25b |
| Proyección del DataFrame en cada lote del DELETE | 15 ms por millón con pandas 3 (medido aquí) | esta sesión |
| `fetch_lobs=False` en Oracle para el dump | Ya equivale: SQLAlchemy `auto_convert_lobs=True` | esta sesión |
| Reescribir el dump entero sobre Arrow/ADBC; connectorx | Sin ADBC para Oracle; ADBC de MySQL en beta; huecos de fidelidad (NUMBER → double, sin TZ, NUMERIC como string); connectorx no hace streaming. Como mucho, una ruta columnar opcional por par de motores tras P-01/P-04 | investigación de esta sesión |
| En la web: decodificación del CSV, lectura del CSV por bloques, `reflect_foreign_keys` en la carga | Medidos sin ganancia o no medibles | `.ai/sessions/2026-12-11-rendimiento-carga/` (repo web) |

---

## 7. Hoja de ruta propuesta

Cada paso con su propia sesión y medición A/B alternada en la misma franja horaria (directriz de la ola 13).

### Fase 0: medición y correcciones (prerrequisito)

| Paso | ID | Flujo | Criterio de aceptación |
|---|---|---|---|
| 0.1 | Banco | `/new-feature` (`test:`) | `scripts/bench_dump.py` con una tabla «ancha» (BLOB/CLOB de 4 KB a 1 MB, JSON, `TIMESTAMP WITH TZ`, `NUMBER` sin precisión, UUID), pares entre motores distintos (Oracle→PG, Oracle→SQL Server, Oracle→MariaDB, SQL Server→PG, PG→Oracle) y verificación de fidelidad (hash de LOB). Hoy el banco es mismo servidor, 3 tablas y sin LOB |
| 0.2 | TY-12 | `/new-feature` (`test:`) | Tests de fidelidad con la matriz del Anexo A; los casos que hoy fallan, como `xfail` documentados |
| 0.3 | TY-08 | `/hotfix` | El dump a una tabla con columna calculada o `rowversion` termina en `success` y la columna no se escribe |
| 0.4 | TY-02 (PK `NUMBER` → `INTEGER`) | `/hotfix` | PK `NUMBER` sin precisión → `BIGINT`/`NUMERIC(38,0)`; valor > 2^31 copiado exacto |
| 0.5 | W-01, W-05 | web | `dump_apply` sin `COUNT(*)` repetidos; `dump_apply`/`bulk_apply` con `LONG_JOB_TIMEOUT` |
| 0.6 | W-13 (+ test de W-14) | web (`fix:`) | `migrate_plan` con destino Oracle e «IDENTITY» termina en `success` y emite `GENERATED BY DEFAULT ON NULL AS IDENTITY`; test con el `MigrationPlanner` real para cada valor de los `Literal` |

### Fase 1: palancas de bajo riesgo

| Paso | ID | Flujo | Criterio |
|---|---|---|---|
| 1.1 | P-02 | `/new-feature` (`perf:`) | INSERT pymssql 200K y 1M: −80 % o mejor y resultado idéntico al `executemany`; pyodbc sin empeorar > 5 % |
| 1.2 | D-01 | `/refactor` (`perf:`) | Tabla con BLOB de 1 MB: preparación −90 %; fidelidad exacta en los 6 motores |
| 1.3 | D-03 + D-04 | `/new-feature` | Recuentos estimados y `run(plan=…)`; la web (W-02, W-03) los usa |
| 1.4 | P-08 | `/refactor` (`perf:`) | SQL Server + pyodbc con `nvarchar(max)`/`varbinary(max)`: memoria pico y tiempo, A/B |
| 1.5 | W-04, W-08, W-09, W-10 | web | Opciones expuestas y conexiones sobrantes retiradas |
| 1.6 | TY-13 nivel A (salvo zona horaria) | `/new-feature` (MINOR: `TINYINT` → `SMALLINT` cambia el DDL por defecto) | Cada elección nueva con su test en `type_choices`; la web las muestra sin cambios de código |

### Fase 2: spikes con medición (decidir con datos)

| Paso | ID | Pregunta | Cómo medir |
|---|---|---|---|
| 2.1 | P-00 | ¿Cuánto gana la copia en el servidor y qué privilegios exige en cada motor? | Banco `large` mismo servidor; comparar con origen y destino en servidores distintos |
| 2.2 | P-01 | ¿`direct_path_load` gana a `executemany` con 1M filas y con LOB? ¿Identity? | Oracle 23 Free; con constraints desactivadas |
| 2.3 | P-03 vs P-02 | ¿`bulk_copy` de pymssql 2.4.8 es exacto (DATE, `decimal`, `datetime2`, `datetimeoffset`, `(max)`, NULL con DEFAULT) y gana a OPENJSON? | Mismo banco que 1.1 |
| 2.4 | P-05 | COPY binario frente a texto (con y sin `bytea`); PG→PG por bloques binarios | Banco PG `large` + tabla ancha |
| 2.5 | P-07 | Lotes por bytes: memoria pico y errores de paquete con LOB de 1 MB | MariaDB, Oracle thick y SQL Server pyodbc |

### Fase 3: estructural

| Paso | ID | Flujo |
|---|---|---|
| 3.1 | TY-01 + D-02 + TY-03 + TY-09 | `/new-feature`: validación previa, proyección de origen, política de zonas y de `''` |
| 3.2 | TY-02 (resto), TY-04, TY-05, TY-06, TY-07, TY-10 | `/new-feature` por grupos (MINOR: cambia el DDL de `migrate`) |
| 3.3 | TY-11 | `/refactor` progresivo tras `type_engine="v2"` |
| 3.4 | D-05 → W-06 | `/new-feature` en la librería y adopción en la web |
| 3.5 | P-04, P-06 | Solo si las fases 1 y 2 dejan SQL Server o MySQL como cuello de botella |
| 3.6 | TY-13 niveles B–D | `/new-feature` en la librería (B1 tras TY-05, B2 con TY-02, C con D-01, D con TY-01/TY-03/TY-09) y adopción en la web (B4, B5, grupo «Datos» del volcado) |

---

## Anexo A · Matriz de tipos especiales (mapa de `migrate` + comportamiento en la ruta de datos del dump)

Leyenda: [OK] correcto · [!] pierde datos o la elección es discutible · [X] falta el mapeo o falla en la ruta de datos ·
`*` doble pasada por valor binario (D-01). Procede de la revisión de `migrate/_compat` y de la ejecución de los
resolvers; las celdas «sin verificar» lo indican.

| Origen · tipo | → Oracle | → PostgreSQL | → SQL Server | → MariaDB |
|---|---|---|---|---|
| ORA NUMBER sin p/s | — | DOUBLE PRECISION [!] (PK: INTEGER 32 bits [!]) | FLOAT [!] | DOUBLE [!] |
| ORA NUMBER(\*,0) | — | DOUBLE PRECISION [X] | FLOAT [X] | DOUBLE [X] |
| ORA NUMBER(p, s<0) | — | entero según p: desborda [X] | ídem [X] | ídem [X] |
| ORA FLOAT(126) | — | DOUBLE PRECISION [!] (ya se lee como `float`) | FLOAT [!] | DOUBLE [!] |
| ORA BINARY_FLOAT/DOUBLE | — | REAL/DOUBLE; NaN → NULL [!] | NaN → NULL, Inf → error [!] | ídem [!] |
| ORA CLOB/NCLOB/LONG | — | TEXT [OK] | NVARCHAR(MAX) [OK] | LONGTEXT [OK] |
| ORA BLOB/LONG RAW/RAW | — | BYTEA [OK]\* (RAW(16)-GUID mejor como UUID) | VARBINARY [OK]\* | LONGBLOB/VARBINARY [OK]\* |
| ORA BFILE | — | TEXT [X] (llega `oracledb.LOB`) | VARCHAR(512) [X] | VARCHAR(512) [X] |
| ORA XMLTYPE | — | XML [OK] | XML [OK] | LONGTEXT [OK] (thick > 4000 sin verificar) |
| ORA TIMESTAMP WITH TZ | — | TIMESTAMPTZ [X] (llega sin zona) | DATETIMEOFFSET [X] | DATETIME(6) [!] |
| ORA TIMESTAMP WITH LOCAL TZ | — | TIMESTAMP [!] | DATETIME2 [!] | DATETIME(6) [!] |
| ORA INTERVAL YEAR TO MONTH | — | INTERVAL [X] (llega `IntervalYM`) | VARCHAR(30) [X] | VARCHAR(30) [X] |
| ORA INTERVAL DAY TO SECOND | — | INTERVAL [OK] | BIGINT [X] (`timedelta` sin conversor) | BIGINT [X] |
| ORA JSON / BOOLEAN / VECTOR / SDO_GEOMETRY | — | sin mapeo → TEXT [X] | NVARCHAR(MAX) [X] | TEXT 64 KB [X] |
| SS VARBINARY(MAX)/IMAGE · NVARCHAR(MAX)/NTEXT | BLOB/CLOB [OK]\* | BYTEA/TEXT [OK]\* | — | LONGBLOB/LONGTEXT [OK]\* |
| SS NVARCHAR(2001–4000) | NVARCHAR2(n) [!] (máx. 2000 en AL16UTF16, sin verificar) | VARCHAR [OK] | — | VARCHAR [OK] |
| SS DATETIMEOFFSET | TIMESTAMP WITH TZ [!] (enlace sin verificar) | TIMESTAMPTZ [OK] | — | VARCHAR(35) [X] |
| SS DATETIME2(7) | TIMESTAMP [!] (100 ns → µs) | TIMESTAMP(6) [!] | — | DATETIME(6) [!] |
| SS TIME | VARCHAR2(15) [X] (oracledb rechaza `time`) | TIME [OK] | — | TIME [OK] |
| SS UNIQUEIDENTIFIER | CHAR(36) [OK] pyodbc / [X] pymssql (`UUID`, sin verificar) | UUID [OK] | — | CHAR(36) [OK] |
| SS GEOGRAPHY/GEOMETRY | CLOB [X] | GEOMETRY [X] | — | GEOMETRY [X] |
| SS HIERARCHYID / SQL_VARIANT / ROWVERSION | CLOB [X] | TEXT [X] | — | LONGTEXT [X] |
| PG JSON/JSONB | CLOB [!] (sin `IS JSON`) | — | NVARCHAR(MAX) [!] | LONGTEXT [!] |
| PG UUID | CHAR(36) [!] (`uuid.UUID` sin convertir, sin verificar) | — | UNIQUEIDENTIFIER [OK] | CHAR(36) [OK] |
| PG NUMERIC sin precisión | NUMBER(38,10) [!] | — | NUMERIC(38,10) [!] | DECIMAL(38,10) [!] |
| PG TIMESTAMPTZ | TIMESTAMP WITH TZ [!] | — | DATETIMEOFFSET [OK] | DATETIME(6) [!] |
| PG INTERVAL | INTERVAL DS [!] (1 mes = 30 días) | — | VARCHAR(30) [X] | VARCHAR(30) [!] |
| PG ARRAY | CLOB (JSON) [!] | PG→PG [X] (la lista pasa a JSON y COPY la rechaza) | NVARCHAR(MAX) [!] | LONGTEXT [!] |
| PG MONEY | NUMBER(19,4) [X] (llega `str` con símbolo) | — | MONEY [X] | DECIMAL(19,4) [X] |
| PG fecha `infinity` | psycopg lanza `DataError` al leer: la tabla entera falla [X] | | | |
| MDB LONGBLOB/MEDIUMBLOB | BLOB [OK]\* | BYTEA [OK]\* | VARBINARY(MAX) [OK]\* | — |
| MDB BIT(n) | RAW [OK] | BIT(n) [X] (llegan `bytes`) | BIT [X] | — |
| MDB TINYINT(1) | NUMBER(3) [!] | SMALLINT [!] | TINYINT [!] | — |
| MDB INT/SMALLINT UNSIGNED | NUMBER [OK] | INTEGER/SMALLINT [X] (desborda) | INT/SMALLINT [X] | — |
| MDB BIGINT UNSIGNED | NUMBER(19,0) [X] | BIGINT [X] | BIGINT [X] | — |
| MDB fecha cero `0000-00-00` | llega como `str`: falla en todos los destinos [X] | | | |

Referencias de mapeo de las herramientas de los fabricantes (para TY-02…TY-10): AWS SCT/DMS (Oracle→PostgreSQL,
SQL Server→PostgreSQL), SSMA for Oracle, ora2pg y SQLines (Oracle→MariaDB; no hay tabla oficial de Oracle/MariaDB).
Ninguna resuelve `NUMBER` sin precisión de forma exacta por defecto (SCT/SSMA → double/float(53), ora2pg → bigint): por
eso TY-02 propone perfilar los datos.

## Anexo B · Fuentes externas

- python-oracledb: [batch_statement (direct path)](https://python-oracledb.readthedocs.io/en/latest/user_guide/batch_statement.html) ·
  [release notes](https://python-oracledb.readthedocs.io/en/latest/release_notes.html) ·
  [DataFrames](https://python-oracledb.readthedocs.io/en/latest/user_guide/dataframes.html) ·
  [LOB](https://python-oracledb.readthedocs.io/en/latest/user_guide/lob_data.html) ·
  [tuning](https://python-oracledb.readthedocs.io/en/latest/user_guide/tuning.html) ·
  [appendix A](https://python-oracledb.readthedocs.io/en/latest/user_guide/appendix_a.html) ·
  [issue #467](https://github.com/oracle/python-oracledb/issues/467)
- Oracle: [Direct Path Load](https://docs.oracle.com/en/database/oracle/oracle-database/26/lnoci/direct-path-load-interface.html) ·
  [OCI-26065](https://docs.oracle.com/en/error-help/db/oci-26065) ·
  [Nulls](https://docs.oracle.com/en/database/oracle/oracle-database/26/sqlrf/Nulls.html) ·
  [SDO_UTIL.TO_WKBGEOMETRY](https://docs.oracle.com/en/database/oracle/oracle-database/26/spatl/sdo_util-to_wkbgeometry.html)
- PostgreSQL/psycopg: [COPY](https://www.postgresql.org/docs/current/sql-copy.html) ·
  [psycopg COPY](https://www.psycopg.org/psycopg3/docs/basic/copy.html) ·
  [psycopg news](https://www.psycopg.org/psycopg3/docs/news.html) ·
  [PostgreSQL 17 release](https://www.postgresql.org/docs/18/release-17.html)
- SQL Server: [mssql-python en PyPI](https://pypi.org/project/mssql-python/) ·
  [bulk copy quickstart](https://learn.microsoft.com/sql/connect/python/mssql-python/python-sql-driver-mssql-python-bulk-copy-quickstart) ·
  [mssql-python 1.4 bulk copy](https://techcommunity.microsoft.com/blog/sqlserver/mssql-python-1-4-bulk-copy-arrives---load-millions-of-rows-at-native-speed/4503171) ·
  [pyodbc fast_executemany](https://github.com/mkleehammer/pyodbc/wiki/Features-beyond-the-DB-API) ·
  [pyodbc #617](https://github.com/mkleehammer/pyodbc/issues/617) · [pyodbc #867](https://github.com/mkleehammer/pyodbc/issues/867) ·
  [pymssql](https://pymssql.readthedocs.io/en/latest/ref/pymssql.html) ·
  [minimal logging](https://learn.microsoft.com/en-us/sql/relational-databases/import-export/prerequisites-for-minimal-logging-in-bulk-import)
- MySQL/MariaDB: [insert optimization](https://dev.mysql.com/doc/refman/8.4/en/insert-optimization.html) ·
  [LOAD DATA LOCAL security](https://dev.mysql.com/doc/refman/8.4/en/load-data-local-security.html) ·
  [CONPY-266](https://jira.mariadb.org/browse/CONPY-266) ·
  [Connector/Python 2.0 rc2](https://mariadb.com/resources/blog/mariadb-python-connector-2-0-0rc2/) ·
  [PyMySQL cursors](https://pymysql.readthedocs.io/en/latest/modules/cursors.html)
- Arrow/ADBC: [drivers ADBC](https://arrow.apache.org/adbc/current/driver/) ·
  [ADBC PostgreSQL](https://arrow.apache.org/adbc/current/driver/postgresql.html) ·
  [connector-x](https://github.com/sfu-db/connector-x)
- Mapeo de tipos: [AWS Oracle→Aurora PG](https://docs.aws.amazon.com/dms/latest/oracle-to-aurora-postgresql-migration-playbook/chap-oracle-aurora-pg.tables.common.html) ·
  [AWS SQL Server→Aurora PG](https://docs.aws.amazon.com/dms/latest/sql-server-to-aurora-postgresql-migration-playbook/chap-sql-server-aurora-pg.sql.datatypes.html) ·
  [SSMA Oracle](https://learn.microsoft.com/en-us/sql/ssma/oracle/project-settings-type-mapping-oracletosql) ·
  [ora2pg](https://ora2pg.darold.net/docs/configuration/type-control) ·
  [SQLines Oracle→MariaDB](https://sqlines.com/oracle-to-mariadb-compatibility/number) ·
  [MySQL Workbench MSSQL](https://dev.mysql.com/doc/workbench/en/wb-migration-database-mssql-typemapping.html)
