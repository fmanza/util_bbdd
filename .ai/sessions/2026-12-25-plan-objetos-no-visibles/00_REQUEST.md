# SOLICITUD

- **Fecha**: 2026-12-25
- **Skill**: hotfix (solo PLAN y AUDIT_PLAN)
- **Origen**: revisión independiente del bloque 3 (10.4.0, sin publicar)

> Un usuario `db_datareader` de SQL Server no ve los procedimientos ni las funciones escalares. `comparar` los da por eliminados y el script puede
> llevar su `DROP`. Mirar si pasa con los triggers en SQL Server, con las rutinas en MariaDB y con las FK hacia tablas no visibles en Oracle, y
> comprobar `reflect_table` sin `VIEW DEFINITION`.

**Resultado esperado**: cada caso reproducido en un contenedor propio, arreglo mínimo, pruebas, documentación y decisiones para el usuario.

**Restricciones**

- Aprobado por el usuario el 2026-12-25 con las cuatro decisiones recomendadas, ya con la 10.4.0 en `develop`.
- No se implementa nada hasta la aprobación, y solo cuando la 10.4.0 esté en `develop`.
- El repositorio es público: ni la rama ni estos documentos se suben mientras los fallos sigan abiertos.
- El SQL de catálogo solo va en `metadata/` (ADR-003).
