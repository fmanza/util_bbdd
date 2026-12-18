# TRAZABILIDAD

## Metadatos de la sesión
- id: 2026-12-18-ola15-rendimiento-tipos
- fecha: 2026-12-18
- rama: `develop` (util_bbdd `e6916aa9`, 9.0.1); web `develop` (`8370766`, 3.2.2)
- skill: new_feature (historias `test`/`fix`/`perf`/`feat`), coordinada con util_bbdd_web
- fase: PLAN + AUDIT_PLAN (sin IMPLEMENT)

## Solicitud recibida
De .ai\sessions\2026-12-17-propuestas-rendimiento-bulk-dump\PROPUESTAS_MEJORA.md realizar El plan DEBE TENER ENCUENTA LA
API Y LA WEB Y COORDINAR todo, se iran generando por fases con su commit, pero se realizara una sola subida de versión en
ambos proyectos. PLAN y AUDIT_PLAN. Autorizo modificar util_bbdd_web desde util_bbdd.

## Contexto aportado
- `PROPUESTAS_MEJORA.md` de la sesión 2026-12-17 (fuente de las historias).
- `CLAUDE.md`, `.github/SHARED_INSTRUCTIONS.md`, contrato `new_feature` y agente Plan Architect.
- Dos revisiones delegadas (solo lectura): proceso y convenciones de la web; SemVer, release, banco y tests de la librería.

## Resumen de lo ejecutado por la IA
- Lectura del contrato de PLAN/AUDIT_PLAN (`new_feature.prompt.md`, `plan-architect.agent.md`) y del formato de las olas
  13 y 14 (`PLAN_AUDIT_PLAN.md` único, historias con su commit, puertas A/B).
- Comprobaciones en el código:
  - resolver de INSERT y reutilización de OPENJSON (`mssql_update.py`, `delete_strategies.py`);
  - la ruta de identidad por `TextClause` (`crud.py:1391-1417`);
  - `get_insert_columns` y `_is_required`;
  - el alcance de `DumpPlan.fingerprint()`;
  - los puntos de `NUMBER` sin precisión y de `VARCHAR2(n)`;
  - las capas de imports (`gen_arquitectura_capas.py --edges`);
  - que no hay recuento estimado ni `async def` en `bulk`/`dump`.
- Línea base: `ruff check` limpio; `pytest` 8110 pasados y 710 saltados en 240 s (`build/logs/plan_ola15_*.txt`).
- Web: ADR-006 (sin ruta local; la librería se publica antes), D-4 «No por ahora» (estimación de recuentos), W-09 medido
  sin efecto, W-13 sin test, parámetros de operaciones fuera de `openapi.json`, último hueco G83.
- Emitidos `00_REQUEST.md`, `00_CONTEXT_SNAPSHOT.md` (control G0: GO_CONDICIONAL) y `PLAN_AUDIT_PLAN.md`
  (veredicto GO_CONDICIONAL con las decisiones D-1 a D-5).
- En util_bbdd_web: sesión `2026-12-18-ola15-rendimiento-tipos/` con `00_REQUEST.md` y `PLAN.md` (parte web) y fila en su
  `INDEX.md`.
- Sin cambios en `src/`, tests ni código de la web. Sin commits.

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| SOLICITUD | `.ai/sessions/2026-12-18-ola15-rendimiento-tipos/00_REQUEST.md` | emitido |
| CONTEXTO (G0) | `.ai/sessions/2026-12-18-ola15-rendimiento-tipos/00_CONTEXT_SNAPSHOT.md` | emitido |
| PLAN + AUDIT_PLAN | `.ai/sessions/2026-12-18-ola15-rendimiento-tipos/PLAN_AUDIT_PLAN.md` | emitido |
| Parte web | `util_bbdd_web/.ai/sessions/2026-12-18-ola15-rendimiento-tipos/{00_REQUEST,PLAN}.md` | emitido |

## Directrices para Futuras IAs
- **[coordinación lib/web]**:
  - La web no puede fijar una versión de util_bbdd sin publicar: la ADR-006 descarta la ruta local.
  - Para una sola subida de versión: parte A de la web (API ya publicada) en cualquier momento; parte B validada en local
    con la librería en un entorno desechable (H6); release de la librería; fijación y parte B con commits.
- **[dump/huella]**:
  - `DumpPlan.fingerprint()` incluye `skipped_columns` y `required_target_columns` y solo puede cambiar en una MAJOR.
  - Lo que añada una MINOR tiene que ir en `DumpPlan.warnings`, que no entran en la huella.
- **[bulk/SQL Server identidad]**:
  - Las tablas con identidad se escriben por un `TextClause` (`crud.py:1391-1405`) y las estrategias especiales la ceden
    al `executemany`.
  - Una estrategia nueva de SQL Server que no cubra `SET IDENTITY_INSERT` apenas acelera el volcado.
- **[SemVer de DDL]**: un cambio del DDL por defecto que corrige pérdida de datos se ha publicado como MINOR (4.3.0 G28,
  0.31.0 H-21, 6.0.0 F-2.6 dentro de una MAJOR por otro motivo). Cambiar un *fallback* sin pérdida (p. ej. `DOUBLE` por
  defecto) sería incompatible.
- **[web/recuentos]**: la estimación de recuentos se descartó «por ahora» en la web (D-4 de
  `2026-12-15-rendimiento-excel-recuentos`); reabrirla es decisión del usuario.

## Veredicto final
Veredicto: GO_CONDICIONAL (PLAN + AUDIT_PLAN), aprobado el 2026-12-18 con las recomendaciones de D-1 a D-5; IMPLEMENT en curso
Pendientes al cierre:
- Decisiones D-1, D-2, D-4 y D-5 (D-3 decidida por el usuario el 2026-12-18: hasta L3.6, con el tipo por columna L3.6/W-B6 en alcance).
- Commit `docs(ia)` previo (condición 2) y ramas `feat/ola15-rendimiento-tipos`.
