# TRAZABILIDAD

## Metadatos de la sesión
- id: 2026-12-18-ola15-rendimiento-tipos
- fecha: 2026-12-18
- rama: `feat/ola15-rendimiento-tipos` en los dos repos (util_bbdd desde `develop` `e6916aa9`, 9.0.1; web desde
  `develop` `8370766`, 3.2.2)
- skill: new_feature (historias `test`/`fix`/`perf`/`feat`), coordinada con util_bbdd_web
- fase: PLAN + AUDIT_PLAN + IMPLEMENT + VERSION (cerrada el 2026-12-20: util_bbdd 9.1.0 y util_bbdd_web 3.3.0 publicadas)

## Solicitud recibida
De .ai\sessions\2026-12-17-propuestas-rendimiento-bulk-dump\PROPUESTAS_MEJORA.md realizar El plan DEBE TENER ENCUENTA LA
API Y LA WEB Y COORDINAR todo, se iran generando por fases con su commit, pero se realizara una sola subida de versión en
ambos proyectos. PLAN y AUDIT_PLAN. Autorizo modificar util_bbdd_web desde util_bbdd.

## Contexto aportado
- `PROPUESTAS_MEJORA.md` de la sesión 2026-12-17 (fuente de las historias).
- `CLAUDE.md`, `.github/SHARED_INSTRUCTIONS.md`, contrato `new_feature` y agente Plan Architect.
- Dos revisiones delegadas (solo lectura): proceso y convenciones de la web; SemVer, release, banco y tests de la librería.

## Resumen de lo ejecutado por la IA
- Lectura del contrato de PLAN/AUDIT_PLAN (`new_feature.prompt.md`, `plan-architect.agent.md`) y del formato de las olas
  13 y 14 (`PLAN_AUDIT_PLAN.md` único, historias con su commit, puertas A/B).
- Comprobaciones en el código:
  - resolver de INSERT y reutilización de OPENJSON (`mssql_update.py`, `delete_strategies.py`);
  - la ruta de identidad por `TextClause` (`crud.py:1391-1417`);
  - `get_insert_columns` y `_is_required`;
  - el alcance de `DumpPlan.fingerprint()`;
  - los puntos de `NUMBER` sin precisión y de `VARCHAR2(n)`;
  - las capas de imports (`gen_arquitectura_capas.py --edges`);
  - que no hay recuento estimado ni `async def` en `bulk`/`dump`.
- Línea base: `ruff check` limpio; `pytest` 8110 pasados y 710 saltados en 240 s (`build/logs/plan_ola15_*.txt`).
- Web: ADR-006 (sin ruta local; la librería se publica antes), D-4 «No por ahora» (estimación de recuentos), W-09 medido
  sin efecto, W-13 sin test, parámetros de operaciones fuera de `openapi.json`, último hueco G83.
- Emitidos `00_REQUEST.md`, `00_CONTEXT_SNAPSHOT.md` (control G0: GO_CONDICIONAL) y `PLAN_AUDIT_PLAN.md`
  (veredicto GO_CONDICIONAL con las decisiones D-1 a D-5).
- En util_bbdd_web: sesión `2026-12-18-ola15-rendimiento-tipos/` con `00_REQUEST.md` y `PLAN.md` (parte web) y fila en su
  `INDEX.md`.
- Sin cambios en `src/`, tests ni código de la web. Sin commits.

## IMPLEMENT (en curso)

Commits de util_bbdd (rama `feat/ola15-rendimiento-tipos`):

