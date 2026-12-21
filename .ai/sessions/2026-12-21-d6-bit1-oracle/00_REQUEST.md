# Solicitud

- Instrucción del usuario: «Sí, súbelo y sigue con D-6, PLAN y AUDIT_PLAN».
- Origen: D-6 de `../2026-12-21-d5-cadenas-de-bits/PLAN_AUDIT_PLAN.md`. `BIT(1)` hacia Oracle da `NUMBER(1,0)` desde
  MariaDB/MySQL y `CHAR(1)` desde PostgreSQL. Se dejó fuera de D-5 porque los dos volcados funcionan y unificarlo es
  una decisión de diseño.
- Estado de partida: `develop` en `fedbce36`, ya subido. D-5 está completo: cadenas de bits como texto y el paso de
  bits del volcado.
- Flujo: PLAN → AUDIT_PLAN → **aprobación** → IMPLEMENT → AUDIT_CODE → VERSION. Esta sesión se detiene tras
  AUDIT_PLAN.
