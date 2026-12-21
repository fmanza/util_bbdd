# Solicitud

- Instrucción del usuario: «Sí, súbelo y sigue con R-2, PLAN y AUDIT_PLAN».
- Origen:
  - `../2026-12-20-ola16-pendientes/PLAN_AUDIT_PLAN.md` § 3, bloque R: R-2 = «un lector por motor origen (Oracle,
    MariaDB/MySQL, SQL Server, PostgreSQL): IR → `CanonicalType`»; no cambia comportamiento.
  - `../2026-12-20-r0-inventario-tipos/INVENTARIO.md` § 1.3 (lo que trae el IR), § 3.2 (diferencias justificadas
    por el origen, J-1 a J-12) y § 6 (orden: SQL Server y PostgreSQL, MariaDB/MySQL, Oracle).
  - `../2026-12-21-r1-canonical-type/`: `CanonicalType`, la puerta de equivalencia y
    `tests/unit/migrate/types/test_concepts_spec.py`, la especificación que deben cumplir los lectores.
- Estado de partida: `develop` en `74f79896` (R-1 subido).
- Flujo `/refactor`: PLAN → AUDIT_PLAN → **aprobación** → IMPLEMENT → AUDIT_CODE → VERSION. Esta sesión se detiene tras
  AUDIT_PLAN.