| Historia | Commit | Qué |
|---|---|---|
| H0 | `73355056` | Propuestas, plan de la ola 15, plantilla y estándares en español |
| L0.3 (TY-08) | `64a1d3c3` | El volcado no escribe columnas calculadas ni `rowversion` del destino (aviso `GENERATED_TARGET_COLUMNS`) |
| L0.4 (TY-02) | `7815dea5` | `NUMBER` de Oracle con escala 0 → `DECIMAL/NUMERIC(38,0)`; PK sin precisión → `BIGINT` |
| L0.5 | `da06ca89` | `TINYINT` de MariaDB → `SMALLINT` en SQL Server (elección `TYPE_CHOICE_NARROWER_RANGE`) |
| L0.6 (TY-04) | `4bb19d6d` | `VARCHAR2(n CHAR)` hacia Oracle |
| L0.2 | `7f68883d` | Matriz de fidelidad entre motores: 18 casos pasan, 14 `xfail(strict=True)` con su historia |
| L1.3 (D-04, D-03, D-1) | `ebecfc1d` | `run(expected_fingerprint=…)`, recuentos en paralelo, `estimate_row_counts` y `row_count_mode` |
| L0.1 | `f55a5dd3` | `scripts/bench_dump_wide.py`, guía de benchmarks y `MEDICIONES.md` (línea base) |
| L1.1 (B1, P-02) | `d88380b5` | INSERT por OPENJSON en SQL Server con pymssql: 200K −91 %, 1M −90 % |
| L1.3 (test) | `a571382c` | El recuento de excepciones públicas incluye `DumpPlanChangedError` (se escapó en `ebecfc1d`) |
| L1.2 (D-01) | `9eb7d85c` (`fix`) | Adaptador de valores por columna y `NUMBER` sin precisión exacto; 5 casos de L0.2 pasan |
| H-1 | `6bc325c9` | `executemany` de pymssql en trozos de 16 MB: `oracle:mssql` con LOB pasa de no terminar a ~52 s |
| L1.5 (TY-13 A + B4) | `daec4fe6` | Seis grupos de tipos elegibles nuevos y `TypeChoice.min_version` / `target_version` |
| (test) | `639ffc79` | Dorados de caracterización de migrate con el DDL de L0.4–L0.6 |
| L2.4 (P-05) | `6e9292c6` | COPY binario en PostgreSQL (`pg_copy_format="auto"`): 1M −18 %, `mssql:postgresql` −17 % |
| L2.2, L2.3 | — | Spikes descartados (no pasan la puerta) |
| L2.1 (P-00) | `408764ac` | `DumpConfig(server_side_copy="auto")`: `INSERT … SELECT` en el servidor; PG −60 %, MariaDB −64 % |
| L2.5 (P-07) | `a380d15b` | `DumpConfig(max_chunk_bytes=…)`: memoria pico −33/−36 % con LOB |
| L3.1 + L3.2 (TY-01/03/09, D-02) | `e89b60f1` | `type_check`, proyección en el origen y políticas de valores; los 9 `xfail` de L0.2 pasan (32/32) |
| L3.3a (TY-02, TY-06) | `13a7967f` | `number_fallback="NUMERIC"`, `numeric_fallback` y `*_fallback_choices`; validación en el constructor |
| L3.3b-1 (TY-05) | `3adabd9f` (`fix`) | Enteros `UNSIGNED` de MariaDB/MySQL a un tipo que cubre el rango; `CanonicalColumn.unsigned`; dorados regenerados |
| L3.3b-2 (TY-13 B1) | `f25b18e8` | `TINYINT(1)` y `NVARCHAR(MAX)` como elecciones propias; `CanonicalColumn.display_width`; 3 casos nuevos en L0.2 |
| L3.3c (TY-13 B3) | `0de8fe89` | `oracle_length_semantics`, `oracle_max_string_size` y `VARCHAR2(32767 CHAR)` elegible |
| L3.3d (TY-07, TY-10) | `877a7657` | `bfile_mode`, `XMLTYPE` con `XMLSERIALIZE`, `rowversion` → `BINARY(8)`/`BYTEA`/`RAW(8)`; 2 casos nuevos en L0.2 |
| L3.4 (TY-13 C) | `ea82cb85` | `TypeChoice.value_adapters`, `VALUE_ADAPTERS` en `bulk`, 8 alternativas con conversión; 8 casos nuevos en L0.2 (45/45) |
| L3.5 (D-05) | `03a2b759` | `bulk_*_from_chunks(parallel=)` y `ParallelBulkLoader.load_chunks`: un bloque por partición, envío acotado a `2 × hilos`; `test_chunks_parallel.py` (6) |
| L3.6 (TY-13 B5) | `ab272240` | `MigrationPlanner(column_overrides=)`, `migrate/_column_overrides.py`, aviso `TYPE_CHOICE_AVAILABLE`, `MigrationPlan.column_overrides` serializado; `test_column_overrides.py` (21) |
| L3.5 corrección | `d1dea9e6` (`fix`) | `bulk_*_from_chunks(parallel=)` con un plan de un hilo sigue en serie y atómica (antes, una transacción por bloque); hallado al preparar W-B3 |

