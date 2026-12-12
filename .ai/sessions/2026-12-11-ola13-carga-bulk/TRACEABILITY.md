# TRACEABILITY

## Session metadata
- id: 2026-12-11-ola13-carga-bulk
- fecha: 2026-12-11
- rama: `feat/ola13-carga-bulk` (desde `develop` `1aec3631`, util_bbdd 7.1.0)
- skill: new_feature (+ protocolo de medición de performance_audit_bulk)
- fase: PLAN + AUDIT_PLAN (GO_CONDICIONAL) → aprobado con las recomendadas (D1–D10) → IMPLEMENT → AUDIT_CODE → VERSION
- estado: CLOSED (commits locales; sin push ni PR)

## Prompt issued
Entrega B de util_bbdd_web: ola 13 (util_bbdd 7.2.0), huecos de rendimiento de la carga bulk G71–G76. Ver
[00_REQUEST.md](00_REQUEST.md). → «Sí, las recomendadas» (D1–D10).

## Context supplied
- util_bbdd: `CLAUDE.md`, `.github/SHARED_INSTRUCTIONS.md`, `.github/prompts/new_feature.prompt.md`,
  `.github/agents/plan-architect.agent.md`, `.claude/commands/{new-feature,performance-audit-bulk}.md`
- util_bbdd 7.1.0: `bulk/{crud,preview,options}.py`, `bulk/_execution/{maintenance,staging_update,insert_strategies,
  delete_strategies,batch,executors}.py`, `bulk/_support/rejects.py`, `metadata/facts.py`, `scripts/bench_bulk.py`,
  `scripts/bench_index_modes.py`, `docker-compose.bench.yml`
- util_bbdd_web (solo lectura): `docs/plan/UTIL_BBDD_GAPS.md` (G71–G76), `docs/plan/UTIL_BBDD_GAPS_PLAN.md` (Grupo 13),
  `.ai/sessions/2026-12-11-rendimiento-carga/{PLAN,TRACEABILITY}.md`, `backend/app/integrations/util_bbdd/bulk.py`
  (import de `count_matches`)

## AI output summary
- [PLAN_AUDIT_PLAN.md](PLAN_AUDIT_PLAN.md): code reality check de G71–G76, F0 (banco extendido + A/B frente a
  `v7.1.0`), historias U-13.1 a U-13.6 con cambios, API, tests y medición; todo MINOR (7.2.0). Veredicto
  **GO_CONDICIONAL**, aprobado con las recomendadas (D1–D10).
- F0 (`f9243ba8`): `scripts/bench_bulk.py` con `--ops count`, `--pk composite`, `--secondary-indexes`, `--chunks`,
  `--disable-indexes`, `--identity`; A/B alternado frente a un worktree en `v7.1.0` (`build/logs/ola13/bench_ab.sh`,
  `ab_summary.py`; puerta ≥ 15 %, G73 ≥ 5 %, 3 rondas, p75 nuevo < p25 de la referencia).
- U-13.1 (`7265ea07`, G73): `bulk/_execution/match_count.py`. A/B 1M claves: PK simple PostgreSQL −68 %, SQL Server
  −62 % (pyodbc) / −90 % (pymssql, 200 000); PK compuesta −80 % a −92 % (PostgreSQL, MySQL, MariaDB con los dos
  drivers, SQLite), −99,7 % SQL Server pyodbc (1 840 s → 5,1 s), −94,5 % pymssql. Oracle sin cambio (sale de la vía
  de filas, ver directrices). Dos regresiones corregidas antes del commit (normalización global, Oracle).
- U-13.2 (`7ebb3a8d`, G72): `BulkPreview.update_strategy`, `resolve_update_strategy`, `facts.temp_tables_privilege`.
- U-13.3 (`b75b499f`, G71): `bulk_insert_from_chunks(disable_indexes=...)` + `last_maintenance_result`. A/B 1M,
  bloques de 50 000, 2 índices: Oracle −85 %, PostgreSQL −25 %, SQL Server −21 %; MySQL/MariaDB/SQLite sin cambio
  (en la carga atómica de InnoDB no se desactivan; confirmado con A/B sin/con dentro de 7.2.0-dev y 5 rondas en
  MySQL). Con `commit_every_n_chunks=20` (DROP/ADD INDEX): MySQL −19 %, MariaDB sin ganancia clara.
- U-13.5 (`89ffa2df`, G75): COPY con `override_identity`. A/B 1M `GENERATED ALWAYS`: −81 % (`_from_df`), −80 %
  (`_from_chunks`).
- `c75b13b3`: el helper `_index_state` de U-13.3 ocultaba otro homónimo de `test_bulk_engines.py` (3 tests `"all"`
  fallaban en SQL Server); renombrado.
- Spikes G0 (200 000 filas, 2 índices): G76 SQL Server — OPENJSON pyodbc 5,8 → 4,1 s, pymssql 163,1 → 4,8 s; `#tmp`
  más lento que la vía actual (6,5 s y 262,8 s). G74 Oracle — `JSON_TABLE` (UPDATE 18,2 s, DELETE 17,4 s) y tabla
  temporal privada (17,0 s) no mejoran la vía actual (11,1 s y 15,6 s): **U-13.4 no se implementa**.
