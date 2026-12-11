# REQUEST

## Session metadata
- id: 2026-12-11-ola13-carga-bulk
- fecha: 2026-12-11
- rama: `feat/ola13-carga-bulk` (desde `develop`, HEAD `1aec3631`, util_bbdd 7.1.0)
- skill: new_feature (con mediciones al estilo de `performance_audit_bulk`)
- fase solicitada: PLAN + AUDIT_PLAN; parar antes de IMPLEMENT

## Solicitud original saneada
Empezar la Entrega B de util_bbdd_web: la ola 13, util_bbdd 7.2.0, que resuelve los huecos de rendimiento de la carga
bulk G71–G76. Fuentes (repo util_bbdd_web, solo lectura): `docs/plan/UTIL_BBDD_GAPS.md` (filas G71–G76),
`docs/plan/UTIL_BBDD_GAPS_PLAN.md` («Grupo 13», historias U-13.1 a U-13.6; W-15.x no es de esta entrega) y
`.ai/sessions/2026-12-11-rendimiento-carga/{PLAN,TRACEABILITY}.md` (mediciones). Hacer PLAN y AUDIT_PLAN cubriendo
G71–G76 con orden, riesgos, tests y cómo medir cada mejora; indicar qué parte de la API es MINOR. Parar y esperar
aprobación antes de IMPLEMENT. Rama propia; sin commits, push ni PR sin pedirlo.

## Objetivo operativo de esta sesión
- Contrastar G71–G76 con el código real de util_bbdd 7.1.0 (`src/util_bbdd/bulk/`).
- Plan por historias (U-13.1 a U-13.6) con orden, cambios por archivo, API, tests y protocolo de medición.
- AUDIT_PLAN con riesgos, veredicto y decisiones para el usuario.

## Restricciones explícitas
- Solo PLAN + AUDIT_PLAN: no se escribe código.
- Sin commits, push ni PR.
- util_bbdd_web en solo lectura.
- Comparar versiones con A/B alternado en la misma franja horaria (la escritura del banco deriva a lo largo del día).
- Salidas largas en `build/logs/`.

## Resultado esperado
- `.ai/sessions/2026-12-11-ola13-carga-bulk/PLAN_AUDIT_PLAN.md` con veredicto y decisiones.
- `TRACEABILITY.md` en estado IN_PROGRESS.
