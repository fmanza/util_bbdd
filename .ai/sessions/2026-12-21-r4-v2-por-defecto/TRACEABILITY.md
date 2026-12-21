# TRAZABILIDAD

## Metadatos de la sesión
- id: 2026-12-21-r4-v2-por-defecto
- fecha: 2026-12-21
- rama: develop
- skill: refactor (flujo PLAN → AUDIT_PLAN → IMPLEMENT → AUDIT_CODE → VERSION; commit `refactor(migrate)`)
- fase: PLAN + AUDIT_PLAN + IMPLEMENT + AUDIT_CODE + VERSION (sin release propia; va en 9.3.0)

## Solicitud recibida
«Sí, súbelo y sigue con R-4, PLAN y AUDIT_PLAN»; aprobación: «Sí, apruebo con tus recomendaciones e implementa R-4»
(detalle en `00_REQUEST.md`).

## Contexto aportado
- `../2026-12-20-ola16-pendientes/PLAN_AUDIT_PLAN.md` § 3 (etapas R-0 a R-5 y la puerta de R-3 y R-4).
- `../2026-12-21-r3-type-writers/TRACEABILITY.md` (interruptor privado, v2 en los cinco destinos).
- `../2026-12-21-fix-v1-tipos/TRACEABILITY.md` (incoherencias de v1 corregidas antes de R-4).

## Resumen de lo ejecutado por la IA
- PLAN + AUDIT_PLAN (`2be8f4a3`), con D-1 a D-7. Antes de aprobarlo se ejecutaron con v2 y v1 las pruebas de vistas y
  de filtro de tablas contra el banco (51 passed cada una).
- IMPLEMENT (`2f8e370d`):
  - v2 por defecto y `UTIL_BBDD_TYPE_ENGINE=v1` como respaldo temporal;
  - aviso `WARNING` con v1;
  - `MIGRATE_TYPE_ENGINE_INVALID`;
  - la puerta se regenera con v2;
  - guía, troubleshooting, códigos de error, CHANGELOG (`Changed` y `Deprecated`) y `.ai/architecture.md`.
- Verificado:
  - suite completa: 9147 passed;
  - banco de `migrate` y fidelidad de volcado: 133 passed con v2 y con v1;
  - regenerar la puerta con v2 no cambia ninguna fixture;
  - zensical en modo estricto, sin incidencias.

  Detalle en `NOTAS.md`.

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| PLAN + AUDIT_PLAN | `.ai/sessions/2026-12-21-r4-v2-por-defecto/PLAN_AUDIT_PLAN.md` | aprobado |
| Notas y AUDIT_CODE | `.ai/sessions/2026-12-21-r4-v2-por-defecto/NOTAS.md` | completado |
| Interruptor | `src/util_bbdd/migrate/_types/engine.py`, `src/util_bbdd/migrate/planner.py` | completado |
| Puerta | `tests/unit/migrate/_gate.py`, `tests/unit/migrate/conftest.py`, `tests/unit/migrate/types/test_engine.py` | completado |
| Documentación | `docs/guides/ddl_migration_guide.md` § 5.1, `docs/guides/troubleshooting.md`, `docs/api/error_codes.md`, `CHANGELOG.md` | completado |

## Directrices para Futuras IAs
- **[migrate/motor de tipos]**: desde R-4, `MigrationPlanner` decide los tipos con v2 (`_types/readers` →
  `CanonicalType` → `_types/writers`). v1 (`_compat/type_map_*` y `_transform_column` de cada transformer) solo se usa
  con `UTIL_BBDD_TYPE_ENGINE=v1`, entre MariaDB y MySQL, y cuando se usa un transformer directamente, sin planificador
  (tests de transformers).
- **[migrate/puerta]**: `UTIL_BBDD_UPDATE_GATE=1` regenera las fixtures solo con v2 (el valor por defecto). v1 se
  compara contra ellas. Hasta R-5, una corrección de tipos cambia v1 y v2 en el mismo commit (D-2).
- **[migrate/R-5]**: retirar v1 implica:
  - quitar `ENV_VAR`, `type_engine()` y el aviso del planificador;
  - quitar `_transform_column` y los mapas `type_map_*` (salvo lo que usen MariaDB ↔ MySQL y `type_choices`);
  - quitar el parámetro `v1` de la fixture `type_engine`;
  - quitar § 5.1 de la guía, la fila de troubleshooting y el código `MIGRATE_TYPE_ENGINE_INVALID`. Esto último exige
    regenerar `docs/api/error_codes.md`.
  Antes, comprueba qué partes de `_compat` usa `type_choices`: es catálogo y no pasa por el motor.
- **[planner/logging]**: `MigrationPlanner` tiene `self.logger` (`util_bbdd.migrate.planner`) desde R-4. Hasta entonces
  no registraba nada.

## Veredicto final
Veredicto: GO (R-4 completado; sin release propia, va en 9.3.0)
Pendientes al cierre:
- ~~D-7: ejecutar `tests/integration/test_migrate_oracle_extended_e2e.py` (Oracle `EXTENDED`) antes de publicar 9.3.0.~~
  **Hecho (2026-12-21, tras D-6)**: 1 passed con v2 y con v1 contra Oracle 23.26.4 Free con `MAX_STRING_SIZE=EXTENDED`
  (`build/logs/oracle_extended_v{1,2}.txt`). El contenedor `util_bbdd_bench_oracle_ext` no hubo que recrearlo: estaba
  parado. El primer `docker start` falló con `ORA-00445` (TMON no arrancó en 120 s: VM de Docker de 8 GB con swap en
  uso) y el segundo arrancó en 40 s.
- R-5: retirar v1 en la versión siguiente a 9.3.0, en una sesión propia.
- D-5 de la sesión de correcciones: `BIT(n > 1)` → `BIT` de SQL Server (conversión de valores en el volcado).
- De la ola 16, sin cambios:
  - el límite por fila de MariaDB/MySQL;
  - B-6 y B-7 de la web;
  - los 7 fallos de `bulk` en Oracle 11;
  - la release 9.3.0, con el pie de figura de `docs/architecture.md`.
