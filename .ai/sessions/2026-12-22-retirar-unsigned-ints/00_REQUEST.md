# SOLICITUD

## Metadatos de la sesión
- id: 2026-12-22-retirar-unsigned-ints
- fecha: 2026-12-22
- rama: develop (solo lectura; otra sesión publica 9.4.0 en este checkout)
- skill: refactor (o tech_debt)
- fase solicitada: PLAN y AUDIT_PLAN, sin IMPLEMENT

## Solicitud original saneada
Pendiente 2 tras cerrar util_bbdd 9.4.0: el módulo `unsigned_ints.py` de `_compat` ya no se usa en `src` tras retirar
el motor de tipos v1. Comprobar con grep quién lo importa (pruebas incluidas) y proponer retirarlo o justificar que se
conserve.

Nota: la solicitud lo sitúa en `src/util_bbdd/migrate/transformers/_compat/`; la ruta real es
`src/util_bbdd/migrate/_compat/unsigned_ints.py` (no existe `transformers/_compat/`).

## Objetivo operativo de esta sesión
- Inventario de referencias a `unsigned_ints` en `src`, `tests`, `docs` y `scripts`.
- Comprobar que v2 cubre lo mismo (escritores de `migrate/_types`).
- Propuesta (retirar o conservar) con decisiones D-n y veredicto.

## Restricciones explícitas
- Solo lectura del código; solo se escriben los ficheros de esta sesión.
- Sin commit, push ni cambio de rama. No tocar la publicación de 9.4.0.

## Resultado esperado
- `00_REQUEST.md` y `PLAN_AUDIT_PLAN.md` en esta carpeta.
