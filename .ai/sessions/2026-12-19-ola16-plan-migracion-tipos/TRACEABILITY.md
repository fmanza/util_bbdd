# TRAZABILIDAD

## Metadatos de la sesión
- id: 2026-12-19-ola16-plan-migracion-tipos
- fecha: 2026-12-19
- rama: `develop` (util_bbdd `ef89d96d`, 9.1.1); web `develop` (3.3.0)
- skill: new_feature, coordinada con util_bbdd_web
- fase: PLAN + AUDIT_PLAN

## Solicitud recibida
1. «Queremos inlcuir mejoras en "Plan de migración DDL" con los utiomos cambio introducidos con los tipo de datos. Dame
   solo información de que hacer.»
2. «Sí, prepara el PLAN y AUDIT_PLAN de esta ola»
3. (2026-12-20) «que huecos quedan pendientes» → «Añadelo todo al PLAN»

## Contexto aportado
- `CLAUDE.md` y `.github/SHARED_INSTRUCTIONS.md` (importado)
- `.github/prompts/new_feature.prompt.md` y `.github/agents/plan-architect.agent.md`
- Código y sesiones listados en `00_CONTEXT_SNAPSHOT.md`

## Resumen de lo ejecutado por la IA
- Localizada la pantalla «Plan de migración DDL» (operación `migrate_plan` de util_bbdd_web) y los cambios de tipos
  de 9.1.0 (L1.5, L3.3a–d, L3.4, L3.6) y 9.1.1 (`ff44c07e`).
- Contrastado lo que la web 3.3.0 ya adoptó (W-B4, W-B6) con la API de la librería: quedan 6 mejoras, entregadas como
  respuesta informativa.
- Corrección durante el PLAN: la web **ya traduce** `MIGRATE_TYPE_OVERRIDE_NEEDS_EXTENDED`
  (`backend/app/jobs/operations/migrate.py:93`); la respuesta informativa decía que no.
- Comprobado que la huella del plan es el hash del DDL (los avisos no entran), que `PlanWarning.code` de la web es
  `str | None` y que la elección de una columna no se puede casar por `source_type` (`RAW(16)` llega como `RAW`).
- Emitidos `00_REQUEST.md`, `00_CONTEXT_SNAPSHOT.md` y `PLAN_AUDIT_PLAN.md` (GO_CONDICIONAL, D-1 a D-4).
- 2026-12-20: inventario de huecos pendientes en el registro de huecos de la web (ninguno abierto; G16, G69 y G70
  informativos), en las trazabilidades de la ola 15 de los dos repositorios y en `PROPUESTAS_MEJORA.md`.
- 2026-12-20: plan ampliado («añádelo todo»):
  - limpieza Z-1 a Z-3 (cierre de la ola 15, cabecera de huecos);
  - L3 (TY-13 B7) dentro (D-1 tomada por el usuario);
  - L4 nueva: **fallo encontrado**, `BINARY(n)` de SQL Server se emite como `RAW(n)` sin límite
    (`sqlserver_to_oracle.py:116-117`) y `_ORACLE_RAW_MAX` no sigue `oracle_max_string_size`;
  - L5 (TY-13 B6, `ENUM` con `CHECK`);
  - W-6 y W-7 (huecos G90–G93), Fase R (TY-11) y Fase B (P-04, P-06, P-09, D-06, W-07, W-11, W-12) con su puerta.
- El código del aviso pasa a llamarse `ORACLE_LENGTH_EXCEEDED` (cubre texto y binario). Decisiones nuevas D-5 a D-7.
- Sin cambios en `src/`, tests ni util_bbdd_web. Sin commits. Sin tests ejecutados (fase de solo lectura).

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| Solicitud | `.ai/sessions/2026-12-19-ola16-plan-migracion-tipos/00_REQUEST.md` | emitido |
| Instantánea | `.ai/sessions/2026-12-19-ola16-plan-migracion-tipos/00_CONTEXT_SNAPSHOT.md` | emitido |
| PLAN + AUDIT_PLAN | `.ai/sessions/2026-12-19-ola16-plan-migracion-tipos/PLAN_AUDIT_PLAN.md` | emitido, pendiente de aprobación |

## Directrices para Futuras IAs
- **[migrate/huella]**: `MigrationPlan.fingerprint()` es `statements_sha256()` del DDL; cambiar avisos (`code`,
  `proposals`, `message`) no cambia la huella. Los dorados de `tests/fixtures/migrate_type_maps.json` son la prueba de
  que el DDL no cambió.
- **[migrate/avisos de tipo]**: hasta 9.1.1 los avisos `TYPE` iban sin `code` salvo `TYPE_OVERRIDDEN` y
  `TYPE_CHOICE_AVAILABLE`; `test_warning_codes.py` acepta un aviso sin código si su `target_type` es un tipo SQL.
- **[migrate/catálogo]**: `type_choices()` filtra por motor y `target_version` (`_for_engine`), pero no por
  `oracle_max_string_size`; la única barrera contra `VARCHAR2(32767 CHAR)` con `4000` es `planner.py:251-259`
  (`MIGRATE_TYPE_OVERRIDE_NEEDS_EXTENDED`).
- **[migrate/claves con parámetros]**: la clave específica de una columna (`TINYINT(1)`, `RAW(16)`, `NVARCHAR(MAX)`)
  sale de `column_key(source_type, char_length=…, display_width=…)`; `MigrationWarning.source_type` no lleva esos
  parámetros. Para casar un aviso `TYPE_CHOICE_AVAILABLE` con su `TypeChoice`, comparar `proposals` con
  `(default, *alternatives)`.
- **[migrate/Oracle RAW]**: `_ORACLE_RAW_MAX` (2000) es fijo y no sigue `oracle_max_string_size`, aunque `RAW` llega a
  32767 con `MAX_STRING_SIZE=EXTENDED`. Además, `BINARY(n)` de SQL Server se emite `RAW(n)` sin comprobar el límite.
  Los dos se corrigen en L4 de la ola 16.
- **[migrate/ENUM]**: el extractor de MariaDB solo guarda la longitud de `ENUM`/`SET` (`information_schema_sizes`), no
  sus valores. El IR y los emitters no tienen `CHECK`: L5 los añade.
- **[sesiones/ola 15]**: publicada (9.1.0 y web 3.3.0) sin cerrar la trazabilidad; la sesión de la web no tiene
  `TRACEABILITY.md`. Z-1 y Z-2 de la ola 16 la cierran.
- **[web/errores]**: la web traduce los códigos de error de `MigrationPlanner` en
  `util_bbdd_web/backend/app/jobs/operations/migrate.py`; mirar allí antes de proponer traducir uno.

## Veredicto final
Veredicto: GO_CONDICIONAL
Pendientes al cierre:
- Decisiones D-2 a D-7 del usuario (D-1 tomada: L3 dentro) y aprobación del PLAN antes de IMPLEMENT.
