# Solicitud

- Instrucción del usuario: «Sigue con R-5, PLAN y AUDIT_PLAN» (2026-12-21).
- Origen:
  - `../2026-12-20-ola16-pendientes/PLAN_AUDIT_PLAN.md` § 3: R-5 es «retirar los mapas y transformers por par
    (módulos privados `_compat`)», en la versión siguiente a la de R-4.
  - `../2026-12-21-r4-v2-por-defecto/NOTAS.md`: D-2 (v1 = v2 estricto hasta R-5), D-3 (`UTIL_BBDD_TYPE_ENGINE` fuera
    de la API estable, se retira sin MAJOR) y D-6 (R-5 en la versión siguiente a 9.3.0).
  - `CHANGELOG.md` `[9.3.0]` § «Deprecated»: el motor v1 y la variable se retiran en la versión siguiente.
- Estado de partida: `develop` en `18dbd8cf`, subido; util_bbdd 9.3.0 y util_bbdd_web 3.5.0 publicadas.
- Flujo: PLAN → AUDIT_PLAN → **aprobación** → IMPLEMENT → AUDIT_CODE → VERSION. Esta sesión se detiene tras
  AUDIT_PLAN.
