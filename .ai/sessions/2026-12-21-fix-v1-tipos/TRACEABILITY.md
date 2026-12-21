# TRAZABILIDAD

## Metadatos de la sesión
- id: 2026-12-21-fix-v1-tipos
- fecha: 2026-12-21
- rama: develop
- skill: fix (flujo PLAN → AUDIT_PLAN → IMPLEMENT → AUDIT_CODE → VERSION; commits `fix(migrate)`)
- fase: PLAN + AUDIT_PLAN + IMPLEMENT + AUDIT_CODE + VERSION (sin release propia; va en 9.3.0)

## Solicitud recibida
«Sí, súbelo y sigue con el fix, PLAN y AUDIT_PLAN»; aprobación: «Sí, apruebo con tus recomendaciones e implementa el
fix» (detalle en `00_REQUEST.md`).

## Contexto aportado
- `../2026-12-21-r3-type-writers/TRACEABILITY.md` (incoherencias de v1 que v2 reproduce, D-5 de R-3).
- D-3 de la ola 16: cada contradicción, su `fix:` con CHANGELOG.

## Resumen de lo ejecutado por la IA
- Sondas en el banco antes del PLAN (`scripts/`):
  - `REAL` no llega del catálogo;
  - una columna con `CHARACTER SET` explícito sin `COLLATE` pierde la collation de la tabla. Es un fallo nuevo, F-1.
- PLAN + AUDIT_PLAN con F-1 a F-4 y D-1 a D-5; aprobado con las recomendaciones.
- F-1 (`69cd1120`): `CHARACTER SET` solo si el charset de la columna no es el de la tabla (Oracle → MariaDB/MySQL),
  en v1 y v2.
- F-2 (`a2e937f0`): `TINYBLOB` → `RAW(255)` en Oracle.
- F-3 (`d0b98a5d`): `REAL` de 8 bytes de Oracle y MariaDB/MySQL a un tipo de 8 bytes en todos los destinos.
- F-4 (`47fb3572`): `BIT VARYING` de PostgreSQL de más de 65 532 bytes → `LONGBLOB` hacia MariaDB/MySQL.
- Cada commit lleva v1 y v2 juntos, las fixtures regeneradas y revisadas por caso, el CHANGELOG y la guía de
  migración DDL. Tiene pruebas unitarias (`test_fix_v1_tipos.py`) y de integración que fallan con el código
  anterior (F-1, F-4) o comprueban los valores (F-2). Detalle en `NOTAS.md`.
- Suite completa sin URLs de banco: 9144 passed, 843 skipped (`build/logs/fix_v1_tipos_pytest.txt`); banco de tipos
  en v1 y v2: 82 passed cada uno.

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| PLAN + AUDIT_PLAN | `.ai/sessions/2026-12-21-fix-v1-tipos/PLAN_AUDIT_PLAN.md` | aprobado |
| Notas | `.ai/sessions/2026-12-21-fix-v1-tipos/NOTAS.md` | completado |
| Sondas del banco | `.ai/sessions/2026-12-21-fix-v1-tipos/scripts/sonda_{collation,real}.py` | usadas |
| Correcciones | `src/util_bbdd/migrate/{transformers,_compat,_types/writers}/` | completado |
| Pruebas | `tests/unit/migrate/test_fix_v1_tipos.py`, `tests/integration/test_migrate_types_e2e.py`, `tests/integration/test_dump_type_fidelity.py` | completado |

## Directrices para Futuras IAs
- **[migrate/MariaDB]**: no escribas `CHARACTER SET x` en el tipo de una columna si `x` es el charset de la tabla.
  Sin `COLLATE`, toma la collation por defecto del servidor (`utf8mb4_uca1400_ai_ci` en MariaDB 11,
  `utf8mb4_0900_ai_ci` en MySQL 8) y no la del planificador. La regla está en
  `OracleToMariaDBTransformer._charset_clause` (v1) y en `writers/mariadb._text` (v2).
- **[migrate/catálogos]**: el catálogo no devuelve `REAL` (MariaDB/MySQL dan `double`; Oracle, `FLOAT` con
  precisión 63) ni `INTEGER`/`INT`/`SMALLINT` de Oracle (da `NUMBER`). Las reglas por esos nombres solo actúan con IR
  construido a mano: un cambio en ellas no mueve la puerta.
- **[migrate/fixtures]**: para revisar un cambio en `tests/fixtures/migrate_gate/probes.json`, compara por caso
  (`cases` → `ref` → `results`), no con el diff de git: el `ref` es un hash del resultado y un cambio reordena bloques.
  `migrate_type_maps.json` se regenera desde `_current()` de `test_type_maps_reference.py` con `indent=1` y
  `sort_keys=True`.
- **[migrate/correcciones]**: una corrección de tipos cambia en el mismo commit el transformer o el mapa de v1, el
  escritor y `_messages_*` de v2, y regenera las fixtures en v1 (`UTIL_BBDD_UPDATE_GATE=1`; el dorado de IR,
  `UTIL_BBDD_UPDATE_GOLDEN=1` contra el banco). La puerta en v2 contra las fixtures nuevas confirma que los dos caminos
  siguen iguales.

## Veredicto final
Veredicto: GO (F-1 a F-4 completados; sin release propia, van en 9.3.0)
Pendientes al cierre:
- D-5: `BIT(n > 1)` de MariaDB y PostgreSQL → `BIT` de SQL Server pierde los bits (hoy con aviso `WARNING`). Necesita
  convertir los valores en el volcado; sesión propia.
- R-4: v2 por defecto.
- Del plan de la ola 16, sin cambios: el límite por fila de MariaDB/MySQL, B-6 y B-7 de la web, los 7 fallos de
  `bulk` en Oracle 11 y la release 9.3.0.
