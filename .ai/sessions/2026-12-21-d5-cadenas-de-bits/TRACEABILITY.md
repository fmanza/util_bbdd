# TRAZABILIDAD

## Metadatos de la sesión
- id: 2026-12-21-d5-cadenas-de-bits
- fecha: 2026-12-21
- rama: develop
- skill: fix (flujo PLAN → AUDIT_PLAN → IMPLEMENT → AUDIT_CODE → VERSION; commits `fix(migrate)` y `fix(dump)`)
- fase: PLAN + AUDIT_PLAN + IMPLEMENT + AUDIT_CODE + VERSION (sin release propia; va en 9.3.0)

## Solicitud recibida
«Sí, súbelo y sigue con D-5, PLAN y AUDIT_PLAN»; aprobación: «Sí, apruebo con tus recomendaciones e implementa D-5»
(detalle en `00_REQUEST.md`).

## Contexto aportado
- D-5 de `../2026-12-21-fix-v1-tipos/PLAN_AUDIT_PLAN.md` y C-19 del inventario R-0.
- `../2026-12-21-r4-v2-por-defecto/TRACEABILITY.md`: v2 por defecto; v1 = v2 estricto hasta R-5.

## Resumen de lo ejecutado por la IA
- Sonda contra el banco (`scripts/sonda_bits.py`): **nueve volcados con cadenas de bits fallaban**, y no solo el
  `BIT(n > 1)` → SQL Server de D-5. Las causas eran el tipo destino y la conversión de valores.
- PLAN + AUDIT_PLAN (`ac328327`), D-1 a D-7 aprobados con la opción a.
- G-1 (`9b3c5cd6`): cadena de bits sin tipo nativo → texto `'0'`/`'1'` (`CHAR(n)`/`VARCHAR(n)`), en v1 y v2. `BIT(1)` →
  SQL Server sin aviso. Sustituye a F-4.
- G-2 (`602fc750`): el volcado lee MariaDB `BIT(1)` como texto y adapta la cadena a un destino booleano o numérico.
- Verificado:
  - suite completa: 9189 passed;
  - banco: 144 passed con v2 y con v1;
  - fidelidad de volcado: 15 casos de bits, y sin G-2 fallan los 5 de `BIT(1)`;
  - zensical en modo estricto, sin incidencias.

  Detalle en `NOTAS.md`.

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| PLAN + AUDIT_PLAN | `.ai/sessions/2026-12-21-d5-cadenas-de-bits/PLAN_AUDIT_PLAN.md` | aprobado |
| Sonda del banco | `.ai/sessions/2026-12-21-d5-cadenas-de-bits/scripts/sonda_bits.py` | usada |
| Notas y AUDIT_CODE | `.ai/sessions/2026-12-21-d5-cadenas-de-bits/NOTAS.md` | completado |
| DDL (v1 y v2) | `src/util_bbdd/migrate/{_compat,transformers,_types/writers}/` | completado |
| Volcado | `src/util_bbdd/dump/_value_policies.py` | completado |
| Pruebas | `tests/unit/migrate/test_cadenas_de_bits.py`, `tests/unit/dump/test_value_policies.py`, `tests/integration/test_dump_type_fidelity.py` | completado |

## Directrices para Futuras IAs
- **[migrate/bits]**: regla única. Una cadena de bits sin tipo nativo en el destino va como texto `'0'`/`'1'`:
  `CHAR(n)` para `BIT`, `VARCHAR(n)` para `BIT VARYING` y, por encima del límite, `VARCHAR(MAX)`/`LONGTEXT`/`CLOB`.
  Los tipos nativos se mantienen: PostgreSQL `BIT(n)`, MariaDB/MySQL `BIT(n ≤ 64)` y `BIT(1)` → SQL Server `BIT`.
  Excepción de diseño pendiente (D-6): `BIT(1)` → Oracle da `NUMBER(1,0)` desde MariaDB y `CHAR(1)` desde PostgreSQL.
- **[migrate/IR]**: MariaDB/MySQL guardan los bits de `BIT(n)` en `precision`; PostgreSQL, en `char_length`. Un IR de
  prueba con los bits en el campo equivocado da `BIT(1)` y resultados engañosos.
- **[dump/bits]**: el volcado lee toda cadena de bits como texto: PostgreSQL por el driver y MariaDB/MySQL por
  `projection` (`LPAD(BIN(x), n, '0')`). `_bits_step` la adapta solo a destino `Boolean` o numérico. `BulkCrud` adapta
  aparte el `BIT(n)` de MariaDB/MySQL como destino (`column_targets` → `"bits"`). El `BIT` de SQL Server como origen
  es booleano y no es una cadena de bits.
- **[dump/pruebas]**: en una prueba de `ChunkPolicy` con `None`, crea la columna con `dtype=object`. pandas 3 convierte
  `None` en `nan` en una columna de texto, y el volcado real trabaja con lotes `object`.
- **[migrate/fixtures]**: un cambio de DDL de tipos que aparece en los dorados de IR exige regenerarlos contra el banco
  (`UTIL_BBDD_UPDATE_GOLDEN=1`) **antes** de regenerar la puerta, porque `ir_plans.json` sale de ellos.

## Veredicto final
Veredicto: GO (G-1 y G-2 completados; sin release propia, van en 9.3.0)
Pendientes al cierre:
- D-6: unificar `BIT(1)` hacia Oracle (`NUMBER(1,0)` desde MariaDB y `CHAR(1)` desde PostgreSQL), si se decide.
- D-7 de R-4: la prueba de Oracle `EXTENDED` antes de publicar 9.3.0.
- R-5: retirar v1 en la versión siguiente a 9.3.0.
- De la ola 16, sin cambios:
  - el límite por fila de MariaDB/MySQL;
  - B-6 y B-7 de la web;
  - los 7 fallos de `bulk` en Oracle 11;
  - la release 9.3.0.
