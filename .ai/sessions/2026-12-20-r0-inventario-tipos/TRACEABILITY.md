# TRAZABILIDAD

## Metadatos de la sesión

- id: 2026-12-20-r0-inventario-tipos
- fecha: 2026-12-20
- rama: develop (base `c1271a95`; sin commits en esta sesión)
- skill: refactor
- fase: R-0 inventario, solo lectura (bloque R de `.ai/sessions/2026-12-20-ola16-pendientes/PLAN_AUDIT_PLAN.md` § 3)

## Solicitud recibida

Etapa R-0 de TY-11: inventario de los 12 mapas de tipos y de los transformers por par (matriz origen × destino desde
`tests/fixtures/migrate_type_maps.json`, contradicciones entre pares, capacidades por motor y versión, puerta de
equivalencia v1 = v2, riesgos y orden de R-1..R-3). Sin tocar `src/` ni `tests/`, sin commits ni push.

## Contexto aportado

- `PLAN_AUDIT_PLAN.md` de los pendientes de la ola 16 (§ 3 y decisiones D-3, D-4).
- `src/util_bbdd/migrate/_compat/` (mapas, `type_choices.py`, `unsigned_ints.py`), `transformers/`, `planner.py`.
- Dorados: `tests/fixtures/migrate_type_maps.json` y `tests/fixtures/metadata_golden/*_migrate_ir.json`.

## Resumen de lo ejecutado por la IA

- Lectura de los 12 transformers, `_oracle_strings.py`, `type_choices.py`, `planner.py` (cableado de fallbacks y
  `_apply_type_overrides`) y de los tests que generan/verifican los dorados.
- `scripts_r0/gen_matriz.py`: matriz desde el dorado (§ A) y sondas sobre los transformers reales (§ B, 38 conceptos,
  375 filas), más comprobaciones automáticas (§ C).
- `scripts_r0/reproduce_ir_ddl.py`: reconstruye el IR de los dorados de integración y genera el plan sin BD; el DDL
  de tablas coincide en 20/20 pares.
- `pytest tests/unit/migrate tests/unit/test_plan_fingerprint.py`: 2084 pasados, 2 saltados (sin cambios de código).
- Resultado: 22 contradicciones reales, 12 justificadas y 4 defectos de un solo par (`INVENTARIO.md` § 3).

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| Inventario | `.ai/sessions/2026-12-20-r0-inventario-tipos/INVENTARIO.md` | emitido |
| Matriz (generada) | `.ai/sessions/2026-12-20-r0-inventario-tipos/MATRIZ.md` | generado |
| Matriz de sondas (CSV) | `.ai/sessions/2026-12-20-r0-inventario-tipos/matriz_sondas.csv` | generado |
| Generador de la matriz | `.ai/sessions/2026-12-20-r0-inventario-tipos/scripts_r0/gen_matriz.py` | emitido |
| Prototipo de la puerta | `.ai/sessions/2026-12-20-r0-inventario-tipos/scripts_r0/reproduce_ir_ddl.py` | emitido |

## Directrices para Futuras IAs

- **[migrate/dorado]**: `migrate_type_maps.json` guarda, por entrada, los 7 campos de `TypeMapping` en orden
  (`source_base, target_type, warning_msg, proposals, requires_ddl_comment, ddl_comment, severity`;
  `_compat/_type_mapping.py:16-38`); lo verifica `tests/unit/migrate/test_type_maps_reference.py` y no refleja el
  DDL final.
- **[migrate/oracle]**: los transformers `oracle_to_*` buscan en el mapa con `source_type.split("(")[0]`; el extractor
  da `TIMESTAMP(6) WITH TIME ZONE` e `INTERVAL DAY(2) TO SECOND(6)`, así que esas entradas del mapa no se alcanzan
  (zona perdida sin aviso; intervalos como tipo desconocido). `type_choices` sí normaliza con `normalize_type`.
- **[migrate/fallbacks]**: `number_fallback` (Oracle `NUMBER`, por defecto `"DOUBLE"`) y `numeric_fallback`
  (PostgreSQL `NUMERIC`, por defecto `"DECIMAL(38,10)"`) son opciones distintas con defaults de distinta naturaleza
  (`planner.py:41-56,166,175`).
- **[migrate/puerta]**: el DDL dorado de `*_migrate_ir.json` se reproduce sin BD sustituyendo los extractores del
  módulo `planner` por uno que devuelve el IR guardado (`scripts_r0/reproduce_ir_ddl.py`); usar el `schema` del IR
  y comparar solo el DDL de tablas (el dorado ordena las rutinas por nombre).
- **[nombres]**: `EngineCapabilities` ya existe y es público (`core/capabilities.py:36`, reexportado en
  `util_bbdd.connection`); las capacidades de tipos de TY-11 necesitan otro nombre.
- **[migrate/api]**: `TypeChoice` y `MigrationPlanner.type_choices` los consume `util_bbdd_web`
  (`backend/app/integrations/util_bbdd/catalog.py:150-185`): ningún campo puede cambiar en el refactor.

## Veredicto final

Veredicto: CLOSED (R-0 completado; sin cambios en `src/` ni `tests/`)
Pendientes al cierre:

- Decisión del usuario: corregir C-1 y C-3 (`fix:`) antes de R-2 como excepción a D-3, o reproducirlas en v2.
- Cerrar los huecos G-1..G-4 de la puerta (`INVENTARIO.md` § 5) antes de R-3.
- Abrir un `fix:` por cada contradicción real que se decida corregir (`INVENTARIO.md` § 3.1).