H7 (release 9.1.0, 2026-12-18): CHANGELOG con la sección «Cambios de comportamiento», versión en `pyproject.toml`,
README, `docs/index.md`, `docs/roadmap.md` y pie del diagrama de capas (400 ficheros). `ruff`, `mypy` (401 ficheros) y
`zensical build --strict` limpios; `pytest` 8363 passed, 780 skipped (`build/logs/ola15/pytest_910.txt`);
`pytest -m integration` 803 passed, 38 skipped, 6 fallos `[pyodbc]` IM002 del entorno
(`build/logs/ola15/integration_910.txt`); `dist/util_bbdd-9.1.0-py3-none-any.whl` y su `.sha256`. Sin push, PR ni tag.

Commits de util_bbdd_web (parte A, API ya publicada):

| Historia | Commit | Qué |
|---|---|---|
| — | `b5c1c45` | Plan de la parte web |
| W-A1 (W-13) | `0ce5895` | `identity` → `identity_by_default_on_null` al llamar a `MigrationPlanner` |
| W-A2 (W-01) | `3c4cdec` | `run_dump` sin los `COUNT(*)` de la vista previa |
| W-A3 (W-08) | `73c774e` | `integrations/util_bbdd/engine.py`: engine sin la conexión directa del manager |
| W-A4 (W-03) | `84ed3ec` | Recuentos de la vista previa en paralelo (4 hilos por lado) |
| W-A5 (W-05) | `5b76213`, `35d8946` | `dump_apply` y `bulk_apply` con 6 h; el segundo corrige un test del worker que suponía 1 h |
| W-A7 (W-10) | `102458d` | SHA-256 de los artefactos una sola vez |
| W-A6 (W-04) | `ff426c3` | Opciones de rendimiento del volcado: `manage_indexes="all"`, `parallel_pk_ranges`, `commit_every_n_chunks` |

Commits de util_bbdd_web, parte B (H6: rama local `wip/ola15`, contra la librería local en un entorno desechable;
`pyproject.toml` y `uv.lock` sin tocar, ADR-006). Los hashes cambian al llevarlos a `feat/ola15-rendimiento-tipos`
en H8, detrás del pin W-B0:

| Historia | Commit (wip) | Qué |
|---|---|---|
| W-B1 (G84) | `e79a589` | `run_dump(reviewed=…)` usa la huella de util_bbdd guardada en la vista previa: aplicar no replanifica |
| W-B2 (G85) | `e3ae4de` | `row_count` exacto o estimado en la vista previa; «≈» en la tabla y en el total |
| W-B3 (G86) | `6c609b6` | Insert en paralelo con `_stream(parallel=…)` sin concatenar; «Desactivar índices» con «Paralelo» |
| W-B4 (G87) | `a16d40b` | `target_version`, `min_version`/`value_adapters`, `numeric_fallback`, `oracle_length_semantics`, `oracle_max_string_size` |
| W-B5 (G88) | `44fa10b` | Grupo «Datos y tipos», `server_side_copy`, `max_chunk_mb`, avisos del plan en la vista previa, opciones por motor |
| W-B6 (G89) | `b924ed8` | `column_overrides`, pestaña «Tipos elegibles» y «Replanificar» |
| W-B7 | `1a6a3cc` | GAPS G84-G89, cabecera (9.1.0) y registro en `UTIL_BBDD_GAPS_PLAN.md` |

