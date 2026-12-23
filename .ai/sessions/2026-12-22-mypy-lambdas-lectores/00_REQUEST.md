# SOLICITUD

## Metadatos de la sesión
- id: 2026-12-22-mypy-lambdas-lectores
- fecha: 2026-12-22
- rama: develop (solo lectura; otra sesión publica 9.4.0 en este checkout)
- skill: hotfix o `fix:` (según el resultado de la medición: ver PLAN)
- fase solicitada: PLAN y AUDIT_PLAN, sin IMPLEMENT

## Solicitud original saneada
Pendiente 1 tras cerrar util_bbdd 9.4.0: `venv/Scripts/python -m mypy src tests/unit/test_protocol_conformance.py` da 2
errores «Cannot infer type of lambda» en `src/util_bbdd/migrate/_types/readers/sqlserver.py:45` y
`src/util_bbdd/migrate/_types/readers/postgresql.py:35`, anteriores a R-5. Medir la causa y proponer la corrección
mínima, sin cambiar el comportamiento (puerta de tipos G-1 a G-5 en `tests/unit/migrate/`).

## Objetivo operativo de esta sesión
- Reproducir los 2 errores y medir su causa (código, versión de mypy o configuración).
- Proponer la corrección mínima con decisiones D-n y una recomendación para cada una.
- Dejar el veredicto `GO | GO_CONDICIONAL | NO_GO` para la aprobación del responsable.

## Restricciones explícitas
- Solo lectura del código; solo se escriben los ficheros de esta sesión.
- Sin commit, push ni cambio de rama. No tocar la publicación de 9.4.0 (PR #49, tag, release).
- Sin cambio de comportamiento: la puerta G-1 a G-5 debe pasar sin `UTIL_BBDD_UPDATE_GATE`.

## Resultado esperado
- `00_REQUEST.md` y `PLAN_AUDIT_PLAN.md` en esta carpeta.
