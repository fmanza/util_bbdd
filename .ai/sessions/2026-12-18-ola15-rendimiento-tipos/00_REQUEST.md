# SOLICITUD

## Metadatos de la sesión
- id: 2026-12-18-ola15-rendimiento-tipos
- fecha: 2026-12-18
- rama: `develop` (HEAD `e6916aa9`, util_bbdd 9.0.1); web `develop` (HEAD `8370766`, util_bbdd_web 3.2.2)
- skill: new_feature (historias `fix`/`perf`/`feat`/`test`), coordinada con util_bbdd_web
- fase solicitada: PLAN y AUDIT_PLAN únicamente

## Solicitud original saneada
De `.ai/sessions/2026-12-17-propuestas-rendimiento-bulk-dump/PROPUESTAS_MEJORA.md`, realizar el plan. El plan debe tener
en cuenta la API y la web y coordinarlo todo. Se irán generando por fases, cada una con su commit, pero se hará una sola
subida de versión en ambos proyectos. PLAN y AUDIT_PLAN. Autorizo modificar util_bbdd_web desde util_bbdd.

## Objetivo operativo de esta sesión
- Convertir las propuestas P-, D-, TY- y W- del informe en historias implementables, con su commit, rutas, API, tests y
  puerta de medición.
- Ordenar las historias de los dos repositorios de modo que cada commit compile y pase sus suites, y que haya una sola
  subida de versión por proyecto (util_bbdd 9.1.0 y util_bbdd_web 3.3.0).
- Contrastar el plan con el código real y con las reglas de los dos repositorios (ADR-006 de la web, SemVer, huellas de
  plan estables).
- Emitir AUDIT_PLAN con veredicto y las decisiones que corresponden al usuario.

## Restricciones explícitas
- Solo PLAN y AUDIT_PLAN: sin IMPLEMENT hasta aprobación explícita.
- Un commit por fase/historia en IMPLEMENT; una sola subida de versión por proyecto.
- Se autoriza modificar util_bbdd_web desde esta sesión (en IMPLEMENT).
- Sin commits ni push en esta fase.

## Resultado esperado
- `PLAN_AUDIT_PLAN.md` (PLAN + AUDIT_PLAN) y `00_CONTEXT_SNAPSHOT.md` en esta carpeta; `TRACEABILITY.md` abierto.
- En util_bbdd_web, `.ai/sessions/2026-12-18-ola15-rendimiento-tipos/` con su `00_REQUEST.md` y `PLAN.md` (parte web),
  que remite a este plan.
- Filas `IN_PROGRESS` en los dos `INDEX.md`.
