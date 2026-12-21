# TRAZABILIDAD

## Metadatos de la sesión
- id: 2026-12-21-r5-retirar-v1
- fecha: 2026-12-21 a 2026-12-22
- rama: develop
- skill: refactor (con una sesión fix intercalada por D-6)
- fase: PLAN + AUDIT_PLAN + IMPLEMENT + AUDIT_CODE + VERSION (en `2026-12-22-release-940`)

## Solicitud recibida
«Lee el PLAN y AUDIT_PLAN de R-5», «Quiero eliminar por completo la v1 y quedarme solo con v2» (D-1 a D-7 con la
opción a), «Sí, corrígelo» (la diferencia del barrido), «Commit y sigue», «Haz AUDIT_CODE», «Corrige y commit».

## Contexto aportado
- `.ai/HANDOFF.md` (pendiente 2) y las sesiones de TY-11 (`r0` a `r4`).
- `PLAN_AUDIT_PLAN.md` de esta sesión.

## Resumen de lo ejecutado por la IA
- **Paso 1**: escritor propio de cada transformer (`_SOURCE_ENGINE`/`_TARGET_ENGINE`, `_writer_options()`), con
  `numeric_fallback: str | None` en `WriterOptions` para el transformer sin planificador.
- **Paso 2**: barrido v1 = v2 (`scripts/barrido_v1_v2.py`) en tres partes: A, planificador en todos los pares y juegos
  de opciones; B, transformers sin planificador; C, las 13 `test_transformer*.py` con el escritor propio forzado.
  Solo entradas reales (`scripts/realismo.py`, reglas sacadas de los dorados). Dio una diferencia: el `TIMESTAMP` de
  Oracle con `scale` y sin `fractional_precision` (IR construido a mano).
- **Fix** (`25833656`): el lector de Oracle toma la fracción de `fractional_precision`, después de `scale` y, si no
  hay ninguna, la deja sin declarar. Barrido repetido: 0 diferencias en A (220), B (47) y C (375).
- **Paso 3**: puerta G-5 (`_map_rows.py`, `test_gate_map_rows.py`, `migrate_gate/map_rows.json`) con los 145 tipos de
  los mapas y sus variantes reales en los 20 pares. Pasó con v1 y con v2.
- **Paso 4**: v1 retirado:
  - `engine.type_engine` y la firma de `type_writer`;
  - el aviso del planificador;
  - `_transform_column` y sus auxiliares en los 12 transformers;
  - `_compat/type_map_*` y `_type_mapping.py`;
  - los métodos de tipo de `OracleTextMixin` y las funciones de `_mariadb_limits` y `_sqlserver_limits`.
- **Paso 5**: pruebas de v1 borradas o adaptadas; la prueba nueva de D-2 es
  `test_own_writer_matches_the_planner_writer`.
- **Paso 6**: CHANGELOG, `error_codes.md` regenerada, guía de migración § 5.1, troubleshooting, roadmap y
  `.ai/architecture.md`.
- **AUDIT_CODE**: APROBADO CON CONDICIONES. A-1 y A-2 eran comentarios de pruebas y se corrigieron antes del commit
  `3d759bce`.
- **Verificación**:
  - `pytest` completo: 8863 passed, 868 skipped;
  - ruff limpio; mypy con solo los 2 errores de antes;
  - `zensical build --strict` sin incidencias;
  - el diagrama de capas pasa.
  - La integración contra el banco se pasó en el cierre de 9.4.0.

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| PLAN + AUDIT_PLAN | `.ai/sessions/2026-12-21-r5-retirar-v1/PLAN_AUDIT_PLAN.md` | aprobado (D-1 a D-7: a) |
| Notas de IMPLEMENT y AUDIT_CODE | `.ai/sessions/2026-12-21-r5-retirar-v1/NOTAS.md` | completo |
| Barrido y herramientas | `.ai/sessions/2026-12-21-r5-retirar-v1/scripts/` | registro (ver Directrices) |
| Fix del lector | `src/util_bbdd/migrate/_types/readers/oracle.py` (`25833656`) | publicado en `develop` |
| Retirada de v1 | `src/util_bbdd/migrate/` (`3d759bce`) | publicado en `develop` |
| Puerta G-5 | `tests/unit/migrate/{_map_rows.py,test_gate_map_rows.py}`, `tests/fixtures/migrate_gate/map_rows.json` | completo |

## Directrices para Futuras IAs
- **[migrate/tipos]**: desde 9.4.0 el tipo de cada columna lo decide solo v2: `_types/readers` → `CanonicalType` →
  `_types/writers`, unidos por `engine.TypeWriter`. No hay mapas por par ni `UTIL_BBDD_TYPE_ENGINE`; si la variable
  existe, `MigrationPlanner.__init__` solo avisa.
- **[migrate/transformers]**: `BaseTransformer._column_for` usa el escritor del planificador (`use_type_writer`) o, si
  no hay, `_own_type_writer()`. Este se construye con `_SOURCE_ENGINE`/`_TARGET_ENGINE` de la clase y
  `_writer_options()`, y se cachea por par y opciones. Un transformer nuevo con opciones de tipo tiene que pasarlas en
  `_writer_options()`, o `types/test_writers.py::test_own_writer_matches_the_planner_writer` falla.
- **[migrate/transformers]**: solo `MySQLFamilyTransformer` (MariaDB ↔ MySQL) conserva `_transform_column`: no tiene
  escritor y copia el tipo completo.
- **[migrate/puerta]**: la puerta de tipos tiene G-1 a G-5. G-5 (`map_rows.json`) es la única referencia que queda de
  lo que daban los mapas de v1, y se regenera con `UTIL_BBDD_UPDATE_GATE=1` como las demás. Un cambio de tipos que la
  altere tiene que ser deliberado y verse en el diff.
- **[migrate/puerta]**: G-5 usa `mariadb_row_size="warn"` hacia MariaDB/MySQL. Cada tabla tiene muchas columnas y
  `"fit"` cambiaría unos tipos según el tamaño de fila de otras.
- **[migrate/lectores]**: la fracción del `TIMESTAMP` de Oracle sale de `fractional_precision`; sin ella, de `scale`
  (donde la guarda `DATA_SCALE`); nunca del `(n)` de `source_type`. El extractor rellena las dos.
- **[método]**: para comparar dos motores de tipos, generar solo entradas que un extractor real puede dar. Las reglas
  salen de los dorados de IR (`tests/fixtures/metadata_golden/*_migrate_ir.json`). Sin ellas, la primera pasada dio
  unas 40 000 diferencias, todas por combinaciones imposibles.
- **[herramientas]**: los scripts de `scripts/` de esta sesión importan v1 (`_compat/type_map_*`, `type_engine`) y
  desde 9.4.0 no se pueden ejecutar. Quedan como registro del barrido; para repetirlo hay que hacer checkout de
  `25833656`.
- **[herramientas]**: la copia de trabajo de util_bbdd tiene CRLF (`autocrlf=true`, índice en LF). Para editar con
  scripts, leer bytes, normalizar a `\n` y volver a escribir con el fin de línea original. Los heredocs que pasan
  texto no ASCII a Python en Windows lo corrompen.
- **[mypy]**: los 2 errores «Cannot infer type of lambda» de `_types/readers/{sqlserver,postgresql}.py` son anteriores
  a R-5 (comprobado con `git stash`) y quedan como deuda.

## Veredicto final
CLOSED
