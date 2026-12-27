# SOLICITUD

- **Fecha**: 2026-12-25
- **Skill**: hotfix (solo PLAN y AUDIT_PLAN)
- **Origen**: bloque 4, «Script SQL y comparación», de la auditoría de la 10.0.2 (`2026-12-24-audit-code-completo`; en el repositorio solo está el resumen de lo corregido)

> Preparar el plan del bloque 4

Alcance pedido: CMP-01 a CMP-05, todos altos. De CMP-06 a CMP-13, solo los que compartan causa o función.

**Resultado esperado**: cada hallazgo reproducido en la versión actual, con el script aplicado y comparado de nuevo, y
contrastado con las ramas de la 10.2.0 y la 10.3.0; arreglo mínimo, pruebas, documentación, cambios de comportamiento, efecto en
`util_bbdd_web`, commits, versión y decisiones.

**Condiciones**

- No se implementa nada hasta la aprobación del usuario: sin cambios en `src/` ni en `tests/`, y sin commits.
- El repositorio es público: ni la rama ni estos documentos se suben mientras los hallazgos sigan abiertos.
- El bloque sale después de la 10.4.0 (bloque 3), la 10.5.0 (objetos no visibles en `comparar`) y la 10.6.0 (bloque 6A), y se
  implementa sobre lo que haya en `develop` cuando avise la sesión de la auditoría.
