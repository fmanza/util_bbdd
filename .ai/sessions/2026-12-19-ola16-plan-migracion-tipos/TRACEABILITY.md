# TRAZABILIDAD

## Metadatos de la sesión
- id: 2026-12-19-ola16-plan-migracion-tipos
- fecha: 2026-12-19
- rama: `feat/ola16-plan-migracion-tipos` en los dos repositorios (util_bbdd desde `ef89d96d`, 9.1.1; web desde
  `develop` tras W-0)
- skill: new_feature, coordinada con util_bbdd_web
- fase: VERSION cerrada (util_bbdd 9.2.0 y web 3.4.0 publicadas y desplegada la web en local, 2026-12-20)

## Solicitud recibida
1. «Queremos inlcuir mejoras en "Plan de migración DDL" con los utiomos cambio introducidos con los tipo de datos. Dame
   solo información de que hacer.»
2. «Sí, prepara el PLAN y AUDIT_PLAN de esta ola»
3. (2026-12-20) «que huecos quedan pendientes» → «Añadelo todo al PLAN»
4. (2026-12-20) «Sí, apruebo con tus recomendaciones y autorizo modificar util_bbdd_web» (D-2 a D-7 con la
   recomendación del plan).
5. (2026-12-20) «Subir .ai/sessions/2026-12-17-propuestas-rendimiento-bulk-dump/PROPUESTAS_MEJORA.md» → «subelo todo»:
   push de las ramas de la ola 16 de los dos repositorios y de `develop` de la web.
6. (2026-12-20) «sigue con L3» → L3, L5 y W-2.
7. (2026-12-20) «súbelo todo y sigue con H4»: push de L3, L5 y W-2 (`cf9a4598` y `f473244` en origin) y H4.
8. (2026-12-20) «súbelo todo»: push de las trazabilidades (`9c1a3f8b`, `f4d9620`); `wip/ola16` sigue local.
9. (2026-12-20) Ejecución de volcado `01MA8FB271SWHTMV7SE24DW4Y6` (web 3.3.1, util_bbdd 9.1.1): «Constraints que no se
   reactivaron» y segunda columna cortada → «Haz el hotfix ahora en la librería y la web». Respuestas: alcance mínimo;
   dentro de 9.2.0 (sin versiones de parche); publicar las dos (util_bbdd 9.2.0 y web 3.4.0).

## Contexto aportado
- `CLAUDE.md` y `.github/SHARED_INSTRUCTIONS.md` (importado)
- `.github/prompts/new_feature.prompt.md` y `.github/agents/plan-architect.agent.md`
- Código y sesiones listados en `00_CONTEXT_SNAPSHOT.md`

## Resumen de lo ejecutado por la IA
- Localizada la pantalla «Plan de migración DDL» (operación `migrate_plan` de util_bbdd_web) y los cambios de tipos
  de 9.1.0 (L1.5, L3.3a–d, L3.4, L3.6) y 9.1.1 (`ff44c07e`).
- Contrastado lo que la web 3.3.0 ya adoptó (W-B4, W-B6) con la API de la librería: quedan 6 mejoras, entregadas como
  respuesta informativa.
- Corrección durante el PLAN: la web **ya traduce** `MIGRATE_TYPE_OVERRIDE_NEEDS_EXTENDED`
  (`backend/app/jobs/operations/migrate.py:93`); la respuesta informativa decía que no.
- Comprobado que la huella del plan es el hash del DDL (los avisos no entran), que `PlanWarning.code` de la web es
  `str | None` y que la elección de una columna no se puede casar por `source_type` (`RAW(16)` llega como `RAW`).
- Emitidos `00_REQUEST.md`, `00_CONTEXT_SNAPSHOT.md` y `PLAN_AUDIT_PLAN.md` (GO_CONDICIONAL, D-1 a D-4).
- 2026-12-20: inventario de huecos pendientes en el registro de huecos de la web (ninguno abierto; G16, G69 y G70
  informativos), en las trazabilidades de la ola 15 de los dos repositorios y en `PROPUESTAS_MEJORA.md`.
- 2026-12-20: plan ampliado («añádelo todo»):
  - limpieza Z-1 a Z-3 (cierre de la ola 15, cabecera de huecos);
  - L3 (TY-13 B7) dentro (D-1 tomada por el usuario);
  - L4 nueva: **fallo encontrado**, `BINARY(n)` de SQL Server se emite como `RAW(n)` sin límite
    (`sqlserver_to_oracle.py:116-117`) y `_ORACLE_RAW_MAX` no sigue `oracle_max_string_size`;
  - L5 (TY-13 B6, `ENUM` con `CHECK`);
  - W-6 y W-7 (huecos G90–G93), Fase R (TY-11) y Fase B (P-04, P-06, P-09, D-06, W-07, W-11, W-12) con su puerta.
