# PLAN + AUDIT_PLAN — Ola 13: rendimiento de la carga bulk (G71–G76) → util_bbdd 7.2.0

- Fecha: 2026-12-11 · Rama: `feat/ola13-carga-bulk` (desde `develop`, HEAD `1aec3631`, util_bbdd 7.1.0, tag `v7.1.0`)
- Flujo: `new_feature` (PLAN → AUDIT_PLAN → IMPLEMENT → AUDIT_CODE → VERSION), con el protocolo de medición de
  `performance_audit_bulk` y de la sesión `2026-10-18b-index-modes-bulk-dump` (G0 antes de implementar).
- Fuentes (util_bbdd_web, solo lectura): `docs/plan/UTIL_BBDD_GAPS.md` (G71–G76), `docs/plan/UTIL_BBDD_GAPS_PLAN.md`
  («Grupo 13», U-13.1 a U-13.6) y `.ai/sessions/2026-12-11-rendimiento-carga/{PLAN,TRACEABILITY}.md`.
- Estado: **aprobado el 2026-12-11 con las decisiones recomendadas (D1–D10)**; IMPLEMENT en curso (un commit por
  historia en la rama, sin push).

---

## 0. Resumen

Seis huecos que la web midió con 200 000 filas y que solo se arreglan en la librería. Todo es **MINOR** (7.2.0):
parámetros opcionales con el valor por defecto de hoy, un campo nuevo con valor por defecto en un dataclass, una
propiedad nueva y estrategias internas. Ninguna firma existente cambia ni deja de aceptar lo que aceptaba.

| Hueco | Historia | Tipo | Medido en la web (200 000 filas) | Puerta |
|---|---|---|---|---|
| G73 | U-13.1 recuento por PK en una consulta por bloque | `perf(bulk)` | 83–97 % de la vista previa; PK compuesta 7–11× por clave | Sin regresión en ningún motor y ganancia en PostgreSQL, SQL Server y MySQL/MariaDB |
| G72 | U-13.2 estrategia del UPDATE en la vista previa | `feat(bulk)` | UPDATE 2,35× (PostgreSQL) y 12,5× (MySQL/MariaDB) más lento sin el privilegio, sin aviso | Funcional (no se mide) |
| G71 | U-13.3 índices secundarios en `bulk_insert_from_chunks` | `feat(bulk)` | Oracle 27 000 filas/s con 2 índices; util_bbdd midió −88 % Oracle, −25 % PostgreSQL, −22 % SQL Server | Ya medido en 2026-10-18b: se confirma con el banco, no condiciona |
| G75 | U-13.5 COPY con `override_identity` | `perf(bulk)` | Sin medir | **A medir**: ≥ 15 % |
| G76 | U-13.6 UPDATE de SQL Server por conjuntos | `perf(bulk)` | pyodbc 26 000/s (INSERT 42 000/s); pymssql 1 250/s | **A medir**: ≥ 15 % |
| G74 | U-13.4 UPDATE y DELETE de Oracle por conjuntos | `perf(bulk)` | UPDATE 8 700/s y DELETE 8 100/s con 2 índices | **A medir**: ≥ 15 % |

---

## 1. Code reality check (util_bbdd 7.1.0)

