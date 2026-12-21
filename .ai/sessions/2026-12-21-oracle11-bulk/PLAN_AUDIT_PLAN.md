# Los 7 fallos de `bulk` en Oracle 11

Tipo de commits: `fix(metadata)` y `fix(bulk)` (dos fallos reales de la librería) y `test` (tests que suponen
funciones de Oracle 12+ o un banco completo). Van en 9.3.0.

Los 7 tests tienen **cuatro causas**. Dos son fallos de la librería que afectan a cualquier Oracle 11, y dos son
supuestos de los tests que el banco de Oracle 11 no cumple.

## PLAN

### Hechos comprobados (banco, 2026-12-21)

Reproducción: `run.sh` de la sesión B-3 (contenedor thick con Instant Client 19.33 contra `util_bbdd_bench_oracle11`,
Oracle 11.2.0.2 XE, usuario SYSTEM). Resultado: 7 failed, igual que en la sesión del ORA-24816
(`build/logs/o11bulk_antes.txt`). Sondas en `scripts/`.

| # | Test (`tests/integration/`) | Causa | Tipo |
|---|---|---|---|
| 1 | `test_bulk_audit_20261001.py::test_oracle_batch_errors_isolate_errors_the_bisection_could_not` | C-1 | librería |
| 2 | `test_bulk_engines.py::test_maintenance_scope_all_restores_uniques_and_inbound_fks` | C-2 | librería |
| 3 | `test_bulk_engines.py::test_parallel_all_restores_uniques_and_inbound_fks` | C-2 | librería |
| 4 | `test_bulk_engines.py::test_generated_insert_without_pk_runs_and_keeps_pyformat_text` | C-3 | test |
| 5 | `test_bulk_engines.py::test_sync_pk_sequences_with_name_that_needs_quoting` | C-3 | test |
| 6 | `test_bulk_engines.py::test_oracle_all_recreates_unique_indexes_without_constraint` | C-4 (y C-2) | banco |
| 7 | `test_bulk_engines.py::test_oracle_all_duplicates_leave_the_unique_index_dropped_with_its_ddl` | C-4 (y C-2) | banco |

**C-1. `batcherrors` con un LOB da `ORA-03106` en las filas siguientes a un error** (`sonda_batcherrors.py`).

Hay 12 filas en lotes de 6, con 4 filas erróneas (`ORA-00001`, `ORA-12899`, `ORA-01438`, `ORA-01400`) y un `CLOB` de
9000 caracteres. En Oracle 11, el segundo lote rechaza bien la fila 7 (`ORA-01438`), pero las filas 8 a 11 vuelven de
`getbatcherrors()` con `ORA-03106: fatal two-task communication protocol error`. Así se rechazan 7 filas y se pierden
tres buenas (8, 9 y 11). Sin la columna CLOB, se rechazan exactamente las 4 erróneas. La conexión sigue sirviendo
después: el lote siguiente y las lecturas funcionan.

Es el mismo error que S-5 encontró en el UPDATE con LOB (`crud.py`: allí se aísla por bisección y no con
`batcherrors`). Entonces el INSERT no fallaba con Oracle 23, y sigue sin fallar.

**C-2. `ALL_CONSTRAINTS.INDEX_OWNER` está vacío en Oracle 11** (`sonda_index_owner.py`, `sonda_catalogo.py`).

| | Oracle 11.2 | Oracle 23 |
|---|---|---|
| `INDEX_OWNER` de la PK y la UNIQUE | `NULL` | el propietario |

Dos consultas excluyen o marcan el índice de una constraint con `c.index_owner = i.owner`. En Oracle 11 no casan:

- `metadata/oracle/indexes.py` `fetch_unique_indexes_without_constraint_sql` (lo usa `bulk` con
  `disable_indexes="all"`). El índice de la PK sale **dos veces**: como `pk` y como índice único suelto. Así
  `disable_indexes="all"` intenta borrarlo y recrearlo con `DBMS_METADATA`, y lo informa como `skipped`. Es lo que
  ven los tests 2 y 3.
- `metadata/oracle/catalog.py` `Kind.INDEXES`: la marca `primary` del índice de la PK sale `0`. Con un origen
  Oracle 11, `migrate` (`extractors/_snapshot.py` descarta `index.primary`) copia el índice de la PK como un índice
  único más, y `doc` lo muestra como índice normal.

**C-3. Columnas identidad (Oracle 12c+).** SQLAlchemy no emite `Identity()` con un servidor anterior a 12, así que la
columna queda sin valor por defecto:

- el test 4 inserta sin `id` y da `ORA-01400`;
- en el test 5, `sync_pk_sequences` no encuentra identidad que sincronizar y devuelve `[]`. Es lo correcto: el test
  desempaqueta un resultado y da `ValueError`.

Es una función que Oracle 11 no tiene.

**C-4. `DBMS_METADATA.GET_DDL` no funciona en el banco** (`sonda_o11.py`). Da `ORA-39212: XSL stylesheets not loaded
correctly` u `ORA-06502`. La imagen `gvenzl/oracle-xe:11.2.0.2-slim-faststart` no trae `$ORACLE_HOME/rdbms/xml/xsl`,
y no se puede arreglar dentro del contenedor. En un Oracle 11 completo, `GET_DDL` existe desde 9i.

Los tests 6 y 7 necesitan el DDL para borrar y recrear el índice único. Sin él, la librería hace lo previsto: no toca
el índice y lo informa como `skipped`, con el error de `GET_DDL` en el motivo. Ya hay un test para ese caso:
`test_oracle_all_skips_unique_index_without_ddl_privileges`, que pasa en Oracle 11.

### Cambios