- El código del aviso pasa a llamarse `ORACLE_LENGTH_EXCEEDED` (cubre texto y binario). Decisiones nuevas D-5 a D-7.
- Hasta aquí, fase de solo lectura: sin cambios en `src/`, tests ni util_bbdd_web.

### IMPLEMENT (2026-12-20)

| Historia | Repositorio | Commit | Verificación |
|---|---|---|---|
| Z-1 | librería | `408748d9` | — |
| L1 `ORACLE_LENGTH_EXCEEDED` | librería | `710c5b09` | suite: 8409 passed, 780 skipped; dorados sin cambios |
| L2 `type_choices(oracle_max_string_size=)` | librería | `ebeb1b70` | suite: 1 fallo (`error_codes.md` sin regenerar), corregido; `test_error_codes` 100 passed |
| (usuario) `PROPUESTAS_MEJORA.md` | librería | `ac6874f8` | — |
| L4 `BINARY`/`RAW` hacia Oracle | librería | `d2e4a2cc` | suite: 8429 passed, 780 skipped (`build/logs/ola16_l4_pytest.txt`); dorados sin cambios |
| L3 `NVARCHAR(>2000)`/`NCHAR(>2000)` | librería | `6b0959b1` | suite: 8458 passed + 1 fallo del test genérico del catálogo (no sabía construir claves por desbordamiento), adaptado; `tests/unit/migrate` 2061 passed (`build/logs/ola16_l3_pytest.txt`) |
| L5 `ENUM` con `CHECK` | librería | `cf9a4598` | suite: 8478 passed, 781 skipped (`build/logs/ola16_l5_pytest.txt`); dorados sin cambios |
| W-0 + Z-3 | web | `26ba317` (en `develop`) | — |
| Z-2 | web | `e1492af` | — |
| W-1 conversión y versión mínima | web | `edaa157` | vitest de migrate y tipos en verde |
| W-2 tipo real de los *fallback* | web | `f473244` | backend: 3 tests nuevos, suite 1096 passed, 111 skipped; vitest de migrate 16 passed; `tsc` y `eslint` limpios |
| Hotfix `validate_fks_after` | librería | `c65cdbb7` | test que reproduce la cascada (falla sin el arreglo); SQLAlchemy real: tras `invalidate()` da «Can't reconnect until invalid transaction is rolled back» y `rollback()` lo resuelve; suite 8479 passed, 781 skipped (`build/logs/ola16_hotfix_pytest.txt`) |
| Hotfix `Badge` recortado | web | `a73a0c0` | test con el estilo en línea de `NO_CLIP_BADGE` (falla sin el arreglo); vitest de `dump` 14 passed |
| H4 · W-4 tipos según `MAX_STRING_SIZE` | web | `eb59157` | contra la librería local; test de API (4000/32767/422) y vitest (quitar y avisar); contrato regenerado |
| H4 · W-5 aviso de longitud traducido | web | `85307d3` | plan real MariaDB → Oracle con `code` y `proposals` (texto `VARCHAR2(5000 CHAR)`, binario `RAW(3000)`, sin propuesta por encima de 32767) |
| H4 · W-6 motivos y ayuda | web | `31efa70` | Suites de H4 con la librería local: backend 1098 passed, 111 skipped (`util_bbdd_web/build/logs/ola16_h4_backend_pytest.txt`); frontend 366 passed + 6 *timeouts* por carga, que pasan al repetirlos (44 passed); `zensical build --strict` limpio. W-6: replanificación con `VARCHAR2(n CHAR) CHECK` y `VARCHAR2(n CHAR)` → DDL con `CHECK (... IN ('a', 'bb'))` y `VARCHAR2(3000 CHAR)` |

Decisiones y hallazgos de IMPLEMENT:

- **L3**: las claves `NVARCHAR(>2000)` y `NCHAR(>2000)` solo existen de SQL Server a Oracle. Es el único caso con
  alternativa en línea: con `STANDARD`, `VARCHAR2(n CHAR)` llega a 4000 y `NVARCHAR`/`NCHAR` de SQL Server no pasan
  de 4000; con `EXTENDED` (`NVARCHAR2` hasta 16383) esas columnas ya no acaban en LOB. Otros desbordamientos
  (`VARCHAR(n > 4000)` de MariaDB o PostgreSQL) no tienen tipo en línea con `STANDARD`: siguen con la `proposal` de L1.
- **L3/L5, plantilla `{n}`**: la longitud de la columna entra en la alternativa (`VARCHAR2({n} CHAR)`); se escribe `n`
  o la longitud exacta en `column_overrides`, solo `n` en `type_overrides` (una longitud fija no vale para todas las
  columnas). `TypeChoice.render(..., char_length=)` y `requested_length()`.