| Hueco | Lo que hay hoy | Dónde |
|---|---|---|
| G73 | `count_matches(engine, table, keys, pk)` deduplica y consulta `IN` de 1000 claves (PK simple) u `OR` de `AND` de 200 (compuesta), igual en todos los motores, en una conexión | `bulk/preview.py:120-136` (`_PK_BATCH`, `_COMPOSITE_BATCH`) |
| G73 | **La web importa esta función directamente** (`from util_bbdd.bulk.preview import count_matches`) para su pasada por bloques; no está en `__all__` | util_bbdd_web `backend/app/integrations/util_bbdd/bulk.py:257` |
| G73 | Ya existen las piezas por motor para el DELETE: `PostgreSQLAnyDeleteStrategy` (`= ANY(CAST(:pk AS tipo[]))`, `unnest` con PK compuesta) y `MSSQLOpenJsonDeleteStrategy` (OPENJSON con `_fits`/`_openjson_payload`, nivel de compatibilidad ≥ 130 consultado una vez por engine) | `bulk/_execution/delete_strategies.py:178-305, 310-466` |
| G72 | La estrategia del UPDATE se decide en dos sitios: `BulkCrud._update_via_staging` (opción `ExecutionOptions.update_via_staging` y dialecto en `STAGING_UPDATE_DIALECTS` = MySQL/MariaDB + PostgreSQL) y, al ejecutar, `StagingUpdateStrategy` (PostgreSQL consulta `TEMP` antes; MySQL/MariaDB lo descubre por el errno 1044/1142/1227 al crear la temporal y pasa a fila a fila con un WARNING) | `bulk/crud.py:287-289, 1419-1459`; `bulk/_execution/staging_update.py:37, 87-166` |
| G72 | `BulkPreview` es `@dataclass(frozen=True)` sin campo de estrategia; `preview(count_matches=False)` (como la llama la web) no consulta el destino | `bulk/preview.py:47-97`; `crud.py:939-990` |
| G72 | Solo PostgreSQL tiene consulta de privilegio sin escribir (`facts.can_create_temp_tables`, `has_database_privilege`); MySQL/MariaDB no | `metadata/facts.py:93`; `metadata/postgresql/tables.py:44` |
| G71 | `maintenance_scope` necesita la conexión de una `bulk_session` (`TableMaintenance.scope` lanza `RuntimeError` sin ella) y `bulk_*_from_chunks` llaman a `__ensure_no_open_session` y abren su propia sesión: no se pueden combinar | `crud.py:792-803, 1818-1936`; `_execution/maintenance.py:85-140` |
| G71 | `TableMaintenance.scope(disable_constraints=False, index_mode="secondary")` ya hace lo pedido: secundarios no únicos, restauración tras éxito y error, `index_results`; InnoDB se omite en la sesión atómica; Oracle `UNUSABLE`→`REBUILD` confirma | `_execution/maintenance.py`; `_support/secondary_indexes.py` |
| G74 | Oracle no está en `STAGING_UPDATE_DIALECTS` (UPDATE por `executemany`) ni en los dialectos SQL del DELETE (`GenericDeleteStrategy`, `executemany` de `DELETE … WHERE pk = :pk`). Con `on_error="isolate"`, Oracle usa `batcherrors` (y lo apaga con binds LOB: ORA-03106) | `staging_update.py:37`; `delete_strategies.py:51, 162, 469-498`; `crud.py:1432-1436` |
| G74 | La librería admite Oracle 11g (`ROWNUM` en `fk_orphans.py` y `secondary_indexes.py`); el banco tiene un contenedor `oracle11` además del 23 Free | `docker-compose.bench.yml:115-130` |
| G75 | Con `override_identity` en PostgreSQL la sentencia es un `TextClause` (`build_override_identity_text_stmt`) y `_RawInsertStrategy.execute` cae a `connection.execute` (`executemany`); en `*_from_chunks` además va por registros, no por columnas | `crud.py:889-909, 657-664`; `_execution/insert_strategies.py:60-72, 181-213` |
| G76 | SQL Server no está en `STAGING_UPDATE_DIALECTS`: UPDATE por `executemany` (`fast_executemany` con pyodbc) | `staging_update.py:37` |
| Medición | `scripts/bench_bulk.py` mide `bulk_*_from_df` sobre una tabla **sin índices secundarios**, PK simple, sin identity y sin recuento; `scripts/bench_index_modes.py` mide los modos de índices con `from_df` y DDL propio | `scripts/bench_bulk.py:1-31`; `scripts/bench_index_modes.py:1-30` |
| Aislamiento | `Isolator.run_records` reenvía el lote fallido por mitades con el mismo `send` (misma estrategia) dentro de SAVEPOINT; con `batch_errors` (Oracle) usa `batcherrors` | `_support/rejects.py:177-230` |

---

## 2. Orden y fases

```mermaid
flowchart LR
  F0["F0 banco + línea base\n(A/B frente a v7.1.0)"] --> U1["U-13.1 G73\nrecuento"] --> U2["U-13.2 G72\nestrategia UPDATE"] --> U3["U-13.3 G71\níndices en chunks"]
  U3 --> U5["U-13.5 G75\nCOPY identity (a medir)"] --> U6["U-13.6 G76\nUPDATE SQL Server (a medir)"] --> U4["U-13.4 G74\nOracle (a medir)"] --> R(["VERSION 7.2.0"])
```

- Primero lo que la web adopta (G73 llega solo con subir de versión; G72 y G71 alimentan W-15.1 y W-15.2).
- Entre las «a medir», de menor a mayor riesgo: G75 (cambio de una ruta), G76 (estrategia nueva con piezas que ya
  existen para el DELETE), G74 (estrategia nueva en Oracle con versión mínima y LOB).
- U-13.2 se diseña como **fuente única** de la decisión del UPDATE (`resolve_update_strategy`), de modo que U-13.6 y
  U-13.4 solo amplían su tabla de motores y la vista previa los refleja sin más cambios.
- Cada historia: IMPLEMENT → AUDIT_CODE → commit propio (entrada en `CHANGELOG.md` `[Unreleased]`). Un único VERSION al
  final (`release: v7.2.0 - rendimiento de la carga bulk (G71-G76)`). Una historia «a medir» que no pase su puerta no
  se implementa: queda como «medido, sin cambio» en el CHANGELOG y en la respuesta a la web.