Cierre de H6 (2026-12-18), sobre `1a6a3cc`: backend `ruff format --check`, `ruff check`, `mypy` y
`export_openapi --check` limpios; `pytest` 1093 pasados y 111 saltados (los del banco sin contraseña). Frontend
`typecheck`, `eslint`, `format:check` y `build` limpios; `vitest` 361 de 361 con `--maxWorkers=6`. `test:coverage` con
los workers por defecto da timeouts de 5 s por carga; con `--maxWorkers=4` queda uno, «envía los parámetros tipados y
abre el detalle» (5,07 s), que solo tarda 3–4 s, igual que en la base `ff426c3`: no es una regresión.

Publicación de util_bbdd 9.1.0 (2026-12-18): PR #44 a `main` con la CI en verde, fusionada (`9ad97368`); tag `v9.1.0`
sobre la fusión; release con las notas del CHANGELOG, wheel y `.sha256` (el ZIP de la documentación lo adjunta el
workflow «Docs Release ZIP» al subir el tag); `develop` avanzada hasta `main`.

H8 y H9 en util_bbdd_web (rama `feat/ola15-rendimiento-tipos`, 2026-12-19):

| Historia | Commit | Qué |
|---|---|---|
| W-B0 | `e0e4a7f` | Pin util_bbdd 9.1.0 (solo cambia util-bbdd en `uv.lock`, uv 0.13.13; hash = `.sha256` de la release) |
| W-B1…W-B7 | `44e7003`, `fc15a56`, `8035af4`, `97db5f2`, `f8d3c9a`, `1e08ace`, `c5f8ee3` | Cherry-pick de `wip/ola15`; los conflictos del CHANGELOG (dos entradas al principio de `### Changed`) se resolvieron conservando las dos |
| release | `0e197e1` | util_bbdd_web **3.3.0** (7 sitios de versión y CHANGELOG) |

Verificación con el wheel publicado: backend 1093 passed, 111 skipped; integración contra el banco 99 passed, 10
saltados por motor; frontend 361 tests, `build`, `format:check`, `lint` y `typecheck`; `zensical build --strict` y
`uv lock --check`. La primera pasada de integración falló en 9 tests de migración por tablas y vistas `zz_` que
dejaron los bancos de esta ola en los esquemas del banco (`zz_wide`, `zz_h1ms_*`, `zz_bf`): se borraron y pasa.

Desviaciones del plan:

- **L0.1**: el banco de tabla ancha es un script nuevo, `scripts/bench_dump_wide.py`, en lugar de ampliar
  `bench_dump.py` (pares de motores distintos y verificación por hash; documentado en `docs/guides/benchmarks.md`).
  La primera línea base no valía: `zz_wide` es origen de un par y destino de otro, y al recrear el destino se vaciaba el
  origen del par siguiente (a partir de la 5.ª medición el origen tenía 0 filas). Ahora cada medición repuebla su origen
  fuera del tiempo medido y un origen vacío no verifica.
- **L0.2 → L3.2**: `BINARY_DOUBLE` NaN de Oracle llega a PostgreSQL como NULL; L3.2 necesita además una política
  `nan_policy="keep"` hacia destinos que admiten NaN (se amplía su alcance).
- **L0.2 → L1.2**: el `NUMBER` sin precisión de Oracle se refleja con `asdecimal=False` y SQLAlchemy convierte el
  `Decimal` a `float` al enlazar (con el driver directo no se pierde). Lo arregla el adaptador por columna de L1.2.