| # | Qué | Dónde |
|---|---|---|
| 1 | C-2: `NVL(c.index_owner, c.owner) = i.owner` en las dos consultas. En 12+ no cambia nada, porque `INDEX_OWNER` está relleno; en 11 casa con el propietario de la constraint, que es el de su índice salvo un índice de otro esquema (raro y sin cambio respecto a hoy) | `metadata/oracle/indexes.py`, `metadata/oracle/catalog.py` |
| 2 | C-1: en `Isolator._run_batch_errors`, si algún error de `getbatcherrors()` es `ORA-03106`, el envío no es fiable. Se vuelve al SAVEPOINT del lote y se aísla por bisección, como sin `batcherrors`. Vale para las tres vías (`run_records`, `run_frame`, `run_columns`), en cualquier versión y con cualquier causa del `ORA-03106`. Se registra con un `DEBUG` | `bulk/_support/rejects.py` |
| 3 | C-3: los tests 4 y 5 se saltan con Oracle anterior a 12 (`server_version_info`), con el motivo «columnas identidad: Oracle 12c+» | `tests/integration/test_bulk_engines.py` |
| 4 | C-4: los tests 6 y 7 se saltan si `DBMS_METADATA.GET_DDL` no funciona en el servidor. Una consulta previa y el motivo con el error de Oracle | `tests/integration/test_bulk_engines.py` |
| 5 | Pruebas nuevas: unitaria del paso a bisección con `ORA-03106` (cursor falso); unitaria de las dos consultas con `NVL`; integración en cualquier Oracle: `unique_indexes()` no repite el índice de la PK y el catálogo marca `primary` | `tests/unit/bulk/`, `tests/unit/metadata/`, `tests/integration/` |
| 6 | Docs: CHANGELOG `### Corregido` (los dos fallos). `troubleshooting.md`: `ORA-03106` en el aislamiento de Oracle 11, y el índice único `skipped` con `ORA-39212`/`ORA-06502` cuando `DBMS_METADATA` no está instalado (Oracle XE slim) | `CHANGELOG.md`, `docs/guides/troubleshooting.md` |

Sin cambios:

- el UPDATE con LOB, que sigue aislando por bisección (S-5);
- `batcherrors` sin `ORA-03106`: un envío y nada más;
- la vía de `GET_DDL` (sin DDL, `skipped`, como hoy).

### Riesgos de regresión

- **C-2 en Oracle 12+**: `NVL` devuelve el mismo valor porque `INDEX_OWNER` está relleno. El resultado no cambia, y
  lo comprueban la integración de Oracle 23 y los dorados de metadatos.
- **C-1**: solo actúa si aparece `ORA-03106`, que hoy daría filas buenas rechazadas. El coste es una bisección de ese
  lote, lo mismo que sin `batcherrors`. `max_rejects` se aplica igual en la bisección.
- **Dorados de metadatos de Oracle**: son de Oracle 23 y no deben cambiar.

## AUDIT_PLAN

### Decisiones para el usuario

| ID | Decisión | Opciones | Recomendación |
|---|---|---|---|
| D-1 | C-1, `ORA-03106` con `batcherrors` | a) volver al SAVEPOINT y bisecar el lote si aparece `ORA-03106`, en cualquier versión y vía; b) no usar `batcherrors` en un INSERT con LOB en Oracle anterior a 12; c) solo documentarlo | **a)**: arregla la causa (un resultado de `batcherrors` que no es fiable) sin detectar versiones ni columnas, y vale también para las vías que S-5 no cubrió. b) necesita las columnas en un punto que hoy no las tiene (el INSERT `from_df` prepara antes de abrir el aislador) |
| D-2 | C-2, `INDEX_OWNER` vacío | a) `NVL(c.index_owner, c.owner)` en las dos consultas; b) casar solo por nombre de índice y propietario de la tabla | **a)**: el cambio mínimo, y en 12+ da exactamente lo mismo |
| D-3 | C-3, tests de identidad | a) saltarlos con Oracle anterior a 12; b) adaptarlos a secuencia y trigger en 11 | **a)**: la función (identidad) no existe en 11. `sync_pk_sequences` ya devuelve `[]` sin identidad |
| D-4 | C-4, tests que necesitan `GET_DDL` | a) saltarlos si `GET_DDL` no funciona en el servidor y documentarlo; b) cambiar el banco a la imagen completa `gvenzl/oracle-xe:11` (más disco y memoria, en una VM de 8 GB ya justa); c) que la librería genere un DDL de respaldo desde el catálogo | **a)**: la librería ya se comporta bien sin `GET_DDL`. c) recrearía el índice sin su almacenamiento ni su tablespace, y cambia un comportamiento seguro (no tocar) por otro con pérdida |
| D-5 | Commits | a) `fix(metadata)` (C-2), `fix(bulk)` (C-1) y `test` (C-3 y C-4), con el CHANGELOG en `### Corregido`; b) uno solo | **a)**: son causas independientes y cada commit se revierte por separado |

### Cumplimiento

- **API pública**: sin cambios.
- **SQL de catálogo**: solo en `metadata/` (ADR-003).
- **Oracle 11**: con este plan, de los 7 tests pasan 3 (1, 2 y 3) y se saltan 4 con motivo. Ninguno se salta por un
  fallo de la librería.

### Verificaciones previstas

- ruff, ruff format, mypy completo y la suite completa.
- Oracle 11 (`run.sh`, `-k "oracle and (bulk or dump)"`): hoy 60 passed y 7 failed; con el plan, 63 passed y 4
  skipped, más las pruebas nuevas.
- Oracle 23: la integración de `bulk`, `dump`, metadatos y `migrate` sin cambios.
- `zensical build --strict`.

### Veredicto

**GO_CONDICIONAL**: listo para IMPLEMENT cuando se aprueben D-1 a D-5.