Puerta de cada historia: `ruff check`, `ruff format`, `mypy src tests/unit/test_protocol_conformance.py`, `pytest`
(shell limpio sin URLs del banco), `tests/integration/test_bulk_engines.py` en los 5 motores del banco,
`zensical build --strict`; `gen_arquitectura_capas.py` si cambia algún import entre paquetes (no se espera: `bulk` ya
importa `metadata`).

---

## 3. F0 — Banco y línea base (sin cambio en `src/`)

Commit: `chore(bench): recuento, índices secundarios, PK compuesta, identity y chunks en bench_bulk`.

| Cambio en `scripts/bench_bulk.py` | Para |
|---|---|
| `--ops count` (nuevo): `count_matches` de todas las claves, PK presente | G73 |
| `--pk simple\|composite` (PK de 2 columnas: entero + texto corto) | G73, G74, G76 |
| `--secondary-indexes N` (N índices no únicos, como el banco de la web: 2) | G71, G74 |
| `--chunks N`: mide `bulk_*_from_chunks` con bloques de N filas en vez de `*_from_df` | G71 |
| `--disable-indexes` (solo con `--chunks`, tras U-13.3) | G71 |
| `--identity always\|by-default` + `override_identity=True` (PostgreSQL) | G75 |
| `--label <texto>` en `results.csv` y `environment.json` (versión de util_bbdd leída de `util_bbdd.__version__`) | A/B |

**Protocolo A/B (misma franja).** La escritura del banco deriva a lo largo del día, así que nunca se compara con una
medición de horas antes:

1. `git worktree add ../util_bbdd_v710 v7.1.0` (fuera del repo; se borra al cerrar).
2. `scripts/bench_ab.ps1` (nuevo, git-ignored en `build/logs/ola13/`, no se versiona) alterna en cada repetición
   `python -I scripts/bench_bulk.py --label v7.1.0` con `PYTHONPATH=<worktree>/src` y `--label 7.2.0-dev` con `src`
   del repo, con el mismo `--engines/--ops/--pk/...`, 3 repeticiones, 1M filas (200 000 para el recuento con PK
   compuesta en SQLite si pasa de 10 min).
3. Veredicto (el de 2026-10-18b): una mejora **gana** si su mediana es al menos un 15 % menor que la de v7.1.0 (5 %
   para G73, que no tiene alternativa que perder) y su p75 es menor que el p25 de la referencia. Resultados en
   `build/logs/ola13/<historia>/` y resumen en `TRACEABILITY.md`.
4. SQL Server se mide con **pymssql y con pyodbc + ODBC 18** (dos URL), Oracle con 23 Free y, para la versión mínima,
   el contenedor `oracle11`.

Los contenedores se levantan con `docker compose -f docker-compose.bench.yml up -d --wait` (ahora parados, con sus
volúmenes) y se paran al cerrar con `docker compose -f docker-compose.bench.yml stop` (sin `-v`: los volúmenes se
conservan).

**Spikes G0** (antes de escribir código en `src/` para G74 y G76, como en 2026-10-18b): un script de medición en
`build/logs/ola13/spike_*.py` (no se versiona) que ejecuta a mano las sentencias candidatas sobre la misma tabla del
banco (200 000 y 1M filas, 0 y 2 índices) frente al `executemany` actual. Si ninguna candidata da ≥ 15 %, la historia se
cierra sin implementar.

---

## 4. Historias

### U-13.1 — Recuento de coincidencias por PK con una consulta por motor (G73)

`perf(bulk): recuento de coincidencias por PK con una consulta por motor`

| Motor | PK simple | PK compuesta | Lote |
|---|---|---|---|
| PostgreSQL | `pk = ANY(CAST(:k AS tipo[]))` | `(a, b) IN (SELECT * FROM unnest(CAST(:k0 AS t0[]), CAST(:k1 AS t1[])))` | 50 000 claves (un parámetro por columna) |
| SQL Server (nivel ≥ 130 y valores que caben, `_fits`) | `pk IN (SELECT CAST([value] AS t) FROM OPENJSON(:j))` | `EXISTS`/`JOIN` con `OPENJSON(:j) WITH (c0 t0 '$[0]', c1 t1 '$[1]')` | 20 000 claves (un parámetro) |
| MySQL / MariaDB | `IN` de 1000 (como hoy) | `(a, b) IN ((?, ?), …)` (constructor de filas) | 1000 filas |
| Oracle, SQLite | Como hoy | `(a, b) IN ((…), …)` (D9) | 1000 (límite de Oracle de la lista) |
| HSQLDB y resto | Como hoy | Como hoy | — |

