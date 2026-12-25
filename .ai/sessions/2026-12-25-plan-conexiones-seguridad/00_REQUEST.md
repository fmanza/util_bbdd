# SOLICITUD

- **Fecha**: 2026-12-25
- **Skill**: hotfix y security-review
- **Origen**: bloque 2, «Seguridad y conexiones», de una auditoría interna de la 10.0.2

> Preparar el plan (fases PLAN y AUDIT_PLAN) para corregir las conexiones y la seguridad

**Alcance pedido**: todos los hallazgos de `connection/` salvo CON-6 (corregido en la 10.1.0) y los de seguridad de los demás módulos.

**Resultado esperado**: cada hallazgo contrastado con la 10.1.0, su arreglo mínimo, pruebas, documentación y compatibilidad, en commits ordenados por prioridad, con las decisiones separadas.

**Restricciones**

- No se implementa nada hasta la aprobación.
- El repositorio es público: rama y documentos se suben cuando todo está corregido, y la versión sale el mismo día (D-9).
- Alcance: solo lo aprobado (D-1 a D-9).
- Sin credenciales en los ficheros.
