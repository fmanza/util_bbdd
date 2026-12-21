# TRAZABILIDAD

## Metadatos de la sesión
- id: 2026-12-21-oracle11-bulk
- fecha: 2026-12-21
- rama: develop
- skill: fix (flujo PLAN → AUDIT_PLAN → IMPLEMENT → AUDIT_CODE → VERSION; commits `fix(metadata)`, `fix(bulk)`, `test(bulk)`)
- fase: PLAN + AUDIT_PLAN + IMPLEMENT + AUDIT_CODE + VERSION (sin release propia; va en 9.3.0)

## Solicitud recibida
«Sí, súbelo y sigue con los fallos de bulk en Oracle 11»; aprobación: «Sí, apruebo con tus recomendaciones e
implementa los fallos de Oracle 11» (detalle en `00_REQUEST.md`).

## Contexto aportado
- Los 7 fallos de `bulk` en Oracle 11 pendientes de la ola 16 (`../2026-12-20-ola16-pendientes/`).
- Contenedor Oracle 11 con Instant Client 19c (`../2026-12-20-p09-oracle-tuplas/scripts/oracle11/run.sh`).

## Resumen de lo ejecutado por la IA
- Sondas contra Oracle 11 (`scripts/`): cuatro causas (C-1 a C-4).
- PLAN + AUDIT_PLAN (`63190de1`), D-1 a D-5 aprobados con la opción a.
- IMPLEMENT: `3a37ccce` (C-2), `361eb678` (C-1), `cb8ea681` (C-3 y C-4).
- Verificado:
  - Oracle 11: de 7 failed a 0 failed (65 passed, 29 skipped);
  - Oracle 23: 137 passed;
  - suite completa: 10104 passed.

  Detalle en `NOTAS.md`.

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| PLAN + AUDIT_PLAN | `.ai/sessions/2026-12-21-oracle11-bulk/PLAN_AUDIT_PLAN.md` | aprobado |
| Sondas | `.ai/sessions/2026-12-21-oracle11-bulk/scripts/` | usadas |
| Notas y AUDIT_CODE | `.ai/sessions/2026-12-21-oracle11-bulk/NOTAS.md` | completado |
| `INDEX_OWNER` | `src/util_bbdd/metadata/oracle/indexes.py`, `src/util_bbdd/metadata/oracle/catalog.py` | completado |
| `ORA-03106` | `src/util_bbdd/bulk/_support/oracle_batch_errors.py`, `src/util_bbdd/bulk/_support/rejects.py` | completado |
| Pruebas | `tests/unit/metadata/test_oracle_index_owner.py`, `tests/integration/test_oracle_index_owner_e2e.py`, `tests/unit/bulk/test_on_error_isolate.py`, `tests/integration/test_bulk_engines.py` | completado |

## Directrices para Futuras IAs
- **[metadata/oracle]**: en Oracle 11, `ALL_CONSTRAINTS.INDEX_OWNER` viene a NULL. Toda consulta que case un índice
  con su constraint por propietario debe usar `NVL(index_owner, owner)`. Las dos que lo hacían están en
  `metadata/oracle/indexes.py` y en `Kind.INDEXES` de `metadata/oracle/catalog.py`.
- **[bulk/oracle]**: `batcherrors` no es fiable en Oracle 11.2 con columnas LOB: tras la primera fila errónea,
  devuelve `ORA-03106` también para las buenas. `oracle_batch_errors.unreliable()` lo detecta y `rejects` biseca.
  Si aparece otro código con el mismo efecto, añádelo allí.
- **[pruebas/oracle11]**: la imagen XE slim de Oracle 11 del banco no trae los XSL de `DBMS_METADATA`
  (`ORA-39212`); las pruebas que necesitan `GET_DDL` se omiten con `_skip_without_get_ddl`. Las de identidad, con
  `_skip_identity_before_oracle_12`. No es un fallo de la librería.
- **[pruebas/oracle11]**: ejecuta con `bash .ai/sessions/2026-12-20-p09-oracle-tuplas/scripts/oracle11/run.sh
  <args de pytest>`; las sondas, con `bash .ai/sessions/2026-12-20-fix-oracle11-clob/scripts/o11.sh <script>`.

## Veredicto final
Veredicto: GO (sin release propia; va en 9.3.0)
Pendientes al cierre:
- De la ola 16: B-6 y B-7 de la web; la release 9.3.0.
- R-5: retirar v1 en la versión siguiente a 9.3.0.