- Cambios: `bulk/preview.py` (`count_matches` delega en un `_MatchCounter` por dialecto; firma y semántica
  **sin cambios**, porque la web la importa), reutilizando sin moverlos `_sql_type`, `_fits`/`_column_fits` y
  `_openjson_payload` de `delete_strategies.py` (import interno dentro de `bulk`, sin refactor).
- Semántica que se conserva: claves deduplicadas, filas **distintas** del destino; claves con algún `None` no cuentan
  (hoy `IN (NULL)` no casa: se filtran antes de enviar); tipos numpy convertidos a Python como en el DELETE.
- Si un bloque no cabe en OPENJSON (`_fits` falso) o el nivel es < 130, ese bloque va por la vía de hoy.
- Tests (`tests/unit/test_bulk_preview.py`, `tests/unit/bulk/test_count_matches_dialects.py` nuevo): SQL generado por
  dialecto (compilado, sin BD) para PK simple y compuesta; en SQLite real, mismo recuento que la implementación de
  7.1.0 para PK simple/compuesta, claves repetidas, `None` en una columna de la clave, lotes que cruzan el tamaño de
  bloque y lista vacía; integración (`tests/integration/test_bulk_engines.py`): mismo recuento en los 5 motores con PK
  simple y compuesta.
- Medición: `--ops count --pk simple|composite`, 1M claves, A/B. Esperado: PostgreSQL y SQL Server de varias veces;
  MySQL/MariaDB con PK compuesta.

### U-13.2 — Estrategia del UPDATE en la vista previa (G72)

`feat(bulk): estrategia del UPDATE en la vista previa`

- API (MINOR):
  - `BulkPreview.update_strategy: BulkUpdateStrategy | None = None` (último campo, con valor por defecto: los
    constructores posicionales y `fingerprint()` no cambian; `None` en INSERT y DELETE).
  - `BulkUpdateStrategy` (nuevo, `@dataclass(frozen=True)`, exportado en `util_bbdd.bulk`):
    `kind: Literal["staging", "row_by_row", "executemany"]`, `reason: str` (código estable) y `verified: bool`.
    - `staging`: tabla temporal o UPDATE por conjunto (tras U-13.6/U-13.4 también SQL Server y Oracle).
    - `row_by_row`: el motor la admite pero falta el privilegio (`BULK_UPDATE_TEMP_PRIVILEGE_MISSING`).
    - `executemany`: el motor no tiene vía por conjunto (`BULK_UPDATE_DIALECT_WITHOUT_STAGING`) o la instancia la
      desactivó (`BULK_UPDATE_STAGING_DISABLED`, `ExecutionOptions(update_via_staging=False)`).
    - `verified=False` (D4) cuando no se puede saber sin escribir: MySQL/MariaDB con roles activos que
      `information_schema` no refleja; entonces `kind="staging"` con `reason="BULK_UPDATE_PRIVILEGE_UNVERIFIED"`.
- Cambios:
  - `bulk/_execution/staging_update.py`: `resolve_update_strategy(engine, *, enabled, connection) ->
    BulkUpdateStrategy`, **única** fuente de la decisión, usada por la vista previa y por `BulkCrud`
    (`_update_via_staging` pasa a leerla; el descubrimiento por errno al crear la temporal se mantiene como red).
  - `metadata/facts.py` + `metadata/mysql/…`: `can_create_temp_tables` para MySQL/MariaDB por lectura:
    `information_schema.USER_PRIVILEGES` y `SCHEMA_PRIVILEGES` de `CURRENT_USER()` (global o del esquema de la tabla,
    con comodines de esquema), sin `SHOW GRANTS` (texto libre). Único punto con SQL de catálogo (ADR-003).
  - `bulk/preview.py` + `crud.py` `preview`: con `operation="update"` calcula la estrategia **también con
    `count_matches=False`** (es una lectura de catálogo, una vez por instancia, cacheada como `_temp_tables_allowed`).
- Tests: `tests/unit/test_bulk_preview.py` (SQLite → `executemany`; `update_via_staging=False` → `executemany`;
  INSERT/DELETE → `None`; `fingerprint()` igual que en 7.1.0 para la misma entrada); `tests/unit/bulk/
  test_update_strategy.py` (nuevo: PostgreSQL con y sin `TEMP` y MySQL con y sin el privilegio, con conexión simulada;
  la vista previa no ejecuta ningún DDL/DML: se comprueba con un `before_cursor_execute` que solo ve `SELECT`);
  integración: usuario del banco sin `TEMP` (PostgreSQL, `REVOKE TEMP ON DATABASE … FROM PUBLIC` en una BD de prueba)
  y sin `CREATE TEMPORARY TABLES` (MySQL y MariaDB) → `row_by_row`, y la carga real coincide con lo previsto.
- No se mide (es funcional).

### U-13.3 — Índices secundarios desactivados en la carga por bloques (G71)

