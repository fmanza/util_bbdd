# Solicitud

- Instrucción del usuario: «Sí, súbelo y sigue con R-4, PLAN y AUDIT_PLAN».
- Origen:
  - `../2026-12-20-ola16-pendientes/PLAN_AUDIT_PLAN.md` § 3: R-4 es «`v2` por defecto; `v1` se mantiene una versión
    como respaldo», con la puerta de R-3 y R-4.
  - `../2026-12-21-r3-type-writers/TRACEABILITY.md` § «Pendientes al cierre»: «R-4: v2 por defecto y documentar el
    interruptor como respaldo».
- Estado de partida: `develop` en `089cfb48`, ya subido. Los cinco destinos tienen escritor v2 tras
  `UTIL_BBDD_TYPE_ENGINE`, y las incoherencias de v1 están corregidas en la sesión `2026-12-21-fix-v1-tipos`.
- Flujo: PLAN → AUDIT_PLAN → **aprobación** → IMPLEMENT → AUDIT_CODE → VERSION. Esta sesión se detiene tras
  AUDIT_PLAN.
- Versión: va en 9.3.0 junto con el resto de lo pendiente; no tiene release propia.
