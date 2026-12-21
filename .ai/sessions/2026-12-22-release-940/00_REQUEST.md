# REQUEST

## Session metadata
- id: 2026-12-22-release-940
- fecha: 2026-12-22
- rama: develop
- skill: version_closure (librería)
- fase solicitada: PLAN y AUDIT_PLAN; IMPLEMENT (cierre) y publicación tras aprobación

## Solicitud original saneada
«Cierra la versión 9.4.0» (2026-12-22), con `/version-closure`: «util_bbdd 9.4.0 (R-5 de TY-11: retirada del motor de
tipos v1). Repositorio C:\Desarrollo\python\libs\util_bbdd, rama develop. Sin publicar (push a main, tag, release) sin
confirmación.»

## Objetivo operativo de esta sesión
- Cerrar util_bbdd 9.4.0 con lo que hay en `[Unreleased]`: R-5 de TY-11 (`3d759bce`) y el fix del `TIMESTAMP` de
  Oracle (`25833656`), ya en `origin/develop`.
- Cerrar la sesión `2026-12-21-r5-retirar-v1` (su `TRACEABILITY.md` con las directrices).

## Restricciones explícitas
- Publicar (PR a `main`, tag, release) solo con confirmación expresa, en cada paso.
- La web solo fija versiones publicadas (ADR-006) y no se modifica desde la librería.
- `requires-python` no cambia.

## Resultado esperado
- PLAN + AUDIT_PLAN aprobados; después el commit `release: v9.4.0 - …` en `develop` y, con confirmación, la
  publicación.
