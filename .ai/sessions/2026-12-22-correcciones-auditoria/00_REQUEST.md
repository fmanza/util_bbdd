# REQUEST

## Session metadata
- id: 2026-12-22-correcciones-auditoria
- fecha: 2026-12-22
- rama: develop
- skill: refactor (docstring) + test
- fase solicitada: PLAN y AUDIT_PLAN; IMPLEMENT tras aprobación

## Solicitud original saneada
«Prepara el plan de corrección de todo» (2026-12-22), tras el AUDIT_CODE independiente de `b2cf4fe2` y `452ae864`.
`b2cf4fe2` salió APROBADO sin hallazgos. `452ae864` salió APROBADO con dos *nits*
(`2026-12-22-retirar-unsigned-ints/AUDIT_CODE.md`, N-1 y N-2).

## Objetivo operativo de esta sesión
- N-1: docstring de `migrate/_types/capabilities.py` al día.
- N-2: la prueba de `_UNSIGNED_WIDER` comprueba los tamaños, no solo que exista.

## Restricciones explícitas
- Sin cambio de comportamiento ni de API pública; la puerta G-1 a G-5 no cambia. Sin commit salvo petición.
