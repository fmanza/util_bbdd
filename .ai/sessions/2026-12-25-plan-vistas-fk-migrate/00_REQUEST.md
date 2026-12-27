# SOLICITUD

- **Fecha**: 2026-12-25
- **Rama**: `claude/vistas-fk-migrate-dc3192` (desde la 10.1.0, `d5be3efb`)
- **Skill**: hotfix (solo PLAN y AUDIT_PLAN)
- **Origen**: bloque 5, «Vistas y claves foráneas de `migrate`», de una auditoría interna de la 10.0.2

> Preparar en paralelo el plan del bloque 5 de la auditoría

Alcance pedido: MB-1 a MB-7 y MA-1. De MB-8 a MB-15 y MA-2 a MA-7, solo los que compartan causa o función con ellos.

Criterio para las vistas: si una expresión no se sabe traducir con el mismo resultado, no reescribir la vista y avisar.

No se implementa nada hasta la aprobación. Sin commits, sin push y sin cambios en `src/` ni `tests/`.