`feat(bulk): índices secundarios desactivados en la carga por bloques`

- API (MINOR):
  - `bulk_insert_from_chunks(..., disable_indexes: bool | Literal["secondary"] = False)`. `"all"` se rechaza con
    `InvalidArgumentError` (`BULK_CHUNKS_DISABLE_INDEXES_ALL`): exige desactivar constraints, que G71 pide no tocar.
  - `BulkCrud.last_maintenance_result: MaintenanceScopeResult | None` (propiedad nueva; D5): `index_results` de la
    última carga por bloques con índices desactivados (también si falló o se canceló); `None` si no los desactivó. El
    retorno (`int`) no cambia.
- Cambios: `crud.py` `bulk_insert_from_chunks` entra, **dentro** de su `bulk_session()` y antes del primer bloque, en
  `TableMaintenance.scope(disable_constraints=False, index_mode="secondary", …)` (sin pasar por la comprobación de
  sesión del método público). Orden de salida: restauración de índices → commit o rollback de la sesión.
  - PostgreSQL y SQL Server: DDL dentro de la transacción; un error o una cancelación deshacen carga e índices juntos.
  - Oracle: `UNUSABLE` se aplica antes de cargar (confirma una transacción todavía vacía); ante error, se deshace lo
    pendiente y se reconstruye (comportamiento actual de `maintenance_scope`). Si el proceso muere a mitad, los índices
    quedan `UNUSABLE` (riesgo R3).
  - MySQL/MariaDB InnoDB: en la sesión atómica se omite (como hoy) y `index_results` lo dice; con
    `commit_every_n_chunks`, `DROP`/`ADD INDEX`.
  - SQLite: sin soporte, `index_results` vacío y un INFO.
  - Solo INSERT (D6).
- Tests: `tests/unit/bulk/test_bulk_insert_from_chunks.py` (SQLite: parámetro aceptado, `"all"` rechazado,
  `last_maintenance_result`); `tests/unit/bulk/test_maintenance_scope.py` con engine simulado para el orden
  desactivar → bloques → restaurar en éxito, error en el bloque 2 y `OperationCancelledError`; integración en los 5
  motores: índices iguales que al crear la tabla tras éxito, error y cancelación; Oracle sin índices `UNUSABLE` al
  terminar; mismas filas que sin la opción.
- Medición: `--chunks 50000 --secondary-indexes 2 [--disable-indexes]`, 1M filas, A/B dentro de 7.2.0-dev (la opción
  apagada es la referencia). Se espera el orden de 2026-10-18b (Oracle −88 %, PostgreSQL −25 %, SQL Server −22 %); no
  condiciona la historia (la opción es explícita y por defecto apagada).

### U-13.5 — COPY con `override_identity` en PostgreSQL (G75, a medir)

`perf(bulk): COPY con override_identity en PostgreSQL`

- Hecho a verificar en el banco (G0): según la documentación de PostgreSQL, `COPY FROM` escribe los valores de las
  columnas identity como `OVERRIDING SYSTEM VALUE`, también con `GENERATED ALWAYS`. **PENDIENTE DE VERIFICAR** en
  PostgreSQL 17 del banco antes de tocar código.
- Cambio: `crud.py` (`__resolve_stream_insert` y la preparación del INSERT de `*_from_df`): si el dialecto es
  PostgreSQL y la estrategia resuelta es `PostgresCopyStrategy`, se usa el `Insert` de columnas (vía COPY, también por
  columnas en `*_from_chunks`) en vez del `TextClause`. Con `generar_sql=True`, `psycopg2` u otra estrategia, el
  `TextClause` de hoy. La secuencia no avanza igual que hoy (`sync_pk_sequences` sigue siendo el remedio).
- Riesgo propio: con `on_error="isolate"`, la bisección reenvía por la misma estrategia (COPY): hay que probar que un
  lote con una fila mala aparta solo esa fila con identity `ALWAYS`.
- Tests: unitarios de selección de sentencia (COPY frente a `TextClause` según driver y `generar_sql`); integración en
  PostgreSQL con identity `ALWAYS` y `BY DEFAULT`: mismos valores de identity que con 7.1.0, `isolate` con una fila
  mala, `bulk_insert_from_chunks` y `from_df`.
- Medición: `--identity always|by-default --ops insert`, 1M filas, A/B frente a v7.1.0. Puerta ≥ 15 %.

### U-13.6 — UPDATE de SQL Server por conjuntos (G76, a medir)

`perf(bulk): UPDATE de SQL Server por conjuntos`