- **L4**: el comentario DDL de `VARBINARY` sale del mapa genérico («máx 2000 bytes») aunque el límite sea 32767; no
  se cambió porque alteraría el DDL y la huella de todas esas columnas. El aviso del plan sí da el límite real.
- **L5**: alternativa `<tipo>(n) CHECK` (D-5: solo `CHECK`, sin `CREATE TYPE`), `n` = largo del valor más largo. El
  IR gana `enum_values` y `check_values` (campos opcionales: un plan de 9.1 se sigue leyendo). `SET` sin elección.
- **L5, integración**: `test_mariadb_enum_with_check_rejects_other_values` (MariaDB → PostgreSQL) escrito pero no
  ejecutado: en esta sesión no hay `UTIL_BBDD_TEST_*_URL`.
- **L4, EXTENDED**: no verificable contra el banco de Oracle (es `STANDARD`).
- **H4, entorno**: venv desechable en el scratchpad (`UV_PROJECT_ENVIRONMENT=… uv sync --frozen --all-extras` y
  `uv pip install --no-deps -e ../util_bbdd`); `pyproject.toml`, `uv.lock` y `.venv` de la web intactos (ADR-006).
  W-4–W-6 van en la rama local `wip/ola16` (sin publicar): con 9.1.1 fijada, `type_choices(oracle_max_string_size=)`
  no existe. En H6 se rebasa sobre W-3.
- **H4, hallazgo de presentación**: las `proposals` de `TYPE_CHOICE_AVAILABLE` llevan la plantilla (`VARCHAR2(n CHAR)`,
  `VARCHAR2(n CHAR) CHECK`), no la longitud de la columna. Se deja así en la librería: es lo que acepta
  `column_overrides` y lo que casa con el catálogo (W-1). La web explica `n` en la etiqueta (W-6).
- **H4, sin fallos en la librería**: W-4–W-6 no han necesitado cambios en util_bbdd; H5 puede seguir.
- **Hotfix, RCA**: en la ejecución `01MA8FB2…` (destino MariaDB remoto, sin `read_timeout` propio) la comprobación de
  huérfanos de `SURVEY_ESTADISTICARESPUEST.SURVEY_ESTADISTICAPREG_FK1` (13,2 M filas contra otra de 13,2 M) superó los
  30 s de `read_timeout` por defecto (`connection/config.py:200`) y el driver cortó. `_validate_fks_mariadb` seguía con
  la misma conexión sin `rollback()`: 18 FK más quedaron `unverified` sin comprobarse (21 `enabled`, 19 `unverified`).
  Los datos se cargaron completos (47.965.798 filas, 0 rechazadas) y las FK siguen definidas. Fuera del alcance mínimo
  (decisión del usuario): comprobar sin `read_timeout`.
- **Hotfix web**: el `Badge` de estado de «Constraints que no se reactivaron» no llevaba `NO_CLIP_BADGE` (ADR-016,
  regla 6). En jsdom `toHaveStyle({overflow: 'visible'})` pasa sin el arreglo (no hay CSS de Mantine): se comprueba el
  estilo en línea de la raíz.
- **Web, frontend**: en la ejecución completa hubo 6 *timeouts* por carga de la máquina. `runs.test.tsx` «envía los
  parámetros tipados y abre el detalle» también da *timeout* sin los cambios de la ola (previo);
  `markdown.test.tsx` ronda los 5 s con y sin W-1 (límite, no regresión).

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| Solicitud | `.ai/sessions/2026-12-19-ola16-plan-migracion-tipos/00_REQUEST.md` | emitido |
| Instantánea | `.ai/sessions/2026-12-19-ola16-plan-migracion-tipos/00_CONTEXT_SNAPSHOT.md` | emitido |
| PLAN + AUDIT_PLAN | `.ai/sessions/2026-12-19-ola16-plan-migracion-tipos/PLAN_AUDIT_PLAN.md` | aprobado (2026-12-20) |

## Directrices para Futuras IAs
- **[migrate/huella]**: `MigrationPlan.fingerprint()` es `statements_sha256()` del DDL; cambiar avisos (`code`,
  `proposals`, `message`) no cambia la huella. Los dorados de `tests/fixtures/migrate_type_maps.json` son la prueba de
  que el DDL no cambió.
- **[migrate/avisos de tipo]**: hasta 9.1.1 los avisos `TYPE` iban sin `code` salvo `TYPE_OVERRIDDEN` y
  `TYPE_CHOICE_AVAILABLE`; `test_warning_codes.py` acepta un aviso sin código si su `target_type` es un tipo SQL.
