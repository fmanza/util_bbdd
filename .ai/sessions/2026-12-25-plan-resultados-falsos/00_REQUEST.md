# SOLICITUD

- **Fecha**: 2026-12-25
- **Skill**: hotfix (solo PLAN y AUDIT_PLAN)
- **Origen**: bloque 3, «Resultados falsos con arreglo pequeño», de una auditoría interna

> Preparar en paralelo el plan del bloque 3 de la auditoría

**Alcance pedido**: COR-01, COR-02, DC-1, DC-2 y META-1, más los hallazgos medios o bajos que compartan causa o función.

**Resultado esperado**: cada hallazgo reproducido en la versión actual y contrastado con las ramas de la 10.2.0 y la 10.3.0;
arreglo mínimo, pruebas, documentación, cambios de comportamiento, efecto en `util_bbdd_web`, commits, versión y decisiones.

**Restricciones**

- No se implementa nada hasta la aprobación.
- El bloque sale después de la 10.2.0 y la 10.3.0, y se implementa sobre ellas.
- El repositorio es público: ni la rama ni estos documentos se suben mientras los fallos sigan abiertos.
- El SQL de catálogo e `Inspector` solo van en `metadata/` (ADR-003).
- Sin credenciales en los ficheros: los scripts las leen de variables de entorno.