- Candidatas (spike G0, D3):
  - **A** — `UPDATE t SET … FROM t JOIN OPENJSON(:j) WITH (…) s ON t.pk = s.pk`: una sentencia y un parámetro por
    lote, sin tabla temporal, igual con pymssql y pyodbc; reutiliza `_fits`/`_openjson_payload` del DELETE (B-02).
  - **B** — `#tmp` (`SELECT TOP 0 … INTO #tmp`) + carga con la estrategia INSERT del motor + `UPDATE … FROM` + `DROP`.
    Con pymssql la carga a `#tmp` es la del INSERT (5 700/s): el techo es ese.
- Se implementa la candidata que pase la puerta (si pasan las dos, la más rápida con pymssql, que es el caso de la web
  por defecto). Entra en `STAGING_UPDATE_DIALECTS` y en `resolve_update_strategy` (`kind="staging"`), con
  `update_via_staging=False` como salida de emergencia (ya existe). Fallback por lote a `executemany` si no cabe en
  OPENJSON o el nivel es < 130 (A), o sin permiso en `tempdb` (B, casi imposible: `#tmp` no requiere permisos).
- Misma semántica que el resto de vías por conjunto: solo filas existentes, PK nula no actualiza, última aparición gana
  (deduplicado en Python como `StagingUpdateStrategy`).
- Tests: SQL compilado de la estrategia; integración con pymssql y pyodbc (mismos valores finales que 7.1.0 con tipos
  `DECIMAL`, `DATETIME2`, `NVARCHAR(MAX)`, `VARBINARY`, nulos, PK compuesta y PK repetida en el lote; `isolate` con
  una fila mala).
- Medición: `--ops update`, PK simple y compuesta, 0 y 2 índices, 1M filas, pymssql y pyodbc, A/B. Puerta ≥ 15 % en
  al menos un driver sin regresión > 5 % en el otro.

### U-13.4 — UPDATE y DELETE de Oracle por conjuntos (G74, a medir)

`perf(bulk): UPDATE y DELETE de Oracle por conjuntos`

- La petición de la web dice «tabla temporal global + `MERGE`», pero en Oracle **crear una GTT es DDL y confirma la
  transacción** (rompería la atomicidad de `bulk_session`) y deja un objeto permanente. Candidatas (spike G0, D2):
  - **A (recomendada)** — `JSON_TABLE` sobre un bind CLOB por lote, como OPENJSON en SQL Server:
    `MERGE INTO t USING (SELECT … FROM JSON_TABLE(:j, '$[*]' COLUMNS (…))) s ON (t.pk = s.pk) WHEN MATCHED THEN UPDATE
    SET …` y `DELETE FROM t WHERE (pk…) IN (SELECT … FROM JSON_TABLE(:j, …))`. Sin DDL ni privilegios. Requiere
    Oracle ≥ 12.2 (se consulta `server_version_info` una vez por engine; en 11g, `executemany` como hoy).
  - **B** — Tabla temporal privada (`ORA$PTT_…`, Oracle ≥ 18c, `ON COMMIT DROP DEFINITION`) + `executemany` a la
    PTT + `MERGE`. Si su creación confirma o no la transacción: **PENDIENTE DE VERIFICAR** en el spike.
  - Descartada: GTT permanente (DDL que confirma, requiere `CREATE TABLE`, objeto residual).
- Límites de A: columnas LOB/`RAW`/`BLOB` en el UPDATE y fechas/números que no se representan sin pérdida en JSON →
  `executemany` para ese lote (como `_fits` en SQL Server); con `on_error="isolate"` y `batcherrors` activo, se
  mantiene `executemany` (rechazos por fila exactos).
- Cambios: `staging_update.py` (estrategia Oracle) y `delete_strategies.py` (`OracleJsonTableDeleteStrategy` en el
  resolver), `resolve_update_strategy` (`kind="staging"` en Oracle ≥ 12.2).
- Tests: SQL compilado; integración en Oracle 23 Free (mismos valores que 7.1.0 con `NUMBER(p,s)`, `DATE`,
  `TIMESTAMP`, `VARCHAR2`, `CLOB` (fallback), nulos, PK compuesta, PK repetida; mismos rechazos con `isolate`) y en
  `oracle11` (fallback a `executemany`, mismo resultado).
- Medición: `--ops update,delete`, 0 y 2 índices, PK simple y compuesta, 1M filas, A/B. Puerta ≥ 15 %.

---

## 5. API: qué es MINOR