- **W-A3**: la web no tenía forma pública de crear solo el engine; `engine.py` reproduce la validación del manager con
  APIs públicas (`ConnectionParamsManager.prepare_and_validate`, `DriverValidator`, `SQLAlchemyEngineFactory`).
- **L1.3**: el código de `DumpPlanChangedError` sigue la convención de la jerarquía (nombre de la clase):
  `DUMP_PLAN_CHANGED_ERROR`, no `DUMP_PLAN_CHANGED` como decía el plan. `row_count_mode="estimate"` solo cambia
  `source_rows`: con el destino estimado, las filas cargadas (después − antes) dejarían de ser exactas.
- **H-1 (hallazgo de L0.1)**: el volcado de LOB grandes hacia SQL Server con pymssql no termina (el servidor corta la
  conexión tras ~250 s) en 9.0.1 ni en la rama. Queda como historia de F1 (`MEDICIONES.md`).
- **Test inestable heredado**: `tests/unit/dump/test_orchestrator.py::TestCrossEngineTableMatching::
  test_same_engine_no_regression` falla al ejecutarlo solo o con su fichero (también en la 9.0.1) y pasa en la suite
  completa: depende del orden. No es de esta ola; queda anotado para `/tech-debt`.
- **Web, suite completa**: 1054 pasados y 1 fallo por carga (`test_previous_documentation_is_checked_on_launch`,
  `worker_crash` con el banco midiendo a la vez); pasa al repetirlo solo.
- **L1.1**: con OPENJSON, `DATETIME2` conserva los microsegundos; el `executemany` de pymssql los truncaba a
  milisegundos. El test de integración compara con esa diferencia y el CHANGELOG lo anota como efecto visible.
- **L1.3 → test**: el commit de L1.3 no actualizó `tests/unit/test_exceptions_public_module.py` (recuento 46 → 47); se
  corrigió en un commit `test` aparte al ejecutar la suite unitaria completa en L1.2.
- **L1.2 → `fix(bulk)`**: la preparación de 200 BLOB de 1 MB baja de 90–220 ms a < 1 ms, pero el volcado completo no
  mejora (±5 %, intervalos solapados; `MEDICIONES.md`): por la regla del plan, el commit es `fix(bulk)`, no `perf`.
- **L1.2**: el `NUMBER` sin precisión se arregla en la tabla reflejada por `BulkCrud` (`exact_numeric_binds`: copia del
  tipo con `asdecimal=True`), no en el adaptador de valores: el `float` lo producía el procesador de parámetros de
  SQLAlchemy, después de la normalización. Las columnas `FLOAT`/`BINARY_DOUBLE` y las de escala 0 no cambian.
- **L1.4 descartada**: primero no se pudo medir (solo el driver ODBC «SQL Server» heredado). El 2026-12-19, con ODBC
  Driver 18, se midió: `setinputsizes` en las columnas `(max)` no mejora (+2,4 % de tiempo, misma memoria pico; 10
  rondas, 200K filas; `MEDICIONES.md`). Puerta no superada: descartada.
- **L1.5**: las alternativas llevan requisitos por motor (`{"mariadb": "10.7"}`), no una versión única: MySQL comparte
  las tablas de MariaDB y no tiene `UUID`, y `JSON` exige versiones distintas (10.2 / 5.7). `TypeChoice.min_version` es
  la del motor destino pedido. Se comprobó en el banco que `UUID` (MariaDB 11.4) y `BOOLEAN` (Oracle 23.26) reciben los
  valores de `BulkCrud` sin conversión; `JSON` de SQL Server 2025 no (el banco es 2022). `VARCHAR(MAX)` hacia SQL Server
  no lleva versión mínima: existe en todas, la condición es la collation UTF-8 (va en el motivo).
- **L2.4**: `pg_copy_format` admite `"text"` y `"auto"`, no `"binary"` como decía el plan: forzar binario en un lote
  con JSON o tipos mezclados fallaría o cambiaría valores; `"auto"` ya usa binario siempre que es exacto.
