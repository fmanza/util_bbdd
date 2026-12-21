# Solicitud

- Instrucción del usuario: «Sí, súbelo y sigue con los fallos de bulk en Oracle 11».
- Origen: § 3 de `../2026-12-20-fix-oracle11-clob/NOTAS.md`. Son 7 tests de integración de `bulk` que no pasan en
  Oracle 11.2, ya fallaban antes de esa sesión y quedaron pendientes: «decidir si Oracle 11 es un destino admitido
  para esas funciones o se documenta como no soportado».
- Estado de partida: `develop` en `6add0b92`, ya subido. El límite por fila de MariaDB/MySQL está cerrado.
- Flujo: PLAN → AUDIT_PLAN → **aprobación** → IMPLEMENT → AUDIT_CODE → VERSION. Esta sesión se detiene tras
  AUDIT_PLAN.