| Cambio | Tipo | Compatibilidad |
|---|---|---|
| `BulkPreview.update_strategy` (campo nuevo con `None` por defecto) y `BulkUpdateStrategy` (tipo nuevo en `util_bbdd.bulk`) | MINOR | Campo al final con valor por defecto; `fingerprint()` no lo incluye (la huella de 7.1.0 sigue valiendo, G66) |
| `bulk_insert_from_chunks(disable_indexes=False)` | MINOR | Parámetro keyword-only opcional; por defecto, lo de hoy |
| `BulkCrud.last_maintenance_result` | MINOR | Propiedad nueva |
| `facts.can_create_temp_tables` para MySQL/MariaDB | MINOR | Hoy solo PostgreSQL; misma firma |
| `update_via_staging` (docstring): también SQL Server y Oracle si U-13.6/U-13.4 entran | MINOR (comportamiento interno) | Mismos resultados; `False` vuelve a la vía anterior. Precedente: B-01 (PostgreSQL) entró en una MINOR |
| `count_matches`, COPY con identity, estrategias por conjunto | Interno | Sin cambio de firma ni de resultado |

Cambio observable que va al CHANGELOG aunque no rompa la API: en SQL Server y Oracle, los **triggers de sentencia**
(`AFTER UPDATE` de SQL Server, `FOR EACH STATEMENT` de Oracle) se disparan una vez por lote en vez de una por fila;
los de fila de Oracle (`FOR EACH ROW`) siguen igual. Ya pasó con PostgreSQL y MySQL al introducir el staging.

---

## 6. Documentación

- `docs/guides/benchmarks.md`: resultados A/B de cada historia con su protocolo (y las que no pasaron la puerta).
- Guía de bulk (`docs/guides/` y `docs/api/` del módulo): `disable_indexes` en `*_from_chunks`,
  `last_maintenance_result`, `update_strategy`, motores con UPDATE/DELETE por conjunto y la nota de triggers.
- `CHANGELOG.md` `[Unreleased]` por historia; VERSION 7.2.0 con `pyproject.toml` y `sync.instructions.md`.
- Respuesta a la web (sin tocar su repo desde aquí): estado de G71–G76 para su `UTIL_BBDD_GAPS.md`, en el
  `TRACEABILITY.md` de esta sesión.

---

# AUDIT_PLAN

## Riesgos funcionales

- **R1 (G73)**: la web importa `count_matches` de un módulo sin `__all__`; un cambio de firma la rompería sin aviso.
  Se mantiene la firma y se añade un test que la fija (nombre, parámetros y tipo de retorno).
- **R2 (G72)**: la consulta de privilegio de MySQL/MariaDB no ve los roles activos (MySQL 8) ni los privilegios por
  proxy: puede decir «sin privilegio» cuando lo hay o al revés. Mitigación: `verified=False` y `reason` explícito; la
  ejecución sigue descubriéndolo al crear la temporal (red de 7.1.0) y la web solo avisa, no bloquea.
- **R3 (G71)**: en Oracle, si el proceso muere entre `UNUSABLE` y `REBUILD`, los índices quedan inutilizables (las
  consultas que los usen fallan con ORA-01502 según `SKIP_UNUSABLE_INDEXES`). La librería no puede reaccionar a un
  `kill`; la web lo tratará en el AUDIT_PLAN de W-15.2 (D7).
- **R4 (G71)**: PostgreSQL toma `ACCESS EXCLUSIVE` y SQL Server `Sch-M` durante toda la carga: la tabla queda
  bloqueada para lecturas. Va en el docstring; la opción está apagada por defecto.
- **R5 (G74/G76)**: semántica de triggers de sentencia (ver §5) y del `rowcount` (la librería no lo usa en UPDATE).
- **R6 (G75)**: con COPY, un valor que no cumple el tipo falla en el lote entero (como hoy el INSERT por COPY sin
  identity); la bisección de `isolate` lo reparte por la misma vía: hay test.

## Riesgos técnicos (LSP/ISP)

- Las estrategias nuevas implementan los Protocols existentes (`InsertExecutionStrategyProtocol`,
  `DeleteExecutionStrategyProtocol`, la de UPDATE por staging): se añaden a `tests/unit/test_protocol_conformance.py`.
- `resolve_update_strategy` concentra la decisión que hoy está repartida en tres sitios (`crud.py`, `staging_update.py`,
  `parallel_loader.py`): es la única ampliación de responsabilidad, acotada a la estrategia del UPDATE (sin refactor
  del resto; `parallel_loader` solo cambia para leerla).
- `BulkCrud` (2 022 líneas) crece poco: `disable_indexes` reutiliza `TableMaintenance`; el resto vive en
  `_execution/` y `preview.py`.
- Conversión de tipos a JSON (OPENJSON y `JSON_TABLE`): fechas con zona, `Decimal` de alta precisión, `float`
  NaN/inf, binarios. Se reutiliza `_fits` (probado en B-02) y se amplía para Oracle con tests por tipo; ante la duda,
  `executemany` para el lote.
- Tamaño del bind: OPENJSON con `NVARCHAR(MAX)` y `JSON_TABLE` con CLOB por lote; el lote se limita en bytes además
  de en filas.