- **Dorados de caracterización** (`tests/fixtures/metadata_golden/*_migrate_ir.json`): L0.4–L0.6 no los regeneraron
  (solo corren con el banco); se regeneraron en un commit `test` aparte tras revisar que el diff es el DDL previsto.
- **F2, spikes descartados**: L2.3 (`bulk_copy` de pymssql, −12 % frente a L1.1) y L2.2 (direct path de Oracle, 3–5
  veces más lento por lote). Cifras en `MEDICIONES.md`. No proponer de nuevo salvo con una carga por tabla completa.
- **L2.1**: una sola sentencia por tabla, no por rangos de PK como decía el plan: la copia ya no pasa por el cliente y
  los rangos solo añadirían transacciones. Las tablas copiadas no tienen registro en la auditoría de `bulk` y el
  progreso da una actualización por tabla (documentado en `DumpConfig`). El catálogo de códigos de error se regeneró
  aquí también para `BULK_PG_COPY_FORMAT_INVALID`, que faltaba desde el commit de L2.4.
- **L2.5**: solo `DumpConfig.max_chunk_bytes`, sin `BatchOptions.max_batch_bytes`: la memoria la fija el lote de
  lectura (los búferes del driver se dimensionan con él), no el de escritura; hacia SQL Server con pymssql el lote de
  escritura ya se acota por bytes desde H-1. El tamaño se estima con una muestra de 32 filas por tabla.
- **L3.1 + L3.2 en un commit**: la proyección (L3.1) y las políticas (L3.2) comparten el plan de lectura por tabla
  (`_ReadPlan`) y la matriz de L0.2 las prueba juntas. `type_check="warn"` por defecto añade avisos al plan (fuera de la
  huella): la web debe tratarlos como avisos genéricos (W-B). La proyección de `money`, `BIT(n)`, `INTERVAL YEAR TO
  MONTH` y `sql_variant` es incondicional: esas tablas antes fallaban. Al pasar la suite completa saltó la regla #1
  de arquitectura (SQL de catálogo fuera de `metadata/`) también para la consulta `pg_attribute` de L2.4
  (`6e9292c6`), que se escapó entonces: ambas lecturas viven ahora en `metadata/column_types.py`.
- **L3.3d**: sin `udt_name` de PostgreSQL: los dominios ya se resuelven a su tipo base en `metadata/postgresql/catalog.py`
  y los `USER-DEFINED` restantes (enum, compuestos, extensiones) siguen yendo a texto con aviso. JSON (21c) y BOOLEAN
  (23ai) de Oracle según la versión ya llegaron en L1.5 (`target_version`).
- **L3.4**: `TypeChoice.value_adapters` (una por alternativa, como `min_version`) en lugar del `value_adapter: str`
  único del plan. La conversión no viaja con el plan: `bulk` la deduce del tipo de la columna destino (`UUID`,
  texto de longitud 1, texto, entero), así que también vale para un DDL creado a mano. Cambio de comportamiento:
  `timedelta` hacia texto pasa a ISO 8601 (9.0.1 escribía `'26:03:04'` hacia MariaDB y fallaba hacia SQL Server).
- **L3.6**: una FK interna como clave se rechaza (`MIGRATE_COLUMN_OVERRIDE_FK_COLUMN`) en lugar de aceptarla:
  `align_fk_types` le daría después el tipo de la referenciada y la elección se perdería sin aviso. Por lo mismo, esas
  columnas no llevan `TYPE_CHOICE_AVAILABLE`. El aviso sale también sin `column_overrides` (el selector de la web lo
  necesita en el primer plan): los planes de 9.1.0 tienen más avisos `INFO` que los de 9.0.1 (a anotar en H7). La
  validación contra el esquema va en `plan()`, no en el constructor, que no conoce las tablas.
