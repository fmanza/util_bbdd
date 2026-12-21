# Solicitud

- Instrucción del usuario: «Sí, súbelo y sigue con D-5, PLAN y AUDIT_PLAN».
- Origen:
  - D-5 de `../2026-12-21-fix-v1-tipos/PLAN_AUDIT_PLAN.md`: `BIT(n > 1)` de MariaDB/MySQL y PostgreSQL → `BIT` de
    SQL Server pierde los bits. Se dejó fuera de esa sesión porque necesita convertir valores en el volcado.
  - C-19 del inventario R-0 (`../2026-12-20-r0-inventario-tipos/INVENTARIO.md`): «una representación canónica de bits
    por destino».
- Estado de partida: `develop` en `5ecec1e0`, ya subido. R-4 está hecho: v2 por defecto y v1 como respaldo, y v1 = v2
  es estricto hasta R-5 (D-2 de R-4).
- Flujo: PLAN → AUDIT_PLAN → **aprobación** → IMPLEMENT → AUDIT_CODE → VERSION. Esta sesión se detiene tras
  AUDIT_PLAN.
- La sesión se abrió como `2026-12-21-d5-bit-sqlserver`. Se renombró porque la sonda encontró fallos de volcado con bits
  también fuera de SQL Server.
