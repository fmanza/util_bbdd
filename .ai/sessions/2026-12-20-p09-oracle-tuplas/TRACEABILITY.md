# TRAZABILIDAD

## Metadatos de la sesión

- id: 2026-12-20-p09-oracle-tuplas
- fecha: 2026-12-20
- rama: develop (base `f379d25e`)
- skill: perf (B-3 de la ola 16, P-09)
- fase: spike + PLAN + AUDIT_PLAN + IMPLEMENT + AUDIT_CODE; sin VERSION (va en la versión única, 9.3.0, D-1 = a)

## Solicitud recibida

1. (2026-12-20) «Seguimos con lo pendiente y subiremos tod a una versión»
2. (2026-12-20) «sigue con B-3 cuando acabe el A/B»
3. (2026-12-20) «Sí, apruebo con tus recomendaciones e implementa B-3» (D-1 = a: opción pública → 9.3.0)
4. (2026-12-20) «Sí, súbelo todo y sigue con H-2»

## Contexto aportado

- `NOTAS.md` (spike, fidelidad, A/B del prototipo y de `src/`) y `PLAN_AUDIT_PLAN.md`.

## Resumen de lo ejecutado por la IA

- P1: `OracleTuplesInsertStrategy` en `src/util_bbdd/bulk/_execution/insert_strategies.py` (bloques por columnas y
  registros; lista segura de tipos; `bind_processor` y `setinputsizes` como SQLAlchemy; `batcherrors` con colector).
- P2: `InsertStrategyResolver(oracle_tuples=True)`: `oracle` con `oracledb` (también `oracle://` sin driver).
- P3: `ExecutionOptions.insert_via_tuples_oracle: bool = True`, pasado al resolver en `crud.py`.
- Riesgo del AUDIT_PLAN (`on_error="isolate"`), resuelto: `oracle_batch_errors.active_sink()`,
  `Isolator.run_columns(..., batch_errors=)` y el ejecutor lo pasa según `supports_batch_errors` de la estrategia.
- P4: `tests/unit/bulk/test_oracle_tuples_insert.py` (18 tests). Ajustados 2 tests que daban por hecho
  `oracle+oracledb` → `DefaultInsertStrategy` (ahora con `cx_oracle`).
- P5: `tests/integration/test_bulk_oracle_tuples_e2e.py` (3 tests): tabla ancha idéntica valor a valor y tipo a tipo,
  `CLOB` por la vía anterior, aislamiento de ORA-00001 y ORA-12899 en un envío.
- P6: CHANGELOG `[Unreleased]` («Added» y «Performance»), `docs/api/bulk_crud.md` (opción y defaults),
  `docs/guides/benchmarks.md` (estrategias por motor). `performance_readiness_guide.md` no cita estrategias: sin cambio.
- P7: `ruff` limpio; `mypy` sin errores (402 ficheros); `pytest` completo 8515 passed, 789 skipped
  (`build/logs/p09_pytest.txt`); `zensical build --strict` sin incidencias; integración contra el banco
  (`-k "oracle or bulk or dump"`) 656 passed, 1 failed, 1 error (`build/logs/p09_integracion.txt`), ninguno de B-3:
  el error es el Oracle EXTENDED (contenedor parado) y el fallo, `test_metadata_matches_golden[oracle]`, falla igual
  sin los cambios (dorado `oracle.json` sin `check_values`, campo de la IR desde 9.2.0). A/B con el código real:
  −23 % (`NOTAS.md` § 5).
- Oracle 11.2 (2026-12-20, «Monta el contenedor Linux con Instant Client 19c»): contenedor de pruebas
  `scripts/oracle11/` (Python 3.15, Instant Client 19.33 basiclite, SHA-256 `b431fa63…e203`, mismas versiones que el
  venv; repo montado en solo lectura; usuario SYSTEM de `util_bbdd_bench_oracle11`). `test_bulk_oracle_tuples_e2e.py`
  en modo thick: 2 passed (tabla ancha idéntica; aislamiento con `batcherrors`), 1 failed **previo a B-3**: la tabla con
  `CLOB` falla al cargar la referencia (`insert_via_tuples_oracle=False`, `executemany` de SQLAlchemy) con ORA-24816
  («Expanded non LONG bind data supplied after actual LONG or LOB column»): en Oracle 11 un CLOB de más de 4000
  caracteres seguido de otra columna no se inserta. B-3 no envía tablas con LOB por la vía nueva.

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| Spike | `NOTAS.md`, `scripts/p09_strategy.py`, `scripts/bench_p09.py`, `scripts/fidelity*_p09.py`, `scripts/ab.sh`, `results/v1`, `results/v2` | completado |
| PLAN + AUDIT_PLAN | `PLAN_AUDIT_PLAN.md` | aprobado (D-1 = a) |
| Código | `src/util_bbdd/bulk/_execution/insert_strategies.py`, `executors.py`, `_support/rejects.py`, `_support/oracle_batch_errors.py`, `options.py`, `crud.py` | completado |
| Tests | `tests/unit/bulk/test_oracle_tuples_insert.py`, `tests/integration/test_bulk_oracle_tuples_e2e.py` | completado |
| Docs | `CHANGELOG.md`, `docs/api/bulk_crud.md`, `docs/guides/benchmarks.md` | completado |
| Contenedor Oracle 11 | `scripts/oracle11/` (`Dockerfile`, `run_thick.py`, `run.sh`) | completado |
| A/B con `src/` | `scripts/bench_src.py`, `scripts/ab_src.sh`, `results/src/` | completado |

## Pendientes que deja la sesión

- **Hallazgo nuevo (previo)**: INSERT en Oracle 11 de una tabla con `CLOB` > 4000 caracteres seguido de otras columnas → ORA-24816 (`executemany` de SQLAlchemy). **Resuelto** en `../2026-12-20-fix-oracle11-clob/`.
- Dorado `tests/fixtures/metadata_golden/oracle.json` desactualizado desde 9.2.0 (previo; arreglo aparte, `test:`).

## Directrices para Futuras IAs

- **[bulk/Oracle]**: el INSERT de Oracle con oracledb va por `OracleTuplesInsertStrategy`; la lista segura de tipos
  está en `_SAFE_TYPES`/`_UNSAFE_TYPES`. `BINARY_DOUBLE` es `Float`, que en SQLAlchemy 2.1 no hereda de `Numeric`.
- **[bulk/isolate]**: toda estrategia que escriba por el cursor del driver en Oracle debe leer
  `oracle_batch_errors.active_sink()` y declarar `supports_batch_errors`; si no, el listener de SQLAlchemy no la ve y
  `run_columns` aísla por bisección (sin ORA-12899 ni ORA-01400).
- **[banco/prototipos]**: mide la variante otra vez con el código de `src/` antes de publicar cifras: el prototipo dio
  −30 % y el código real −23 % en otra tanda.

## Veredicto final

Veredicto: GO. INSERT de Oracle −23 % con los mismos datos, verificado con unitarios, suite completa, integración
contra Oracle 23 (fidelidad y aislamiento) y A/B. Queda en `[Unreleased]` para la versión única 9.3.0.