- **L3.3c, hallazgo fuera de alcance**: `NVARCHAR(n)` de SQL Server va a `NVARCHAR2(n)`; con el juego nacional
  `AL16UTF16` y `MAX_STRING_SIZE=STANDARD` el máximo es 2000 caracteres, así que `NVARCHAR(2001..4000)` falla al crear
  la tabla en Oracle. Es anterior a la ola; queda anotado para una historia propia. El banco de Oracle es `STANDARD`.
- **W-B5**: las opciones que solo aplican a un motor (`PARAM_ENGINES` en `launchLayout.ts`) se ocultan **y no se
  envían**; antes, las de origen Oracle de la migración se ocultaban pero viajaban con su valor por defecto. La vista
  previa muestra los avisos del plan que la web no cubría (`SHOWN_PLAN_WARNINGS` excluye los que ya tenían su propio
  aviso); con origen SQLite aparece el aviso general `SQLITE_SOURCE` de util_bbdd (se ajustó el test de la API que
  exigía que no hubiera ninguno).
- **W-B6**: «Replanificar» lanza otro `migrate_plan` con los parámetros del plan y `column_overrides`; las elecciones
  que no casan con ninguna columna listada (p. ej. con schema) se conservan. El patrón del parámetro va sin `{1,4000}`
  (con `\w` Unicode, pydantic-core supera su límite de tamaño de regex) y el tope pasa a `max_length=4000`.
- **W-B5/W-B6, separación de commits**: repartir fragmentos con `git diff -U0` + `git apply --cached --unidiff-zero`
  rompió `jobs.py` y desordenó `operations.py`. Se reconstruyeron los ficheros compartidos desde la versión completa
  (stash) quitando los bloques de W-B6, y el contrato se regeneró desde el código.
- **Entorno**: solo está instalado el driver ODBC antiguo «SQL Server», sin ODBC 17/18, así que las mediciones con
  pyodbc (puerta de L1.1, P-08 de L1.4) no son representativas. Las de SQL Server usan pymssql.

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| SOLICITUD | `.ai/sessions/2026-12-18-ola15-rendimiento-tipos/00_REQUEST.md` | emitido |
| CONTEXTO (G0) | `.ai/sessions/2026-12-18-ola15-rendimiento-tipos/00_CONTEXT_SNAPSHOT.md` | emitido |
| PLAN + AUDIT_PLAN | `.ai/sessions/2026-12-18-ola15-rendimiento-tipos/PLAN_AUDIT_PLAN.md` | emitido |
| Parte web | `util_bbdd_web/.ai/sessions/2026-12-18-ola15-rendimiento-tipos/{00_REQUEST,PLAN}.md` | emitido |

## Directrices para Futuras IAs
- **[coordinación lib/web]**:
  - La web no puede fijar una versión de util_bbdd sin publicar: la ADR-006 descarta la ruta local.
  - Para una sola subida de versión: parte A de la web (API ya publicada) en cualquier momento; parte B validada en local
    con la librería en un entorno desechable (H6); release de la librería; fijación y parte B con commits.
- **[dump/huella]**:
  - `DumpPlan.fingerprint()` incluye `skipped_columns` y `required_target_columns` y solo puede cambiar en una MAJOR.
  - Lo que añada una MINOR tiene que ir en `DumpPlan.warnings`, que no entran en la huella.
- **[bulk/SQL Server identidad]**:
  - Las tablas con identidad se escriben por un `TextClause` (`crud.py:1391-1405`) y las estrategias especiales la ceden
    al `executemany`.
  - Una estrategia nueva de SQL Server que no cubra `SET IDENTITY_INSERT` apenas acelera el volcado.
- **[SemVer de DDL]**: un cambio del DDL por defecto que corrige pérdida de datos se ha publicado como MINOR (4.3.0 G28,
  0.31.0 H-21, 6.0.0 F-2.6 dentro de una MAJOR por otro motivo). Cambiar un *fallback* sin pérdida (p. ej. `DOUBLE` por
  defecto) sería incompatible.
