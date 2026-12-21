# TRAZABILIDAD

## Metadatos de la sesión
- id: 2026-12-21-limite-fila-mariadb
- fecha: 2026-12-21
- rama: develop
- skill: fix (flujo PLAN → AUDIT_PLAN → IMPLEMENT → AUDIT_CODE → VERSION; commit `fix(migrate)`)
- fase: PLAN + AUDIT_PLAN + IMPLEMENT + AUDIT_CODE + VERSION (sin release propia; va en 9.3.0)

## Solicitud recibida
«Sigue con el límite por fila de MariaDB/MySQL, PLAN y AUDIT_PLAN»; aprobación: «Sí, apruebo con tus recomendaciones e
implementa el límite por fila» (detalle en `00_REQUEST.md`).

## Contexto aportado
- S-0 de `../2026-12-21-r0-contradicciones/NOTAS.md`: el límite de 65535 bytes por fila medido y sin comprobar.
- Pendiente de la ola 16 (`../2026-12-20-ola16-pendientes/`).

## Resumen de lo ejecutado por la IA
- Sonda contra el banco (`scripts/sonda_fila.py`). Encontró **dos** límites: 65535 bytes por fila, igual en MariaDB y
  MySQL, y la página de InnoDB, con un modelo distinto por familia en las columnas variables. El segundo es el que se
  alcanza en tablas normales (33 `VARCHAR(63)` utf8mb4 en MariaDB).
- PLAN + AUDIT_PLAN (`a62f3343`), D-1 a D-5 aprobados con la opción a.
- IMPLEMENT (`0fd3fd84`):
  - modelo y ajuste;
  - opción `mariadb_row_size`;
  - dos códigos de aviso nuevos;
  - puerta;
  - 72 pruebas unitarias y una prueba de integración del modelo frente al servidor;
  - documentación.
- Verificado:
  - suite completa: 9273 passed;
  - banco: 153 passed con v2 y con v1;
  - el modelo coincide con el servidor en 160 tablas aleatorias;
  - zensical en modo estricto, sin incidencias.

  Detalle en `NOTAS.md`.

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| PLAN + AUDIT_PLAN | `.ai/sessions/2026-12-21-limite-fila-mariadb/PLAN_AUDIT_PLAN.md` | aprobado |
| Sonda del banco | `.ai/sessions/2026-12-21-limite-fila-mariadb/scripts/sonda_fila.py` | usada |
| Notas y AUDIT_CODE | `.ai/sessions/2026-12-21-limite-fila-mariadb/NOTAS.md` | completado |
| Modelo y ajuste | `src/util_bbdd/migrate/transformers/_mariadb_row_size.py` | completado |
| Opción y llamada | `src/util_bbdd/migrate/planner.py`, `src/util_bbdd/migrate/ir/models.py` | completado |
| Pruebas | `tests/unit/migrate/test_row_size.py`, `tests/integration/test_migrate_row_size_e2e.py` | completado |
| Puerta | `tests/unit/migrate/_gate.py`, `tests/fixtures/migrate_gate/probes.json` | regenerada |

## Directrices para Futuras IAs
- **[migrate/mariadb]**: el tamaño de fila de MariaDB/MySQL tiene un punto canónico,
  `transformers/_mariadb_row_size.py`: `column_cost` da el coste de un `target_type` en los dos límites, y
  `fit_row_size` ajusta la tabla. Un tipo nuevo que emita un escritor hacia MariaDB/MySQL debe tener su coste allí. Si
  no, cuenta como `LONGBLOB`.
- **[migrate/mariadb]**: los dos límites. El A (65535 bytes) es del servidor y exacto. El B (página de InnoDB: 8107
  bytes con PK, 8101 sin PK) cuenta distinto las columnas variables: en MariaDB, `L + 1` hasta 255 bytes y 21 por
  encima; en MySQL, `min(L + 1, 41)`. Cambiar `VARCHAR` por `TEXT` no ayuda en la página de MySQL.
- **[migrate/pruebas]**: `test_migrate_row_size_e2e.py` es la red del modelo frente al servidor. Si cambia el modelo,
  o llega otra versión de MariaDB/MySQL al banco, ejecútala: un falso positivo cambiaría tablas que se crean bien.
- **[migrate/puerta]**: una pasada de tabla entera (como el ajuste de fila) desvirtúa la tabla `SONDAS`, que mide
  columnas. La puerta la desactiva por defecto en las sondas (`"warn"`) y la fija con un juego de opciones propio.
- **[banco]**: la VM de Docker tiene 8 GB. Arrancar el Oracle `EXTENDED` con el resto del banco en marcha mató
  SQL Server por memoria (código 137) sin que se viera. Antes de una integración larga, comprueba
  `docker ps --filter name=bench`.

## Veredicto final
Veredicto: GO (sin release propia; va en 9.3.0)
Pendientes al cierre:
- De la ola 16, sin cambios:
  - B-6 y B-7 de la web (puede traducir los códigos nuevos `TYPE_ROW_SIZE_TEXT` y `TABLE_ROW_TOO_LARGE`, y ofrecer
    `mariadb_row_size`);
  - los 7 fallos de `bulk` en Oracle 11;
  - la release 9.3.0.
- R-5: retirar v1 en la versión siguiente a 9.3.0.
