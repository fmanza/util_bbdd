# Solicitud

- Instrucción del usuario: «Sigue con R-1, PLAN y AUDIT_PLAN».
- Origen:
  - `../2026-12-20-ola16-pendientes/PLAN_AUDIT_PLAN.md` § 3, bloque R, TY-11 por etapas. R-1 = `CanonicalType`
    inmutable y capacidades por motor y versión; «no cambia comportamiento, solo código nuevo».
  - `../2026-12-20-r0-inventario-tipos/INVENTARIO.md`: § 2 conceptos, § 4 capacidades, § 5 puerta de equivalencia
    (huecos G-1 a G-4) y § 6 riesgos y orden. Su recomendación es cerrar G-1 a G-4 antes de R-2.
- Estado de partida: `develop` en `141da9bf`; las contradicciones de R-0 están corregidas (olas 1 a 3, en
  `[Unreleased]`).
- Flujo `/refactor`: PLAN → AUDIT_PLAN → **aprobación** → IMPLEMENT → AUDIT_CODE → VERSION. Esta sesión se detiene tras
  AUDIT_PLAN.