- `ec918921`: `--commit-every` en el banco.
- U-13.6 (`cdae8875`, G76): `bulk/_execution/mssql_update.py` (`MSSQLOpenJsonUpdateStrategy`), SQL Server en
  `STAGING_UPDATE_DIALECTS`, `TEMP_TABLE_UPDATE_DIALECTS` para el planificador paralelo, código
  `BULK_UPDATE_OPENJSON_UNAVAILABLE`. A/B: pymssql 200 000 filas −95 % a −96 %; pyodbc 1M −27 % a −36 % (PK simple y
  compuesta, 0 y 2 índices). 25 tests unitarios y 12 de integración (pymssql y pyodbc).
- `d1c1b69f`: medidas de U-13.3 y U-13.5 en el CHANGELOG y `BULK_CHUNKS_DISABLE_INDEXES_ALL` en
  `docs/api/error_codes.md` (lo detectó la suite completa).
- Validación de cierre: ruff y `ruff format` limpios (`src`, `tests`), mypy sin errores (384 ficheros),
  `zensical build --strict` limpio, integración de bulk en los motores del banco; suite completa 7727 passed,
  682 skipped, 1 failed (página de códigos de error, regenerada en `d1c1b69f`).

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| REQUEST | `.ai/sessions/2026-12-11-ola13-carga-bulk/00_REQUEST.md` | emitido |
| PLAN + AUDIT_PLAN | `.ai/sessions/2026-12-11-ola13-carga-bulk/PLAN_AUDIT_PLAN.md` | aprobado (D1–D10) |
| Banco y A/B | `scripts/bench_bulk.py`; `build/logs/ola13/` (git-ignored: scripts A/B, `AB_SUMMARY.md` por caso, spikes) | completado |
| IMPLEMENT | `bulk/_execution/{match_count,mssql_update}.py`, `bulk/{crud,preview,_models,options}.py`, `metadata/facts.py` | completado |
| VERSION | `pyproject.toml` 7.2.0, `CHANGELOG.md`, README y docs | completado |

## Directrices para Futuras IAs
- **[bulk/recuento]**: el `(a, b) IN ((…), …)` de filas es 5–10× más rápido que `OR` de `AND` en MySQL, MariaDB y
  SQLite, pero ~46× más lento en Oracle 23 (10 000 claves sobre 200 000 filas: 17,8 s frente a 0,38 s); por eso
  `ROW_IN_DIALECTS` no incluye Oracle.
- **[bulk/recuento]**: normalizar cada clave (numpy → Python, filtrar `None`) cuesta ~0,5 s por millón; solo se hace por
  bloque en las vías rápidas o si el bloque trae escalares de numpy (`_has_numpy` mira la primera clave).
- **[bulk/índices]**: InnoDB no tiene «desactivar índice»; en la carga atómica `TableMaintenance` lo omite (DROP INDEX
  hace commit implícito) y la opción no cambia nada. Con `commit_every_n_chunks` sí hay DROP/ADD; medido: no compensa
  en MariaDB y −19 % en MySQL (con mucha dispersión).
- **[bulk/SQL Server]**: OPENJSON gana a `#tmp` para el UPDATE porque la carga de la temporal cuesta lo que el propio
  UPDATE. Para un resultado idéntico al `executemany`: un único tipo de Python por columna; `DATETIME` heredado solo
  como columna a actualizar, leído como `DATETIME2(7)` y **truncado a milisegundos** (pymssql y pyodbc truncan así el
  parámetro de una columna `DATETIME`, medido); con pymssql los `Decimal` llegan como `_PlainDecimal` (PD-13).
- **[bulk/SQL Server]**: el `executemany` de pymssql trunca `DATETIME2` a milisegundos; OPENJSON conserva los
  microsegundos (cambio de comportamiento documentado en 7.2.0).
- **[bulk/paralelo]**: la regla paralela del UPDATE de SQL Server se midió fila a fila; el planificador usa
  `TEMP_TABLE_UPDATE_DIALECTS` para que `update_via_staging=False` no fuerce un hilo en SQL Server. UPDATE paralelo con
  OPENJSON: sin medir.
- **[Oracle]**: `JSON_TABLE` necesita el JSON como LOB temporal (`raw.createlob(DB_TYPE_CLOB, ...)`);
  `setinputsizes(DB_TYPE_CLOB)` da ORA-01460 y `DB_TYPE_JSON` solo vale en 21c+. Crear una tabla temporal privada no
  confirma la transacción (verificado).
- **[PostgreSQL]**: `COPY FROM` escribe en una identity `GENERATED ALWAYS` sin `OVERRIDING` (verificado en 17); el
  INSERT sin `OVERRIDING` falla.
- **[banco]**: los spikes no deben usar la tabla del banco (`zz_util_bbdd_bench`): un DROP choca con un A/B en marcha
  (ORA-00054). Usar tabla e índices propios. No lanzar spikes, tests de integración ni suites pesadas durante un A/B.
- **[tests]**: los helpers de `tests/integration/test_bulk_engines.py` comparten espacio de nombres en un fichero de
  ~1 900 líneas; antes de añadir uno, buscar el nombre (`_index_state` se pisó en esta sesión).

## Veredicto final
Veredicto: **GO** (U-13.1, U-13.2, U-13.3, U-13.5 y U-13.6 dentro; U-13.4 descartada por medición).
Pendientes al cierre:
- Push, PR a `develop` y tag `v7.2.0`: a petición.
- Oracle: el recuento con PK simple sigue en ~77 s por millón de claves (G73 sin mejora en Oracle).
- UPDATE paralelo de SQL Server con OPENJSON: sin medir (la regla sigue siendo la medida fila a fila).
- Limpieza: worktree `../util_bbdd_v710` y contenedores del banco (sin `-v`).