- **[dump/lectura por tabla]**: `DumpOrchestrator._read_plans` (`_ReadPlan`: proyecciones, columnas omitidas y
  `ChunkPolicy`) se calcula en serie antes de los hilos; `_select_list` arma el `SELECT` y `_typed_chunks` aplica la
  política. Una tabla con proyección o política no usa `server_side_copy`. Lógica pura en `dump/_value_policies.py`.
- **[arquitectura/regla #1]**: cualquier SQL que nombre `pg_attribute`, `all_tab_columns`, `sys.*`… fuera de
  `metadata/` rompe `tests/unit/test_architecture_metadata_rules.py`; ejecuta la suite completa, no solo el módulo.
- **[release/versión]**: `tests/unit/test_docs_version.py` exige la versión en `pyproject.toml`, CHANGELOG, README
  (dos sitios), `docs/index.md`, `docs/roadmap.md` y el pie de `docs/architecture.md` (lo da
  `gen_arquitectura_capas.py`); `.ai/CURRENT_STATE.md` y `SESSIONS_DIGEST.md` van a mano.
- **[integración/SQL Server]**: los fallos `[pyodbc]` con `IM002` en `pytest -m integration` son del equipo (sin ODBC
  17/18); los de pymssql sí cuentan.
- **[web/repartir commits]**: no repartir un diff con `git diff -U0` + `git apply --cached --unidiff-zero`; reconstruir
  cada fichero desde su versión completa quitando los bloques de la otra historia y regenerar el contrato.
- **[banco/limpieza]**: los scripts de benchmark (`bench_dump_wide.py`, pruebas de H-1) dejan tablas `zz_*` en los
  esquemas del banco y los tests de migración de la web las meten en sus planes; bórralas (y las vistas `zz_*` que
  deje un plan aplicado) antes de `pytest tests/integration` en la web.
- **[web/recuentos]**: la estimación de recuentos se descartó «por ahora» en la web (D-4 de
  `2026-12-15-rendimiento-excel-recuentos`); reabrirla es decisión del usuario.
- **[tests/sqlalchemy.inspect]**: `sqlalchemy.orm` registra al importarse un inspector para `object`
  (`orm/base.py`, `@inspection._inspects(object)`); desde entonces `sa.inspect()` acepta un MagicMock. Un test con
  engine falso que llegue a `BulkCrud.reflect_table` pasa o falla según el orden: parchea `reflect_table` (caso
  `test_same_engine_no_regression`, `15a0e844`).
- **[migrate/Oracle texto]**: los límites de `NVARCHAR2`, `NCHAR` y `CHAR` están en `OracleTextMixin`
  (`migrate/transformers/_oracle_strings.py`: `_nvarchar2`, `_fixed_char`, `_overflow`); un transformer `* → Oracle`
  nuevo los usa en lugar de emitir `NCHAR(n)`/`CHAR(n)` sin límite.

## Cierre (2026-12-20)

- util_bbdd **9.1.0** publicada (PR #44, `9ad97368`, tag `v9.1.0`) y util_bbdd_web **3.3.0** (`0e197e1`).
- Continuación fuera de la ola: util_bbdd **9.1.1** (PR #45, `ef89d96d`; `ff44c07e` corrige las longitudes de
  `NVARCHAR2`, `NCHAR` y `CHAR` hacia Oracle, el hallazgo de L3.3c). La web la fija en 3.3.1.
- Lo que la ola dejó fuera (TY-11, TY-13 B6, P-04, P-06, P-09, D-06, W-07, W-11, W-12) pasa a la ola 16:
  `../2026-12-19-ola16-plan-migracion-tipos/PLAN_AUDIT_PLAN.md`, fases L5, R y B.

## Veredicto final
Veredicto: CLOSED
Pendientes al cierre:
- Ninguno en esta sesión; los elementos aplazados se siguen en la ola 16.
