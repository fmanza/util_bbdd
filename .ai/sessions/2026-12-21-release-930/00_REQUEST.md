# REQUEST

## Session metadata
- id: 2026-12-21-release-930
- fecha: 2026-12-21
- rama: develop
- skill: version_closure (librería) + new_feature (web), coordinada
- fase solicitada: PLAN y AUDIT_PLAN

## Solicitud original saneada
«Sigue con la release 9.3.0, PLAN y AUDIT_PLAN» (2026-12-21).

## Objetivo operativo de esta sesión
- Publicar util_bbdd 9.3.0 con todo lo de `[Unreleased]` (ola 16 pendientes, TY-11 R-1 a R-4, Oracle 11, límite por fila).
- Fijar la web a 9.3.0 (ADR-006) y publicar la web con lo suyo de `[Unreleased]` (W-11, W-12) y lo que 9.3.0 le aporta.

## Restricciones explícitas
- Decisión del usuario del 2026-12-20: «subiremos todo a una versión».
- ADR-006: la web solo fija versiones publicadas.
- Publicar (PR a `main`, tag, release) solo con confirmación.

## Resultado esperado
- PLAN + AUDIT_PLAN aprobados; después IMPLEMENT y VERSION en esta carpeta.