- **[migrate/catálogo]**: desde L2, `type_choices()` filtra por motor, `target_version` y `oracle_max_string_size`
  (`4000` quita `VARCHAR2(32767 CHAR)`; `32767` quita las claves por desbordamiento). `planner.py` sigue rechazando
  `VARCHAR2(32767 CHAR)` con `4000` (`MIGRATE_TYPE_OVERRIDE_NEEDS_EXTENDED`).
- **[migrate/claves por desbordamiento]**: `TIPO(>N)` en `_CATALOG` (`is_overflow_key`); `choice_for(...,
  char_length=, oracle_max_string_size=)` las elige tras la clave específica y antes del tipo base. Un test genérico que
  recorra el catálogo debe construir esas columnas con longitud > N (`test_type_overrides._plan`).
- **[migrate/claves con parámetros]**: la clave específica de una columna (`TINYINT(1)`, `RAW(16)`, `NVARCHAR(MAX)`)
  sale de `column_key(source_type, char_length=…, display_width=…)`; `MigrationWarning.source_type` no lleva esos
  parámetros. Para casar un aviso `TYPE_CHOICE_AVAILABLE` con su `TypeChoice`, comparar `proposals` con
  `(default, *alternatives)`.
- **[migrate/Oracle RAW]**: `_ORACLE_RAW_MAX` (2000) es fijo y no sigue `oracle_max_string_size`, aunque `RAW` llega a
  32767 con `MAX_STRING_SIZE=EXTENDED`. Además, `BINARY(n)` de SQL Server se emite `RAW(n)` sin comprobar el límite.
  Los dos se corrigen en L4 de la ola 16.
- **[migrate/ENUM]**: desde L5, `CanonicalColumn.enum_values` (extractor MariaDB/MySQL) y `check_values`; el `CHECK`
  lo escribe `emitters/_check.py:check_in` en PostgreSQL, SQL Server (literales `N'...'` con `NVARCHAR`) y Oracle. El
  comentario DDL del mapa de `ENUM` ya contiene la palabra «CHECK»: un test debe buscar `CHECK (`.
- **[migrate/normalize_type]**: quita los parámetros numéricos (`varchar(4)` → `VARCHAR`); para casar una plantilla
  con `{n}` hay que comparar sin quitarlos (`TypeChoice._length_match`).
- **[sesiones/ola 15]**: publicada (9.1.0 y web 3.3.0) sin cerrar la trazabilidad; la sesión de la web no tiene
  `TRACEABILITY.md`. Z-1 y Z-2 de la ola 16 la cierran.
- **[dump/MariaDB FK]**: `validate_fks_after` usa una conexión para todas las FK; tras un `SQLAlchemyError` hay que
  hacer `rollback()` (`_rollback_quietly`) o, si la conexión se invalidó, todo lo siguiente falla en cadena. La consulta
  `NOT EXISTS … LIMIT 1` no devuelve nada hasta recorrer la tabla hija: con millones de filas supera el `read_timeout`
  de 30 s por defecto de MariaDB/MySQL.
- **[web/tests de Badge]**: para probar `NO_CLIP_BADGE` en jsdom, mirar el atributo `style` de `.mantine-Badge-root`
  (`max-width: none`), no `toHaveStyle`.
- **[web/errores]**: la web traduce los códigos de error de `MigrationPlanner` en
  `util_bbdd_web/backend/app/jobs/operations/migrate.py`; mirar allí antes de proponer traducir uno.

## Veredicto final
Veredicto: GO, publicado.

- H5: util_bbdd 9.2.0 (PR #46, merge `6572928c`, tag `v9.2.0`, release *Latest* con wheel, `.sha256` y ZIP de docs;
  checksum del wheel descargado OK).
- H6: web W-3 `87b2cf6` (hash de `uv.lock` = `.sha256`), W-4 `eb59157`, W-5 `85307d3`, W-6 `31efa70`, W-7 `e754448`.
  Backend 1098 passed, 111 skipped; frontend 359 + 13 *timeouts* por carga que pasan al repetirlos; `zensical build
  --strict` limpio; CI de `develop` en verde (backend, frontend, docs, audit, image, e2e).
- H7: web 3.4.0 (`c10f0f6`, tag `v3.4.0`, release). Desplegada en el servidor local (puerto 8081): `/api/health` da
  3.4.0 y util_bbdd 9.2.0; copia previa `ubw-backup-20261220T101205Z`.
- Ejecución de volcado `01MA9618P32211HDB02H0NWH1J` (web 3.3.1, util_bbdd 9.1.1, con más `read_timeout`): 40 de 40
  constraints activas; confirma la causa del hotfix.

Pendientes: ninguno. La integración de L5 (PostgreSQL, SQL Server y Oracle) y el caso `EXTENDED` de L4 se ejecutaron el
2026-12-20 en la sesión `2026-12-20-ola16-pendientes` (I-1 `5edb6ff0`, I-2 `60c27aba`; 9 passed).