- **Validez de la medición**: Docker local con deriva diaria. Solo A/B alternado en la misma franja, 3 repeticiones,
  mediana + p25/p75; los números de la web (200 000 filas, una repetición) solo ordenan.
- Async: `AsyncDatabaseManager` no usa `BulkCrud`; sin impacto.

## Riesgos de seguridad

- Sin SQL con valores interpolados: las claves y filas viajan como **un parámetro** (arrays en PostgreSQL, JSON en SQL
  Server y Oracle); los identificadores, citados por el `identifier_preparer`, como hoy.
- La consulta de privilegios lee `information_schema` del usuario actual; no expone credenciales ni nombres de otros
  usuarios en `reason` (solo el código y el privilegio).
- El banco solo crea y borra `zz_util_bbdd_bench*`; la prueba de `REVOKE TEMP` se hace en una base de datos de prueba
  del contenedor y se restaura en el `finally`.

## Simplificaciones

- `BulkUpdateStrategy.kind` con los tres valores de la petición de la web (D4), aunque `row_by_row` y `executemany`
  ejecuten lo mismo: distinguen «falta un permiso» de «el motor no lo tiene», que es lo que la web quiere avisar.
- G71 reutiliza `TableMaintenance` tal cual, sin nueva lógica de índices.
- G73, G74 y G76 reutilizan las piezas de B-01/B-02 (arrays de PostgreSQL, OPENJSON) sin moverlas de módulo.
- Sin opciones públicas nuevas para el A/B: se compara contra el tag `v7.1.0` en un worktree.

## Fuera de alcance

- Adopción en la web (W-15.0 a W-15.2), sesión propia en util_bbdd_web.
- `prefetch_blocks` (la web ya lo resolvió por motor en 2.14.0), pymssql frente a pyodbc más allá de G76,
  `LOAD DATA LOCAL INFILE`, `bulk_copy` de pymssql y `APPEND_VALUES` de Oracle (motivos en la sesión de la web).
- `disable_indexes` en `bulk_update_from_chunks`/`bulk_delete_from_chunks` (D6) y un helper para reconstruir índices
  `UNUSABLE` tras un `kill` (D7).

## Veredicto: **GO_CONDICIONAL**

Condiciones (finitas):

1. Respuesta a las decisiones D1–D10.
2. F0 (banco extendido + línea base A/B) antes de cualquier cambio de rendimiento en `src/`.
3. G75 verificado en el banco (COPY con identity `ALWAYS`) y spikes G0 de G76 y G74 **antes** de su IMPLEMENT; una
   historia «a medir» que no dé ≥ 15 % se cierra sin código.
4. Contenedores del banco disponibles (incluido `oracle11` para la versión mínima de G74).

---

## 7. Decisiones para el usuario

| # | Decisión | Recomendación |
|---|---|---|
| D1 | Orden | F0 → U-13.1 → U-13.2 → U-13.3 → U-13.5 → U-13.6 → U-13.4 → VERSION 7.2.0 (una sola release, un commit por historia) |
| D2 | G74 Oracle: `JSON_TABLE` sin DDL (≥ 12.2), tabla temporal privada (≥ 18c, commit por verificar) o GTT permanente | Spike de A y B; implementar `JSON_TABLE` si pasa la puerta. GTT descartada (DDL que confirma) |
| D3 | G76 SQL Server: OPENJSON por lote o `#tmp` + `UPDATE … FROM` | Spike de las dos; la que pase, priorizando pymssql (driver por defecto de la web) |
| D4 | `BulkUpdateStrategy`: tres valores de la petición (`staging`/`row_by_row`/`executemany`) + `reason` + `verified` | Sí, con `verified=False` cuando MySQL/MariaDB no lo puede asegurar sin escribir |
| D5 | Dónde devolver `index_results` de G71 | Propiedad `last_maintenance_result` (el retorno `int` no cambia; cambiarlo sería MAJOR) |
| D6 | `disable_indexes` solo en el INSERT por bloques o también en UPDATE/DELETE | Solo INSERT (es lo medido y lo que pide W-15.2) |
| D7 | Helper para reconstruir índices `UNUSABLE` de Oracle tras un `kill` | No en 7.2.0; queda para el AUDIT_PLAN de W-15.2 (posible hueco nuevo) |
| D8 | Puerta de las «a medir» | ≥ 15 % de mediana, 3 repeticiones alternas, 1M filas, p75 < p25 de v7.1.0 (G73: ≥ 5 %) |
| D9 | G73: constructor de filas también en Oracle y SQLite con PK compuesta (además de PostgreSQL, SQL Server y MySQL/MariaDB) | Sí: el coste está en el `OR` de `AND` y la sintaxis es estándar en ambos |
| D10 | Método A/B | Worktree del tag `v7.1.0` alternado con la rama en la misma franja; sin opciones públicas solo para medir |
