# SOLICITUD

## Metadatos de la sesión
- id: 2026-12-19-ola16-plan-migracion-tipos
- fecha: 2026-12-19
- rama: `develop` (util_bbdd `ef89d96d`, 9.1.1); web `develop` (util_bbdd_web 3.3.0, con la fijación a 9.1.1 sin
  commitear)
- skill: new_feature, coordinada con util_bbdd_web
- fase solicitada: PLAN y AUDIT_PLAN

## Solicitud original saneada
1. «Queremos incluir mejoras en "Plan de migración DDL" con los últimos cambios introducidos con los tipos de datos.
   Dame solo información de qué hacer.»
2. Tras la respuesta (6 mejoras propuestas): «Sí, prepara el PLAN y AUDIT_PLAN de esta ola.»
3. (2026-12-20) «¿Qué huecos quedan pendientes?» y, tras la respuesta (registro de huecos de la web, ola 16,
   propuestas no abordadas del 17-dic y limpieza de documentación): «Añádelo todo al PLAN.»

## Objetivo operativo de esta sesión
- Plan por historias, contrastado con el código de los dos repositorios, de las mejoras de la pantalla «Plan de
  migración DDL» de util_bbdd_web que aprovechan los tipos de util_bbdd 9.1.0 y 9.1.1.
- AUDIT_PLAN con riesgos, decisiones pendientes y veredicto.

## Restricciones explícitas
- Solo PLAN y AUDIT_PLAN: no se modifica `src/`, ni tests, ni util_bbdd_web.
- Política `new_feature`: prohibido refactorizar código no relacionado.
- Modificar util_bbdd_web en IMPLEMENT necesita autorización explícita del usuario (D-4 del plan).

## Resultado esperado
- `.ai/sessions/2026-12-19-ola16-plan-migracion-tipos/` con `00_REQUEST.md`, `00_CONTEXT_SNAPSHOT.md`,
  `PLAN_AUDIT_PLAN.md` y `TRACEABILITY.md`, y su fila en `.ai/sessions/INDEX.md`.
