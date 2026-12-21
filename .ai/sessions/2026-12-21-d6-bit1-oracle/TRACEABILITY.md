# TRAZABILIDAD

## Metadatos de la sesión
- id: 2026-12-21-d6-bit1-oracle
- fecha: 2026-12-21
- rama: develop
- skill: new-feature (flujo PLAN → AUDIT_PLAN → IMPLEMENT → AUDIT_CODE → VERSION; commit `feat(migrate)`)
- fase: PLAN + AUDIT_PLAN + IMPLEMENT + AUDIT_CODE + VERSION (sin release propia; va en 9.3.0)

## Solicitud recibida
«Sí, súbelo y sigue con D-6, PLAN y AUDIT_PLAN»; aprobación: «Sí, apruebo con tus recomendaciones e implementa D-6»
(detalle en `00_REQUEST.md`).

## Contexto aportado
- D-6 pendiente de `../2026-12-21-d5-cadenas-de-bits/TRACEABILITY.md`: `BIT(1)` hacia Oracle da `NUMBER(1,0)` desde
  MariaDB/MySQL y `CHAR(1)` desde PostgreSQL.
- `../2026-12-21-r4-v2-por-defecto/TRACEABILITY.md`: v2 por defecto; v1 = v2 estricto hasta R-5.

## Resumen de lo ejecutado por la IA
- Sonda (4 casos `d6-` en `../2026-12-21-d5-cadenas-de-bits/scripts/sonda_bits.py`): las alternativas ya se vuelcan
  bien con D-5. No hace falta tocar `dump/`.
- PLAN + AUDIT_PLAN (`6cf5341e`), D-1 a D-4 aprobados con la opción a.
- IMPLEMENT (`02e330df`):
  - elección `BIT(1)` en `mariadb/mysql → oracle` y `postgresql → oracle`;
  - `column_key(precision=)`;
  - puerta regenerada con v2;
  - 12 pruebas unitarias y 5 casos de fidelidad;
  - guía de migración DDL y CHANGELOG.
- Verificado:
  - suite completa: 9201 passed;
  - banco: 149 passed con v2 y con v1;
  - zensical en modo estricto, sin incidencias.

  Detalle en `NOTAS.md`.

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| PLAN + AUDIT_PLAN | `.ai/sessions/2026-12-21-d6-bit1-oracle/PLAN_AUDIT_PLAN.md` | aprobado |
| Notas y AUDIT_CODE | `.ai/sessions/2026-12-21-d6-bit1-oracle/NOTAS.md` | completado |
| Catálogo de elecciones | `src/util_bbdd/migrate/_compat/type_choices.py` | completado |
| Llamadas a `column_key` | `src/util_bbdd/migrate/planner.py`, `src/util_bbdd/migrate/_column_overrides.py` | completado |
| Pruebas | `tests/unit/migrate/test_bit1_choices_oracle.py`, `tests/unit/migrate/test_type_overrides.py`, `tests/integration/test_dump_type_fidelity.py` | completado |
| Puerta | `tests/fixtures/migrate_gate/{probes,type_choices}.json` | regenerada |

## Directrices para Futuras IAs
- **[migrate/type_choices]**: una clave con parámetros (`TINYINT(1)`, `NVARCHAR(MAX)`, `RAW(16)`, `BIT(1)`) sale de
  `column_key`. Una clave nueva que dependa de otro campo del IR exige pasarlo en las **dos** llamadas: `planner.py`
  (`type_overrides`, aviso) y `_column_overrides.py` (`column_overrides`). Si falta una, la elección se ve en el plan
  pero no se aplica, o al revés.
- **[migrate/type_choices]**: `choice_for` cae a la clave base si la clave con parámetros no está en el catálogo. El
  `BIT` de SQL Server con `precision` daría `BIT(1)`, pero cae a `BIT` y es seguro.
- **[migrate/puerta]**: el caso «clave en minúsculas y con espacios» de `test_gate_type_choices.py` usa la primera
  elección del catálogo ordenado. Una clave nueva que ordene antes (`BIT(1)` < `DATETIME`) cambia ese caso sin que
  cambie el comportamiento.
- **[migrate/puerta]**: `probes.json` guarda los resultados por hash (`ref`), y un aviso nuevo cambia miles de líneas
  del diff. Revisa por resultado (`results[ref]`): campos que cambian y avisos añadidos o quitados.
- **[dump/bits]**: una alternativa nueva para una cadena de bits no necesita cambios en el volcado si el destino es
  `Boolean`, numérico o texto (`_bits_step` de D-5). Compruébalo con un caso de fidelidad por alternativa.

## Veredicto final
Veredicto: GO (sin release propia; va en 9.3.0)
Pendientes al cierre:
- D-7 de R-4: la prueba de Oracle `EXTENDED` antes de publicar 9.3.0.
- R-5: retirar v1 en la versión siguiente a 9.3.0.
- De la ola 16, sin cambios:
  - el límite por fila de MariaDB/MySQL;
  - B-6 y B-7 de la web;
  - los 7 fallos de `bulk` en Oracle 11;
  - la release 9.3.0.
