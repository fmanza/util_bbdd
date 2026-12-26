# SOLICITUD

- **Fecha**: 2026-12-25
- **Rama**: `claude/managers-pool-5a2339`, desde `d2352987` (10.3.0). Solo contiene este plan, sin confirmar
- **Skill**: hotfix
- **Origen**: bloque «Managers y pool» de la auditoría interna de la 10.0.2. El bloque 2 lo dejó fuera en su D-8

> Preparar en paralelo el plan de managers y pool

**Alcance pedido**: COR-05, COR-07, COR-09, FAC-1, COR-16 y COR-17, y la misma causa en otros sitios si comparte función o fichero.

**Resultado esperado**: cada hallazgo reproducido en la 10.3.0 y en la rama de la futura 10.4.0, su arreglo mínimo, pruebas, documentación, compatibilidad, versión propuesta y las decisiones separadas.

**Restricciones**

- Solo PLAN y AUDIT_PLAN. No se implementa nada hasta la aprobación.
- Sin cambios en `src/` ni en `tests/`, sin commits y sin publicar: el repositorio es público y los fallos siguen abiertos.
- El SQL de catálogo solo va en `metadata/` (ADR-003).
- Poca memoria: un proceso cada vez y sin la suite completa.
