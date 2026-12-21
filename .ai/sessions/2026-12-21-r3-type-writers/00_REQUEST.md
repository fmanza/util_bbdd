# Solicitud

- Instrucción del usuario: «Sí, súbelo y sigue con R-3, PLAN y AUDIT_PLAN».
- Origen:
  - `../2026-12-20-ola16-pendientes/PLAN_AUDIT_PLAN.md` § 3: R-3 = «un escritor por motor destino: `CanonicalType` +
    capacidades → tipo destino, avisos y elecciones; camino `v2` tras el interruptor (D-4)». Sin cambio de
    comportamiento: equivalencia v1 = v2. D-3 de esa sesión: v2 reproduce las contradicciones tal cual. D-4: el
    interruptor es privado.
  - `../2026-12-20-r0-inventario-tipos/INVENTARIO.md` § 1.2 (cadena de decisión de una columna), § 6 (riesgos y orden
    por destino: PostgreSQL, SQL Server, MariaDB/MySQL y Oracle).
  - `../2026-12-21-r1-canonical-type/` (puerta y `TypeCapabilities`) y `../2026-12-21-r2-type-readers/` (lectores y
    `SOURCE_DISTINCTIONS`).
- Estado de partida: `develop` en `4cdd6a04` (R-2 subido).
- Flujo `/refactor`: PLAN → AUDIT_PLAN → **aprobación** → IMPLEMENT → AUDIT_CODE → VERSION. Esta sesión se detiene tras
  AUDIT_PLAN.
